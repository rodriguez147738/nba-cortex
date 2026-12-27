"""Routers de la API, uno por recurso. Parámetros comunes: paginación `?limit=` (1-500, 50) y `?offset=`.

Errores con un único formato por código, el que declara /openapi.json:
- 422: el de validación de FastAPI, `{"detail": [{"type", "loc", "msg", "input"}]}`, también en las comprobaciones
  propias de una ruta (`invalid`);
- 404: `{"detail": "..."}` (`ErrorMessage`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

import duckdb
from fastapi import Depends, Query
from fastapi.exceptions import RequestValidationError

from src.api.db import get_db
from src.api.schemas import ErrorMessage

MAX_OFFSET = 1_000_000  # más que cualquier lista de la API; evita enteros que DuckDB no admite (500)
NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorMessage, "description": "No existe"}}


@dataclass(frozen=True)
class Pagination:
    limit: int
    offset: int


def pagination(limit: Annotated[int, Query(ge=1, le=500)] = 50,
               offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0) -> Pagination:
    return Pagination(limit, offset)


def invalid(field: str, message: str, value: Any = None) -> RequestValidationError:
    """Error 422 de un parámetro de consulta con el mismo formato que la validación automática de FastAPI."""
    return RequestValidationError([{"type": "value_error", "loc": ("query", field), "msg": message, "input": value}])


# Equipos de cada jugador en cada temporada regular (`teams`): los de un traspasado, en orden (stint), o el único;
# nunca TOT. Solo constantes en el SQL.
SEASON_TEAMS = """
    SELECT season, player_id,
           COALESCE(list(team_abbr ORDER BY stint) FILTER (WHERE NOT is_season_total),
                    list(team_abbr) FILTER (WHERE is_season_total)) AS teams
    FROM fact_player_season WHERE season_type = 'regular' GROUP BY season, player_id"""

# Las temporadas de cada jugador con todas sus avanzadas. El +/- con él en pista y su diferencia con el equipo sin él
# (desde 1997) solo existen en temporada regular. Antes del triple (1980) el eFG% es el porcentaje de tiros de campo: la
# fuente lo trae así en los playoffs y vacío en la temporada regular.
PLAYER_SEASONS = """(
    SELECT s.* REPLACE (CASE WHEN s.season < 1980 THEN s.fg_pct ELSE s.efg_pct END AS efg_pct),
           b.on_court_plus_minus_per_100_poss, b.net_plus_minus_per_100_poss
    FROM fact_player_season s LEFT JOIN fact_player_season_pbp b
      ON s.season_type = 'regular' AND b.season = s.season AND b.player_id = s.player_id AND b.team_abbr = s.team_abbr)"""

Db = Annotated[duckdb.DuckDBPyConnection, Depends(get_db)]
PageParams = Annotated[Pagination, Depends(pagination)]
