"""Históricos: los mejores promedios por partido de una temporada (los 50,4 puntos de Wilt Chamberlain en 1961-62), en
temporada regular o en playoffs.

Son promedios y no totales porque las temporadas no tienen los mismos partidos (50 en 1999, 82 en la mayoría). Para
entrar hay que llegar al mínimo de partidos de `/leaders/{season}` (leaders.py): 55 en las temporadas de 82 y 4 en
playoffs, así que los 43,7 puntos de Michael Jordan en los 3 partidos de 1986 no entran. Los traspasados cuentan con su
temporada completa. Solo temporadas terminadas: la que está en curso entra al acabar.

Los dobles-dobles y los triples-dobles (`COUNTS`) no son un promedio, sino cuántos hizo en toda la temporada, así que no
piden un mínimo de partidos. Salen de donde los de carrera (career_leaders.py).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any

import duckdb
from fastapi import APIRouter, Path

from src.api.box_counts import box_counts_by, counted
from src.api.db import rows, scalar
from src.api.routes import Db, PageParams
from src.api.routes.career_leaders import COUNTS, TOTALS, SeasonType, first_seasons
from src.api.routes.leaders import MIN_GAMES
from src.api.schemas import SeasonHighsPage, SeasonHighsSummary

router = APIRouter(tags=["históricos"])

STATS = [*(s for s in TOTALS if s != "g"), *COUNTS]  # la expresión SQL de cada una sale de ahí, nunca del cliente
SeasonStat = StrEnum("SeasonStat", {s: s for s in STATS})
LISTED = 500  # los que tiene cada lista
TOP = 5       # los que salen de cada estadística en el resumen


def _values(stat: str, season_type: str) -> tuple[str, list[Any]]:
    """SQL, con sus parámetros, del valor de cada jugador en cada temporada terminada."""
    where = "s.season_type = ? AND s.is_season_total AND d.season_complete"
    if stat in TOTALS:  # promedio por partido, con un mínimo de partidos
        return f"""
            SELECT s.player_id, s.season, s.team_abbr, s.g, CAST({TOTALS[stat]} AS DOUBLE) / s.g AS value,
                   NULL AS games_missing
            FROM fact_player_season s JOIN dim_season d USING (season)
            JOIN (SELECT t.season, {MIN_GAMES[season_type]} AS min_games FROM fact_team_season t
                  WHERE t.season_type = ? GROUP BY t.season) m USING (season)
            WHERE {where} AND s.g >= m.min_games""", [season_type, season_type]
    if stat not in counted(season_type):
        return f"""
            SELECT s.player_id, s.season, s.team_abbr, s.g, CAST({COUNTS[stat]} AS DOUBLE) AS value, NULL AS games_missing
            FROM fact_player_season s JOIN dim_season d USING (season) WHERE {where}""", [season_type]
    return f"""
        SELECT s.player_id, s.season, s.team_abbr, s.g, b.{stat} AS value, b.{stat}_missing AS games_missing
        FROM fact_player_season s JOIN dim_season d USING (season)
        JOIN ({box_counts_by('player_id, season')}) b USING (player_id, season) WHERE {where}""", [season_type] * 3


def _highs(db: duckdb.DuckDBPyConnection, stat: str, season_type: str, limit: int, offset: int = 0) -> dict[str, Any]:
    """Una página de los mejores valores. A igualdad, comparten puesto y va antes el más antiguo."""
    values, params = _values(stat, season_type)
    best = f"""
        SELECT *, count(*) OVER (PARTITION BY value) AS n_tied FROM ({values}) WHERE value > 0
        ORDER BY value DESC, season, player_id LIMIT {LISTED}"""
    items = rows(db, f"""
        WITH page AS MATERIALIZED (
            SELECT *, RANK() OVER (ORDER BY value DESC) AS rank, count(*) OVER () AS total FROM ({best})
            ORDER BY value DESC, season, player_id LIMIT ? OFFSET ?
        ), teams AS (  -- equipos de un traspasado en el orden de BBRef (stint 1, 2…)
            SELECT s.player_id, s.season, list(s.team_abbr ORDER BY s.stint) AS teams
            FROM fact_player_season s JOIN page USING (player_id, season)
            WHERE s.season_type = ? AND NOT s.is_season_total GROUP BY s.player_id, s.season
        )
        SELECT b.rank, b.player_id, p.player_name, b.value, b.season, b.g, b.games_missing, b.total, b.n_tied,
               coalesce(t.teams, [b.team_abbr]) AS teams
        FROM page b JOIN dim_player p USING (player_id) LEFT JOIN teams t USING (player_id, season)
        ORDER BY b.value DESC, b.season, b.player_id""", [*params, limit, offset, season_type])
    # una página más allá del final no trae filas de las que leer cuántas hay
    count = items[0]["total"] if items else scalar(db, f"SELECT count(*) FROM ({best})", params)
    return {"items": items, "total": count, "stat": stat, "season_type": season_type,
            "tied_after": items[-1]["rank"] - 1 + items[-1]["n_tied"] - offset - len(items) if items else 0}


@router.get("/season-highs/{season_type}", response_model=SeasonHighsSummary)
def season_highs_summary(season_type: SeasonType, db: Db):
    """Los cinco mejores promedios de la historia en una temporada, de cada estadística (y los que más dobles-dobles y
    triples-dobles hicieron), en una sola petición."""
    since = first_seasons(db, STATS, season_type)
    return {"season_type": season_type,
            "stats": [{**_highs(db, stat, season_type, TOP), "since": since[stat]} for stat in STATS]}


@router.get("/season-highs/{season_type}/{stat}", response_model=SeasonHighsPage)
def season_highs(season_type: SeasonType,
                 stat: Annotated[SeasonStat, Path(description="Estadística de la lista cerrada")],
                 page: PageParams, db: Db):
    """Los 500 mejores promedios por partido de la historia en una temporada terminada, con un mínimo de partidos: en
    regular, 55 de 82 (45 en 2020 y 2021, 42 en 2012, 30 en 1999 y el 65 % hasta 1967); en playoffs, 4. En
    `double_doubles` y `triple_doubles` no es un promedio, sino cuántos hizo, sin mínimo de partidos; `games_missing` son
    los partidos en los que no se sabe. Los empatados comparten puesto."""
    return {**_highs(db, stat.value, season_type, page.limit, page.offset),
            "since": first_seasons(db, [stat.value], season_type)[stat.value]}
