"""Lo que el agente necesita de un LLM, sin nada propio de un proveedor. Cada proveedor es una clase que cumple `LLM`
(hoy, `OpenAILLM` en openai_llm.py): para cambiar de proveedor se escribe otra, y el agente, la API y las herramientas
siguen igual.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict[str, Any]  # JSON Schema de los argumentos


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON, tal y como lo escribió el modelo: puede no ser válido


@dataclass(frozen=True)
class ToolOutput:
    call_id: str
    text: str


@dataclass(frozen=True)
class Usage:
    """Tokens de una o varias llamadas. Los de entrada incluyen los que ya estaban en caché, que cuestan mucho menos."""
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(self.input_tokens + other.input_tokens, self.cached_tokens + other.cached_tokens,
                     self.output_tokens + other.output_tokens)


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Turn:
    """Lo que hizo el modelo en una llamada, al acabarla. `raw` es su salida en el formato del proveedor: se le devuelve
    intacta en la siguiente (lleva su razonamiento cifrado), y nadie más la mira."""
    tool_calls: tuple[ToolCall, ...] = ()
    complete: bool = True  # False: se cortó por el límite de longitud
    usage: Usage = Usage()
    raw: Sequence[Any] = field(default=(), repr=False)


# La conversación que se le manda al modelo, en orden
Item = Message | Turn | ToolOutput


class LLMError(Exception):
    """El modelo no ha podido responder. `busy`: es pasajero y se puede volver a intentar; `unavailable`: no se arregla
    solo (clave no válida, sin saldo, petición rechazada). El mensaje es para el registro: nunca lleva la pregunta ni la
    clave."""

    def __init__(self, code: Literal["busy", "unavailable"], message: str) -> None:
        super().__init__(message)
        self.code = code


class LLM(Protocol):
    model: str

    def stream(self, instructions: str, items: Sequence[Item], tools: Sequence[Tool],
               use_tools: bool = True) -> AsyncGenerator[TextDelta | Turn, None]:
        """Una llamada al modelo: el texto según lo escribe y, al final, siempre un `Turn`. Con `use_tools` falso conoce
        las herramientas, pero no puede pedirlas. Al cerrarlo a medias, corta la llamada. Lanza `LLMError`."""
        ...
