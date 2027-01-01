"""Pone en marcha el agente dentro de la API: elige el LLM y le conecta el servidor MCP, en el mismo proceso."""
from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from src.agent.agent import Agent
from src.agent.llm import LLM


def configured_llm() -> AbstractAsyncContextManager[LLM] | None:
    """El LLM que hay configurado, o None. Aquí se añadiría otro proveedor."""
    if not os.environ.get("OPENAI_API_KEY"):
        return None
    from src.agent.openai_llm import OpenAILLM  # aquí: solo hace falta si se usa

    return OpenAILLM()


@asynccontextmanager
async def open_agent(app: FastAPI) -> AsyncIterator[Agent | None]:
    """El agente, mientras la API `app` esté en marcha; None si no hay ningún LLM configurado."""
    opening = configured_llm()
    if opening is None:
        yield None
        return
    async with opening as llm, connect(app, llm) as agent:
        yield agent


@asynccontextmanager
async def connect(app: FastAPI, llm: LLM) -> AsyncIterator[Agent]:
    """Un agente con `llm` y las herramientas MCP, que consultan a `app`."""
    # aquí: FastMCP tarda en cargar, y el servidor MCP importa la API, que importa este módulo
    from fastmcp import Client

    from src.mcp_server.server import create_server

    async with Client(create_server(app=app)) as mcp:
        yield await Agent.create(llm, mcp)
