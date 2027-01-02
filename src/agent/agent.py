"""El agente: pregunta al LLM, ejecuta las herramientas MCP que pide y repite hasta que responde.

No sabe de qué proveedor es el LLM (llm.py) ni qué hacen las herramientas: se las pide al servidor MCP, todas de solo
lectura. No guarda nada entre preguntas. Los topes de aquí acotan lo que cuesta y tarda una; cuántas se admiten lo
decide la API (src/api/limits.py).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
import traceback
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from functools import partial
from typing import TYPE_CHECKING, Any, Self

from src.agent.llm import LLM, Item, LLMError, Message, TextDelta, Tool, ToolCall, ToolOutput, Turn, Usage
from src.agent.prompt import instructions
from src.api.schemas import (
    ChatDone,
    ChatError,
    ChatErrorCode,
    ChatEvent,
    ChatMessage,
    ChatText,
    ChatToolCall,
    ChatToolResult,
)

if TYPE_CHECKING:
    from fastmcp import Client  # tarda en cargar, y sin LLM la API no lo necesita

logger = logging.getLogger("uvicorn.error.agente")  # dentro del de uvicorn: así sale en la consola de la API

MAX_STEPS = 8          # llamadas al LLM por pregunta; en la última ya no puede pedir herramientas
MAX_TOOL_CALLS = 20    # consultas por pregunta
MAX_SECONDS = 60       # pasado este tiempo, tiene que responder con lo que lleve
CUT_SECONDS = 120      # y pasado este, se corta
TOOL_SECONDS = 20      # de una consulta
MAX_OUTPUT = 20_000    # caracteres de la respuesta de una herramienta (unos 7.000 tokens)

MESSAGES: dict[ChatErrorCode, str] = {
    "busy": "El asistente está ocupado. Vuelve a intentarlo en unos segundos.",
    "unavailable": "El asistente no está disponible en este momento.",
    "incomplete": "No he podido terminar la respuesta. Prueba con una pregunta más concreta.",
}


def parse(arguments: str) -> dict[str, Any] | None:
    """Los argumentos que escribió el modelo; None si no son un objeto JSON que se pueda enviar."""
    try:
        value = json.loads(arguments or "{}")
        json.dumps(value, ensure_ascii=False).encode()  # medio emoji (\ud83d) es JSON, pero no se puede codificar
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _check(deadline: float) -> None:
    if asyncio.get_running_loop().time() >= deadline:
        raise TimeoutError


async def _until[T](deadline: float, work: Callable[[], Awaitable[T]]) -> T:
    """Hace `work`, pero no más allá de `deadline` (TimeoutError). Se pone en cada espera y no alrededor del bucle: un
    límite de tiempo no puede quedarse abierto mientras un generador está parado en un `yield`."""
    _check(deadline)  # antes y después: timeout_at solo corta una espera, no lo que ya está listo o acaba sin esperar
    async with asyncio.timeout_at(deadline):
        result = await work()
    _check(deadline)
    return result


def _log_failure(failure: BaseException) -> None:
    """De un fallo inesperado, solo qué es y dónde: el mensaje y la traza pueden llevar la pregunta."""
    *_, place = traceback.extract_tb(failure.__traceback__)
    logger.error("Fallo inesperado del agente: %s en %s:%s", type(failure).__name__, place.filename, place.lineno)


class Agent:
    def __init__(self, llm: LLM, mcp: Client, tools: Sequence[Tool], data_rules: str) -> None:
        self._llm, self._mcp, self._tools, self._data_rules = llm, mcp, tools, data_rules
        self._names = {t.name for t in tools}
        self._running: set[asyncio.Task[Any]] = set()  # asyncio no guarda las tareas: sin esto podrían desaparecer

    @classmethod
    async def create(cls, llm: LLM, mcp: Client) -> Self:
        """Con un cliente MCP ya conectado, que tiene que seguir abierto mientras se use el agente."""
        tools = [Tool(t.name, t.description or "", t.input_schema) for t in await mcp.list_tools()]
        return cls(llm, mcp, tools, mcp.instructions or "")

    async def answer(self, messages: Sequence[ChatMessage]) -> AsyncGenerator[ChatEvent, None]:
        """Responde al último mensaje de la conversación. Lo que va pasando sale como eventos, y el último siempre es
        `done` o `error`. El texto de antes de una herramienta no es la respuesta: es lo que cuenta mientras busca."""
        started, usage, steps, used = time.monotonic(), Usage(), 0, []
        cut = asyncio.get_running_loop().time() + CUT_SECONDS
        error: ChatErrorCode | None = None
        result = "cortado"  # si el cliente se va, no se llega a saber cómo acaba
        try:
            try:
                items: list[Item] = [Message(m.role, m.content) for m in messages]
                prompt = instructions(self._data_rules, dt.date.today())
                for steps in range(1, MAX_STEPS + 1):
                    may_use_tools = (steps < MAX_STEPS and len(used) < MAX_TOOL_CALLS
                                     and time.monotonic() - started < MAX_SECONDS)
                    turn, wrote = Turn(), False
                    async with aclosing(self._llm.stream(prompt, items, self._tools, may_use_tools)) as parts:
                        while (part := await _until(cut, partial(anext, parts, None))) is not None:
                            if isinstance(part, TextDelta):
                                wrote = wrote or bool(part.text.strip())
                                yield ChatText(type="text", delta=part.text)
                            else:
                                turn = part
                    usage += turn.usage
                    if not turn.tool_calls:
                        error = None if turn.complete and wrote else "incomplete"
                        break
                    for call in turn.tool_calls:
                        _check(cut)
                        # al registro solo van nombres del catálogo: el modelo podría escribir ahí cualquier cosa
                        used.append(call.name if call.name in self._names else "desconocida")
                        yield ChatToolCall(type="tool_call", id=call.id, name=call.name,
                                           arguments=parse(call.arguments) or {})
                    # las que pasan de un tope no se hacen, pero se contestan: el modelo espera una respuesta por
                    # llamada. El tiempo se mira otra vez, porque el modelo puede haber tardado en pedirlas
                    in_time = may_use_tools and time.monotonic() - started < MAX_SECONDS
                    allowed = len(turn.tool_calls) - max(0, len(used) - MAX_TOOL_CALLS) if in_time else 0
                    results = await _until(cut, partial(self._run_all, turn.tool_calls, allowed))
                    items += [turn, *(output for output, _ in results)]
                    for call, (_, ok) in zip(turn.tool_calls, results, strict=True):
                        _check(cut)
                        yield ChatToolResult(type="tool_result", id=call.id, ok=ok)
                else:
                    error = "incomplete"
            except LLMError as failure:
                logger.warning("El LLM no ha respondido: %s", failure)
                error = failure.code
            except TimeoutError:
                error = "incomplete"
            except Exception as failure:  # noqa: BLE001
                _log_failure(failure)
                error = "unavailable"
            if error:
                yield ChatError(type="error", code=error, message=MESSAGES[error])
            else:
                yield ChatDone(type="done", model=self._llm.model, input_tokens=usage.input_tokens,
                               cached_tokens=usage.cached_tokens, output_tokens=usage.output_tokens)
            result = error or "ok"
        finally:
            # ni la pregunta ni la respuesta: solo lo que hace falta para vigilar el coste y los fallos. De una llamada
            # cortada no se saben los tokens: por eso también van las llamadas
            logger.info("chat modelo=%s resultado=%s segundos=%.1f llamadas=%d tokens=%d/%d/%d herramientas=%s",
                        self._llm.model, result, time.monotonic() - started, steps, usage.input_tokens,
                        usage.cached_tokens, usage.output_tokens, ",".join(used) or "-")

    async def _run_all(self, calls: Sequence[ToolCall], allowed: int) -> list[tuple[ToolOutput, bool]]:
        """Ejecuta a la vez las `allowed` primeras y contesta a todas, en su orden.

        Si se corta, cancela las que queden una sola vez y sin esperarlas. Con `gather` no llegaba al servidor MCP:
        cuando el cliente se va, AnyIO repite la cancelación sin parar, y eso interrumpía también el aviso de que
        pare."""
        tasks = [asyncio.create_task(self._run(call, i < allowed)) for i, call in enumerate(calls)]
        for task in tasks:
            self._running.add(task)
            task.add_done_callback(self._finished)
        try:
            await asyncio.wait(tasks)
            return [task.result() for task in tasks]
        finally:
            for task in tasks:
                task.cancel()  # a las acabadas no les hace nada

    def _finished(self, task: asyncio.Task[Any]) -> None:
        """Recoge la excepción de una tarea a la que ya no espera nadie: si no, asyncio la escribiría entera."""
        self._running.discard(task)
        if not task.cancelled() and (failure := task.exception()) is not None:
            _log_failure(failure)

    async def _run(self, call: ToolCall, allowed: bool) -> tuple[ToolOutput, bool]:
        """Ejecuta una herramienta. Un error no para al agente: vuelve al modelo, que puede corregir la llamada o decir
        que no lo sabe."""
        arguments = parse(call.arguments)
        if not allowed:
            return ToolOutput(call.id, "No quedan consultas o tiempo: responde con lo que ya tienes y di qué ha "
                                       "faltado."), False
        if call.name not in self._names:
            return ToolOutput(call.id, f"No existe la herramienta {call.name}."), False
        if arguments is None:
            return ToolOutput(call.id, "Los argumentos no son un objeto JSON válido."), False
        try:
            result = await self._mcp.call_tool(call.name, arguments, timeout=TOOL_SECONDS, raise_on_error=False)
            text = "\n".join(part.text for part in result.content if part.type == "text")
        except Exception as failure:  # noqa: BLE001 (los errores de la consulta ya vienen como respuesta: no responde)
            logger.warning("La herramienta %s no ha respondido: %s", call.name, type(failure).__name__)
            return ToolOutput(call.id, "La consulta no ha respondido a tiempo."), False
        if len(text) > MAX_OUTPUT:
            message = f"La respuesta es demasiado larga ({len(text)} caracteres). Pide algo más concreto."
            return ToolOutput(call.id, message), False
        return ToolOutput(call.id, text), not result.is_error
