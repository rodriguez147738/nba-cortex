"""El agente en la consola, para probarlo sin la web (gasta saldo del LLM):

    python -m src.agent "¿Quién ganó el MVP de 2015-16?"   una pregunta
    python -m src.agent                                    una conversación; se acaba con una línea vacía

La clave del LLM se lee del entorno o del `.env` de la raíz del proyecto.
"""
from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from dotenv import load_dotenv

from src.agent.agent import Agent
from src.api.main import create_app
from src.api.schemas import ChatDone, ChatError, ChatMessage, ChatText, ChatToolCall
from src.common import paths


@asynccontextmanager
async def running_agent() -> AsyncIterator[Agent]:
    """El mismo agente de la API, sin servidor."""
    load_dotenv(paths.PROJECT_ROOT / ".env")
    app = create_app()
    async with app.router.lifespan_context(app):
        if app.state.agent is None:
            sys.exit("Falta la clave del LLM: define OPENAI_API_KEY en el entorno o en el .env de la raíz (README.md)")
        yield app.state.agent


async def reply(agent: Agent, messages: Sequence[ChatMessage]) -> str:
    """Escribe la respuesta según llega, con las consultas que hace y lo que gasta, y la devuelve."""
    text = ""
    async for event in agent.answer(messages):
        match event:
            case ChatText(delta=delta):
                text += delta
                print(delta, end="", flush=True)
            case ChatToolCall(name=name, arguments=arguments):
                text = ""
                print(f"\n  → {name} {json.dumps(arguments, ensure_ascii=False)}", file=sys.stderr)
            case ChatError(message=message):
                print(f"\n{message}", file=sys.stderr)
            case ChatDone():
                print(f"\n  [{event.input_tokens} tokens de entrada ({event.cached_tokens} en caché), {event.output_tokens} de "
                      "salida]", file=sys.stderr)
    return text


async def main(question: str) -> None:
    async with running_agent() as agent:
        if question:
            await reply(agent, [ChatMessage(role="user", content=question)])
            return
        messages: list[ChatMessage] = []
        while line := (await asyncio.to_thread(input, "\n> ")).strip():
            messages.append(ChatMessage(role="user", content=line))
            if answer := await reply(agent, messages):
                messages.append(ChatMessage(role="assistant", content=answer))
            else:
                messages.pop()


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):  # la consola de Windows no usa UTF-8 por defecto
        stream.reconfigure(encoding="utf-8")
    asyncio.run(main(" ".join(sys.argv[1:]).strip()))
