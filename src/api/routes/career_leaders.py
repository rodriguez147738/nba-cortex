"""Históricos: los jugadores con más puntos, rebotes, victorias… en toda su carrera, en temporada regular o en playoffs.

Totales de Basketball-Reference: la suma de la fila total de cada temporada (de un traspasado, la TOT), también la de la
temporada en curso tal y como esté, igual que la carrera de `/players/{player_id}`. Solo NBA y BAA: lo jugado en la ABA
no cuenta (Julius Erving, Artis Gilmore). Cada estadística suma desde que se registra (`since`): los robos y tapones de
quien jugó antes de 1974, solo desde ese año, como en las listas oficiales.

Las victorias no están en esos totales: se cuentan en los box scores, uno por partido jugado (`WINS_QUERY`). En los de
antes de 1980 faltan partidos (casi todos, de antes de 1960) y después, los de algún jugador suelto, así que a quien los
jugó le puede faltar alguna: `games_missing` dice cuántos partidos suyos no tienen box score. Se cuentan equipo a equipo,
y nunca más partidos que los de sus totales: en la temporada en curso los box scores llegan más lejos, y los de Don
Henriksen con Rochester en 1955 no tapan los 14 de Baltimore, que se anularon. De 1947 a 1986, además, la fuente copia a
veces la línea de un jugador en otro con el mismo apellido que no jugó (`COPIED_LINES`).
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

# Líneas copiadas de un compañero con el mismo apellido: los 32 puntos de Magic Johnson, también en Clay Johnson, con 0
# minutos, el 26 de noviembre de 1982. Los mismos puntos y tiros en los dos, y su equipo suma justo esos puntos de más. La
# copia es la que no tiene minutos; si los tienen los dos (o ninguno), la de a quien le sobran más puntos esa temporada.
COPIED_LINES = """
    SELECT b.game_id, b.player_id
    FROM fact_player_game b JOIN (
        SELECT b.game_id, b.is_home, sum(b.pts) - any_value(CASE WHEN b.is_home THEN g.home_pts ELSE g.away_pts END) AS extra
        FROM fact_player_game b JOIN fact_game g USING (game_id)
        WHERE b.season_type = ? AND b.season <= 1986 GROUP BY b.game_id, b.is_home
    ) o ON o.game_id = b.game_id AND o.is_home = b.is_home AND o.extra = b.pts AND b.pts > 0
    JOIN fact_player_game m ON m.game_id = b.game_id AND m.is_home = b.is_home AND m.player_id <> b.player_id
        AND m.pts = b.pts AND m.fg = b.fg AND m.ft = b.ft
        AND split_part(lower(m.player_name), ' ', -1) = split_part(lower(b.player_name), ' ', -1)
    QUALIFY row_number() OVER (PARTITION BY b.game_id, b.is_home ORDER BY coalesce(b.minutes, 0) > 0, (
        SELECT sum(x.pts) FROM fact_player_game x
        WHERE x.player_id = b.player_id AND x.season = b.season AND x.season_type = b.season_type
    ) - (
        SELECT sum(s.pts) FROM fact_player_season s
        WHERE s.player_id = b.player_id AND s.season = b.season AND s.season_type = b.season_type AND s.is_season_total
    ) DESC NULLS LAST, b.player_id) = 1"""
# Victorias de cada carrera y partidos sin box score, contados en cada temporada y equipo (`stint` 0 es el total de un
# traspasado). Si hay más box scores que partidos, sobran los últimos de la temporada en curso; en las terminadas, antes
# los que no tienen minutos (en las más antiguas no los tiene ninguno)
WINS_QUERY = f"""
    WITH stints AS (
        SELECT player_id, season, team_abbr, g FROM fact_player_season WHERE season_type = ? AND stint > 0
    ), copied AS ({COPIED_LINES}
    ), played AS (
        SELECT b.player_id, b.season, b.team_abbr, b.win
        FROM fact_player_game b JOIN stints s USING (player_id, season, team_abbr) JOIN dim_season d USING (season)
        WHERE b.season_type = ? AND NOT EXISTS (
            SELECT 1 FROM copied c WHERE c.game_id = b.game_id AND c.player_id = b.player_id)
        QUALIFY row_number() OVER (PARTITION BY b.player_id, b.season, b.team_abbr ORDER BY
            d.season_complete AND coalesce(b.minutes, 0) = 0, b.game_date, b.game_id) <= s.g
    ), counted AS (
        SELECT player_id, season, team_abbr, count(*) AS n, count(*) FILTER (WHERE win) AS wins
        FROM played GROUP BY player_id, season, team_abbr
    )
    SELECT s.player_id, CAST(sum(coalesce(c.wins, 0)) AS DOUBLE) AS wins, sum(s.g - coalesce(c.n, 0)) AS missing
    FROM stints s LEFT JOIN counted c USING (player_id, season, team_abbr) GROUP BY s.player_id"""


def _ranked(stats: list[str], season_type: str) -> tuple[str, list[Any]]:
    """SQL, con sus parámetros, de `ranked`: una fila por estadística y jugador que tenga algo de ella, con su puesto."""
    sums = "".join(f", CAST(sum({TOTALS[s]}) AS DOUBLE) AS {s}" for s in stats if s != WINS)
    params: list[Any] = [season_type]
    source, missing = "careers", "NULL"
    if WINS in stats:
        # el cruce, con las carreras ya sumadas: DuckDB 2.0.1 falla al ordenar por sumas hechas sobre un cruce
        # (`CAREER_QUERY` de players.py)
        source = f"(SELECT c.*, w.wins, w.missing FROM careers c JOIN ({WINS_QUERY}) w USING (player_id))"
        params += [season_type] * WINS_QUERY.count("?")
        missing = f"CASE WHEN stat = '{WINS}' THEN missing END"
    return f"""
        WITH careers AS MATERIALIZED (
            SELECT s.player_id, CAST(sum(s.g) AS BIGINT) AS games, count(*) AS n_seasons,
                   min(s.season) AS first_season, max(s.season) AS last_season{sums}
            FROM fact_player_season s WHERE s.season_type = ? AND s.is_season_total GROUP BY s.player_id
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
    """Primera temporada con datos de cada estadística; de las victorias, la primera con partidos."""
    first = ", ".join(f"min(s.season) FILTER (WHERE {TOTALS.get(s, 's.g')} IS NOT NULL) AS {s}" for s in stats)
    return rows(db, f"SELECT {first} FROM fact_player_season s WHERE s.season_type = ? AND s.is_season_total",
                [season_type])[0]


def _leaders(db: duckdb.DuckDBPyConnection, stats: list[str], season_type: str, limit: int,
             offset: int = 0) -> list[dict[str, Any]]:
    """Una página de la clasificación de cada estadística, en el orden de `stats`."""
    base, params = _ranked(stats, season_type)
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
    return {"season_type": season_type, "stats": _leaders(db, STATS, season_type, TOP)}


@router.get("/career-leaders/{season_type}/{stat}", response_model=CareerLeadersPage)
def career_leaders(season_type: SeasonType,
                   stat: Annotated[CareerStat, Path(description="Estadística de la lista cerrada")],
                   page: PageParams, db: Db):
    """Clasificación histórica de una estadística: el total de toda la carrera en ese tipo de temporada. Los empatados
    comparten puesto. En `wins`, `games_missing` son los partidos del jugador sin box score: puede haber ganado más."""
    return _leaders(db, [stat.value], season_type, page.limit, page.offset)[0]
