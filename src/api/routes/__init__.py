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

# Avanzadas que salen de los totales: numerador, denominador y los totales que necesitan. Gold las guarda redondeadas a
# tres decimales, y ordenar por ellas empataba a jugadores que no lo están (eFG% de 2023: Gafford 73,16 % y Powell
# 73,23 %). Con números enteros, para que dos cocientes iguales (3/6 y 4/8) sigan empatados.
FROM_TOTALS = {
    "efg_pct": ("2 * s.fg + coalesce(s.fg3, 0)", "2 * s.fga", ("fg", "fga")),
    "ts_pct": ("100 * s.pts", "200 * s.fga + 88 * s.fta", ("pts", "fga", "fta")),
    "fg3a_rate": ("s.fg3a", "s.fga", ("fg3a", "fga")),
    "fta_rate": ("s.fta", "s.fga", ("fta", "fga")),
    "tov_pct": ("100 * s.tov", "100 * s.fga + 44 * s.fta + 100 * s.tov", ("tov", "fga", "fta")),
}
_EXACT = ", ".join(f"({num}) / nullif({den}, 0) AS {stat}" for stat, (num, den, _) in FROM_TOTALS.items())
# sin minutos no hay BPM, aunque la fuente dé uno (Nemanja Nedović, playoffs de 2014: -1000)
_WITH_MINUTES = ", ".join(f"CASE WHEN s.mp = 0 THEN NULL ELSE s.{c} END AS {c}" for c in ("obpm", "dbpm", "bpm"))
# Las temporadas de cada jugador con todas sus avanzadas. El +/- con él en pista y su diferencia con el equipo sin él
# (desde 1997) son de Basketball-Reference en temporada regular; en playoffs, que su tabla no trae, los calcula Gold con
# los quintetos (y con ellos, los minutos y las posesiones de su equipo con él y sin él).
PLAYER_SEASONS = f"""(
    SELECT s.* REPLACE ({_EXACT}, {_WITH_MINUTES}),
           coalesce(b.on_court_plus_minus_per_100_poss, o.on_court_plus_minus_per_100_poss)
               AS on_court_plus_minus_per_100_poss,
           coalesce(b.net_plus_minus_per_100_poss, o.net_plus_minus_per_100_poss) AS net_plus_minus_per_100_poss,
           o.on_minutes, o.off_minutes, o.on_poss, o.off_poss
    FROM fact_player_season s
    LEFT JOIN fact_player_season_pbp b
      ON s.season_type = 'regular' AND b.season = s.season AND b.player_id = s.player_id AND b.team_abbr = s.team_abbr
    LEFT JOIN fact_player_playoff_on_off o
      ON s.season_type = 'playoffs' AND o.season = s.season AND o.player_id = s.player_id
         AND o.team_abbr = s.team_abbr)"""

Db = Annotated[duckdb.DuckDBPyConnection, Depends(get_db)]
PageParams = Annotated[Pagination, Depends(pagination)]
