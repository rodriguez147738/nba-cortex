"""Tope de preguntas al chat: cada una gasta saldo del LLM, y la API no pide cuenta ni contraseña.

Tres topes: por minuto y por día para cada cliente (su IP), para que uno solo no gaste lo de todos, y por día entre
todos, que es el que acota el gasto. Se cuentan en memoria: al reiniciar la API empiezan de cero, y con varios procesos
cada uno lleva su cuenta. Detrás de un proxy, uvicorn tiene que fiarse de él (`--proxy-headers --forwarded-allow-ips`) o
todos los usuarios parecerán el mismo cliente.
"""
from __future__ import annotations

import math
import os
import time
from collections import deque
from collections.abc import Callable
from typing import Self

MINUTE, DAY = 60.0, 86_400.0


def _free_at(admitted: list[float], most: int, window: float, now: float) -> float:
    """Cuándo cabe otra pregunta: ya, o cuando salga de la ventana la que la está llenando. Con un tope de 0, nunca."""
    if len(admitted) < most:
        return now
    return (admitted[-most] if most else now) + window


class ChatLimits:
    def __init__(self, per_minute: int = 6, per_client: int = 50, per_day: int = 200,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._per_minute, self._per_client, self._per_day, self._clock = per_minute, per_client, per_day, clock
        self._admitted: deque[tuple[float, str]] = deque()  # las de las últimas 24 horas: como mucho, per_day

    @classmethod
    def from_env(cls) -> Self:
        names = {"per_minute": "NBA_CORTEX_CHAT_PER_MINUTE", "per_client": "NBA_CORTEX_CHAT_PER_CLIENT",
                 "per_day": "NBA_CORTEX_CHAT_PER_DAY"}
        return cls(**{limit: int(os.environ[name]) for limit, name in names.items() if os.environ.get(name)})

    def admit(self, client: str) -> int:
        """Apunta una pregunta de `client` y devuelve 0; si no cabe, no la apunta y devuelve los segundos que tiene que
        esperar."""
        now = self._clock()
        while self._admitted and self._admitted[0][0] <= now - DAY:
            self._admitted.popleft()
        everyone = [at for at, _ in self._admitted]
        mine = [at for at, who in self._admitted if who == client]
        recent = [at for at in mine if at > now - MINUTE]
        free_at = max(_free_at(everyone, self._per_day, DAY, now), _free_at(mine, self._per_client, DAY, now),
                      _free_at(recent, self._per_minute, MINUTE, now))
        if free_at > now:
            return max(1, math.ceil(free_at - now))
        self._admitted.append((now, client))
        return 0
