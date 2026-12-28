"""Históricos: los jugadores con más puntos, rebotes, victorias… en toda su carrera, en temporada regular o en playoffs.

Totales de Basketball-Reference: la suma de la fila total de cada temporada (de un traspasado, la TOT), también la de la
temporada en curso tal y como esté, igual que la carrera de `/players/{player_id}`. Solo NBA y BAA: lo jugado en la ABA
no cuenta (Julius Erving, Artis Gilmore). Cada estadística suma desde que se registra (`since`): los robos y tapones de
quien jugó antes de 1974, solo desde ese año, como en las listas oficiales.

Las victorias no están en esos totales: se cuentan en los box scores, uno por partido jugado. En los de antes de 1970
faltan partidos (la mayoría, hasta 1960), así que a quien jugó entonces le puede faltar alguna: `games_missing` dice
cuántos partidos suyos no tienen box score (después, solo los de algún jugador suelto). En la temporada en curso los box
scores llegan más lejos que los totales: se cuentan solo los partidos que ya están en los totales, para que las victorias
y los partidos sean de los mismos.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

import duckdb
from fastapi import APIRouter, Path

from src.api.db import rows
from src.api.routes import Db, PageParams
from src.api.schemas import CareerLeadersPage, CareerLeadersSummary

router = APIRouter(tags=["históricos"])

WINS = "wins"
# Lista cerrada: la expresión SQL sale de aquí, nunca del cliente. Los tiros de dos son los de campo menos los triples:
# hasta 1979, todos (Gold deja nulos `fg2` y `fg2a` en esas temporadas regulares).
TOTALS = {
    "pts": "s.pts", "g": "s.g", "mp": "s.mp",
    "fg": "s.fg", "fga": "s.fga", "fg2": "s.fg - coalesce(s.fg3, 0)", "fg2a": "s.fga - coalesce(s.fg3a, 0)",
    "fg3": "s.fg3", "fg3a": "s.fg3a", "ft": "s.ft", "fta": "s.fta",
    "trb": "s.trb", "orb": "s.orb", "drb": "s.drb", "ast": "s.ast", "stl": "s.stl", "blk": "s.blk",
    "tov": "s.tov", "pf": "s.pf",
}
STATS = ["pts", "g", WINS, *(s for s in TOTALS if s not in ("pts", "g"))]
CareerStat = StrEnum("CareerStat", {s: s for s in STATS})
TOP = 5  # los que salen de cada estadística en el resumen

SeasonType = Annotated[Literal["regular", "playoffs"], Path(description="Temporada regular o playoffs")]

# Un partido por fila; en la temporada en curso, los primeros `g` de cada jugador (los que ya cuentan sus totales)
PLAYED = """
    SELECT b.player_id, b.win FROM fact_player_game b JOIN dim_season d USING (season)
    WHERE b.season_type = ? AND d.season_complete AND b.player_id IS NOT NULL
    UNION ALL
    SELECT b.player_id, b.win FROM fact_player_game b JOIN dim_season d USING (season)
    JOIN fact_player_season s ON s.player_id = b.player_id AND s.season = b.season AND s.season_type = b.season_type
                             AND s.is_season_total
    WHERE b.season_type = ? AND NOT d.season_complete
    QUALIFY row_number() OVER (PARTITION BY b.player_id, b.season ORDER BY b.game_date, b.game_id) <= s.g"""


def _ranked(stats: list[str], season_type: str) -> tuple[str, list[Any]]:
    """SQL, con sus parámetros, de `ranked`: una fila por estadística y jugador que tenga algo de ella, con su puesto."""
    sums = "".join(f", CAST(sum({TOTALS[s]}) AS DOUBLE) AS {s}" for s in stats if s != WINS)
    params: list[Any] = [season_type]
    source, missing = "careers", "NULL"
    if WINS in stats:
        # el cruce, con las carreras ya sumadas: DuckDB 2.0.1 falla al ordenar por sumas hechas sobre un cruce
        # (`CAREER_QUERY` de players.py)
        source = f"""(SELECT c.*, w.wins, greatest(c.games - w.played, 0) AS missing FROM careers c LEFT JOIN (
                          SELECT player_id, count(*) AS played, CAST(count(*) FILTER (WHERE win) AS DOUBLE) AS wins
                          FROM ({PLAYED}) GROUP BY player_id) w USING (player_id))"""
        params += [season_type, season_type]
        missing = f"CASE WHEN stat = '{WINS}' THEN missing END"
    return f"""
        WITH careers AS MATERIALIZED (
            SELECT s.player_id, CAST(sum(s.g) AS BIGINT) AS games, count(*) AS n_seasons,
                   min(s.season) AS first_season, max(s.season) AS last_season{sums}
            FROM fact_player_season s WHERE s.season_type = ? AND s.is_season_total GROUP BY s.player_id
        ), ranked AS (
            SELECT v.stat, RANK() OVER (PARTITION BY v.stat ORDER BY v.value DESC) AS rank,
                   row_number() OVER (PARTITION BY v.stat ORDER BY v.value DESC, p.player_name, v.player_id) AS position,
                   v.player_id, p.player_name, v.value, v.games AS g, v.n_seasons, v.first_season, v.last_season,
                   {missing} AS games_missing
            FROM (UNPIVOT {source} ON {", ".join(stats)} INTO NAME stat VALUE value) v JOIN dim_player p USING (player_id)
            WHERE v.value > 0
        )""", params


def first_seasons(db: duckdb.DuckDBPyConnection, stats: list[str], season_type: str) -> dict[str, int | None]:
    """Primera temporada con datos de cada estadística; de las victorias, la primera con partidos."""
    first = ", ".join(f"min(s.season) FILTER (WHERE {TOTALS.get(s, 's.g')} IS NOT NULL) AS {s}" for s in stats)
    return rows(db, f"SELECT {first} FROM fact_player_season s WHERE s.season_type = ? AND s.is_season_total",
                [season_type])[0]


def _leaders(db: duckdb.DuckDBPyConnection, stats: list[str], season_type: str, limit: int,
             offset: int = 0) -> list[dict[str, Any]]:
    """Una página de la clasificación de cada estadística, en el orden de `stats`."""
    base, params = _ranked(stats, season_type)
    totals = {r["stat"]: r["n"] for r in rows(db, f"{base} SELECT stat, count(*) AS n FROM ranked GROUP BY stat", params)}
    since = first_seasons(db, stats, season_type)
    pages = {s: {"stat": s, "season_type": season_type, "since": since[s], "total": totals.get(s, 0), "items": []}
             for s in stats}
    for item in rows(db, f"{base} SELECT * FROM ranked WHERE position > ? AND position <= ? ORDER BY stat, position",
                     [*params, offset, offset + limit]):
        pages[item["stat"]]["items"].append(item)
    return list(pages.values())


@router.get("/career-leaders/{season_type}", response_model=CareerLeadersSummary)
def career_leaders_summary(season_type: SeasonType, db: Db):
    """Los cinco primeros de la historia en cada estadística, en una sola petición."""
    return {"season_type": season_type, "stats": _leaders(db, STATS, season_type, TOP)}


@router.get("/career-leaders/{season_type}/{stat}", response_model=CareerLeadersPage)
def career_leaders(season_type: SeasonType,
                   stat: Annotated[CareerStat, Path(description="Estadística de la lista cerrada")],
                   page: PageParams, db: Db):
    """Clasificación histórica de una estadística: el total de toda la carrera en ese tipo de temporada. Los empatados
    comparten puesto. En `wins`, `games_missing` son los partidos del jugador sin box score: puede haber ganado más."""
    return _leaders(db, [stat.value], season_type, page.limit, page.offset)[0]
