"""Chat con el agente LLM (F5, src/agent/): una pregunta y su respuesta en streaming (Server-Sent Events)."""
from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.sse import EventSourceResponse

from src.api.schemas import ChatEvent, ChatRequest

MAX_BODY = 250_000  # bytes: MAX_CHAT caracteres ocupan como mucho 160.000


class PrivateRoute(APIRoute):
    """Los errores de validación no repiten lo que se envió (`input` a null): volvería entero al cliente y, si no se
    puede codificar (medio emoji), la pregunta acabaría en el registro con la traza de un 500."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def private(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                raise RequestValidationError([{**e, "input": None} for e in error.errors()]) from None

        return private


router = APIRouter(tags=["chat"], route_class=PrivateRoute)

# sin `model`: FastAPI los documentaría como text/event-stream, el tipo de la ruta, y los errores son JSON
ERROR_JSON = {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorMessage"}}}
ERRORS: dict[int | str, dict[str, Any]] = {
    413: {"content": ERROR_JSON, "description": "La petición es demasiado grande"},
    429: {"content": ERROR_JSON, "description": "Demasiadas preguntas: `Retry-After` dice cuántos segundos esperar"},
    503: {"content": ERROR_JSON, "description": "El servidor no tiene configurado el LLM"}}


async def admitted(request: Request, chat: ChatRequest) -> ChatRequest:
    """La petición, si es válida y cabe en los topes. Va en una dependencia porque, una vez empezado el streaming, ya no
    se puede responder con otro código."""
    if request.app.state.agent is None:
        raise HTTPException(503, "El asistente no está configurado en este servidor")
    wait = request.app.state.chat_limits.admit(request.client.host if request.client else "")
    if wait:
        when = "dentro de un momento" if wait <= 60 else "más tarde"
        raise HTTPException(429, f"Demasiadas preguntas seguidas: vuelve a intentarlo {when}",
                            headers={"Retry-After": str(wait)})
    return chat


@router.post("/chat", response_class=EventSourceResponse, responses=ERRORS, max_body_size=MAX_BODY)
async def chat(request: Request, question: Annotated[ChatRequest, Depends(admitted)]) -> AsyncIterator[ChatEvent]:
    """Responde a la última pregunta de la conversación con los datos de NBA Cortex. Cada evento es un objeto JSON en
    `data:`, y el último siempre es `done` o `error`. Si el cliente corta la conexión, el agente para."""
    async with aclosing(request.app.state.agent.answer(question.messages)) as events:
        async for event in events:
            yield event
