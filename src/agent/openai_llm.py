"""El LLM del agente con OpenAI (Responses API). Es el único fichero que sabe de este proveedor.

Variables de entorno:
- OPENAI_API_KEY: la clave. Sin ella no hay agente. Nunca se escribe en el registro ni sale en un error.
- NBA_CORTEX_LLM_MODEL: el modelo (gpt-6-luna).
- NBA_CORTEX_LLM_EFFORT: cuánto razona antes de responder (low; también none, medium, high…): más es mejor, más lento y
  más caro.

Nada se guarda en OpenAI (`store=False`): en cada llamada se manda la conversación entera, con la salida anterior del
modelo tal cual, que incluye su razonamiento cifrado. Guía:
https://developers.openai.com/api/docs/guides/function-calling
"""
from __future__ import annotations

import os
from collections.abc import AsyncGenerator, Sequence
from typing import Any, Self

import openai

from src.agent.llm import Item, LLMError, Message, TextDelta, Tool, ToolCall, ToolOutput, Turn, Usage

MODEL, EFFORT = "gpt-6-luna", "low"
MAX_OUTPUT_TOKENS = 8_000  # de una llamada, con el razonamiento: una respuesta normal no llega a 1.000
TIMEOUT = 60.0             # segundos sin recibir nada
# 429 que no se arregla esperando: la cuenta no tiene saldo
NO_CREDIT = {"insufficient_quota", "billing_not_active"}
# los que sí, cuando el error llega con la respuesta empezada; el resto (una pregunta que no acepta…) se repetiría
TEMPORARY = {"server_error", "rate_limit_exceeded", None}


def to_input(items: Sequence[Item]) -> list[Any]:
    """La conversación en el formato de `input`."""
    out: list[Any] = []
    for item in items:
        match item:
            case Message(role, text):
                # `phase`: de sus mensajes anteriores solo se reenvía la respuesta, no lo que contaba mientras buscaba
                out.append({"role": role, "content": text} | ({"phase": "final_answer"} if role == "assistant" else {}))
            case ToolOutput(call_id, text):
                out.append({"type": "function_call_output", "call_id": call_id, "output": text})
            case Turn(raw=raw):
                out.extend(raw)
    return out


def to_error(error: openai.APIError) -> LLMError:
    """Sin el mensaje de OpenAI, que puede repetir parte de la clave o de la pregunta: solo el tipo y los códigos."""
    status = getattr(error, "status_code", None)
    what = f"{type(error).__name__} (estado {status}, código {error.code})"
    temporary = (isinstance(error, openai.APIConnectionError) or status in (408, 409, 429) or (status or 0) >= 500
                 or (status is None and error.code in TEMPORARY))
    return LLMError("busy" if temporary and error.code not in NO_CREDIT else "unavailable", what)


class OpenAILLM:
    def __init__(self, client: openai.AsyncOpenAI | None = None) -> None:
        self.model = os.environ.get("NBA_CORTEX_LLM_MODEL") or MODEL
        self._effort = os.environ.get("NBA_CORTEX_LLM_EFFORT") or EFFORT
        self._client = client or openai.AsyncOpenAI(timeout=TIMEOUT, max_retries=1)  # la clave la lee de OPENAI_API_KEY

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.close()

    async def stream(self, instructions: str, items: Sequence[Item], tools: Sequence[Tool],
                     use_tools: bool = True) -> AsyncGenerator[TextDelta | Turn, None]:
        try:
            events = await self._client.responses.create(
                model=self.model, instructions=instructions, input=to_input(items),
                # `strict` exigiría que todos los argumentos fueran obligatorios; los comprueba el servidor MCP
                tools=[{"type": "function", "name": t.name, "description": t.description, "parameters": t.schema,
                        "strict": False} for t in tools],
                tool_choice="auto" if use_tools else "none",
                reasoning={"effort": self._effort},  # type: ignore[typeddict-item]
                max_output_tokens=MAX_OUTPUT_TOKENS, prompt_cache_key="nba-cortex", store=False,
                include=["reasoning.encrypted_content"], stream=True)
            async with events:
                async for event in events:
                    match event.type:
                        case "response.output_text.delta" | "response.refusal.delta":
                            yield TextDelta(event.delta)
                        case "response.completed" | "response.incomplete":
                            yield to_turn(event.response, complete=event.type == "response.completed")
                            return
                        case "response.failed":
                            code = event.response.error.code if event.response.error else None
                            raise LLMError("busy" if code in TEMPORARY else "unavailable",
                                           f"response.failed (código {code})")
                        case "error":
                            raise LLMError("busy" if event.code in TEMPORARY else "unavailable",
                                           f"error (código {event.code})")
        except openai.APIError as error:
            raise to_error(error) from None
        raise LLMError("busy", "la respuesta se cortó sin acabar")


def to_turn(response: Any, complete: bool) -> Turn:
    usage = response.usage
    # de una respuesta cortada no se ejecuta nada: los argumentos pueden estar a medias
    calls = tuple(ToolCall(o.call_id, o.name, o.arguments)
                  for o in response.output if o.type == "function_call" and complete)
    spent = Usage(usage.input_tokens, usage.input_tokens_details.cached_tokens, usage.output_tokens) if usage else Usage()
    return Turn(tool_calls=calls, complete=complete, raw=response.output, usage=spent)
