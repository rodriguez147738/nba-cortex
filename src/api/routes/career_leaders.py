"""Históricos: los jugadores con más puntos, rebotes, victorias… en toda su carrera, en temporada regular o en playoffs.

Totales de Basketball-Reference: la suma de la fila total de cada temporada (de un traspasado, la TOT), también la de la
temporada en curso tal y como esté, igual que la carrera de `/players/{player_id}`. Solo NBA y BAA: lo jugado en la ABA
no cuenta (Julius Erving, Artis Gilmore). Cada estadística suma desde que se registra (`since`): los robos y tapones de
quien jugó antes de 1974, solo desde ese año, como en las listas oficiales.

Las victorias y los dobles-dobles no están en esos totales: se cuentan en los box scores (src/api/box_counts.py), y
`games_missing` dice cuántos partidos suyos quedan en duda. Los triples-dobles de temporada regular son el recuento oficial
de Basketball-Reference, que llega a donde no llegan los box scores antiguos (a Oscar Robertson, que hizo 181, le faltan las
asistencias en 13 partidos de 1961); los de playoffs no los publica, y se cuentan también.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

import duckdb
from fastapi import APIRouter, Path

from src.api.box_counts import box_counts_by, counted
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
# Cuántos hizo. Los triples-dobles de temporada regular son una columna; lo demás se cuenta (`counted`)
COUNTS = {"triple_doubles": "s.triple_doubles", "double_doubles": None}
STATS = ["pts", "g", WINS, *(s for s in TOTALS if s not in ("pts", "g")), *COUNTS]
CareerStat = StrEnum("CareerStat", {s: s for s in STATS})
TOP = 5  # los que salen de cada estadística en el resumen

SeasonType = Annotated[Literal["regular", "playoffs"], Path(description="Temporada regular o playoffs")]


# Solo lo que hizo con una franquicia, con cualquiera de sus nombres: las filas de sus equipos, y no la total (parámetro:
# `franchise_id`)
WITH_FRANCHISE = "(season, team_abbr) IN (SELECT (season, team_abbr) FROM dim_team_season WHERE franchise_id = ?)"


def _ranked(stats: list[str], season_type: str, franchise_id: int | None) -> tuple[str, list[Any]]:
    """SQL, con sus parámetros, de `ranked`: una fila por estadística y jugador que tenga algo de ella, con su puesto."""
    boxed = [s for s in stats if s in counted(season_type)]
    sums = "".join(f", CAST(sum({(TOTALS | COUNTS)[s]}) AS DOUBLE) AS {s}" for s in stats if s not in boxed)
    franchise = [] if franchise_id is None else [franchise_id]
    which = f"s.stint > 0 AND {WITH_FRANCHISE}" if franchise else "s.is_season_total"
    params: list[Any] = [season_type, *franchise]
    source, missing = "careers", "NULL"
    if boxed:
        # el cruce, con las carreras ya sumadas: DuckDB 2.0.1 falla al ordenar por sumas hechas sobre un cruce
        # (`CAREER_QUERY` de players.py)
        columns = ", ".join(f"b.{s}, b.{s}_missing" for s in boxed)
        counts = box_counts_by("player_id", WITH_FRANCHISE if franchise else "true")
        source = f"(SELECT c.*, {columns} FROM careers c JOIN ({counts}) b USING (player_id))"
        params += [season_type, season_type, *franchise]
        missing = f"CASE v.stat {' '.join(f"WHEN '{s}' THEN v.{s}_missing" for s in boxed)} END"
    return f"""
        WITH careers AS MATERIALIZED (
            SELECT s.player_id, CAST(sum(s.g) AS BIGINT) AS games, count(*) AS n_seasons,
                   min(s.season) AS first_season, max(s.season) AS last_season{sums}
            FROM fact_player_season s WHERE s.season_type = ? AND {which} GROUP BY s.player_id
        ), ranked AS (
            SELECT v.stat, RANK() OVER (PARTITION BY v.stat ORDER BY v.value DESC) AS rank,
                   row_number() OVER (PARTITION BY v.stat ORDER BY v.value DESC, p.player_name, v.player_id) AS position,
                   count(*) OVER (PARTITION BY v.stat) AS total,
                   count(*) OVER (PARTITION BY v.stat, v.value) AS n_tied,
                   v.player_id, p.player_name, v.value, v.games AS g, v.n_seasons, v.first_season, v.last_season,
                   {missing} AS games_missing
            FROM (UNPIVOT {source} ON {", ".join(stats)} INTO NAME stat VALUE value) v JOIN dim_player p USING (player_id)
            WHERE v.value > 0
        )""", params


def first_seasons(db: duckdb.DuckDBPyConnection, stats: list[str], season_type: str) -> dict[str, int | None]:
    """Primera temporada con datos de cada estadística; de las victorias, la primera con partidos, y de los dobles-dobles y
    los triples-dobles, la primera con rebotes."""
    recorded = TOTALS | {WINS: "s.g"} | dict.fromkeys(COUNTS, "s.trb")
    first = ", ".join(f"min(s.season) FILTER (WHERE {recorded[s]} IS NOT NULL) AS {s}" for s in stats)
    return rows(db, f"SELECT {first} FROM fact_player_season s WHERE s.season_type = ? AND s.is_season_total",
                [season_type])[0]


def leaders(db: duckdb.DuckDBPyConnection, stats: list[str], season_type: str, limit: int, offset: int = 0,
            franchise_id: int | None = None) -> list[dict[str, Any]]:
    """Una página de la clasificación de cada estadística, en el orden de `stats`: de toda la carrera o, con `franchise_id`,
    solo de lo que hizo cada uno con esa franquicia."""
    base, params = _ranked(stats, season_type, franchise_id)
    since = first_seasons(db, stats, season_type)
    pages = {s: {"stat": s, "season_type": season_type, "since": since[s], "total": 0, "tied_after": 0, "items": []}
             for s in stats}
    for item in rows(db, f"{base} SELECT * FROM ranked WHERE position > ? AND position <= ? ORDER BY stat, position",
                     [*params, offset, offset + limit]):
        page = pages[item["stat"]]
        page["items"].append(item)
        page["total"], page["tied_after"] = item["total"], item["rank"] + item["n_tied"] - 1 - item["position"]
    if offset and not any(p["items"] for p in pages.values()):  # más allá del final: no hay filas con el total
        for r in rows(db, f"{base} SELECT stat, count(*) AS n FROM ranked GROUP BY stat", params):
            pages[r["stat"]]["total"] = r["n"]
    return list(pages.values())


@router.get("/career-leaders/{season_type}", response_model=CareerLeadersSummary)
def career_leaders_summary(season_type: SeasonType, db: Db):
    """Los cinco primeros de la historia en cada estadística, en una sola petición."""
    return {"season_type": season_type, "stats": leaders(db, STATS, season_type, TOP)}


@router.get("/career-leaders/{season_type}/{stat}", response_model=CareerLeadersPage)
def career_leaders(season_type: SeasonType,
                   stat: Annotated[CareerStat, Path(description="Estadística de la lista cerrada")],
                   page: PageParams, db: Db):
    """Clasificación histórica de una estadística: el total de toda la carrera en ese tipo de temporada. Los empatados
    comparten puesto. En `wins`, `double_doubles` y los `triple_doubles` de playoffs, que se cuentan en los box scores,
    `games_missing` son los partidos del jugador en los que no se sabe: puede tener más."""
    return leaders(db, [stat.value], season_type, page.limit, page.offset)[0]
