"""Históricos: los jugadores con más puntos, rebotes, victorias… en toda su carrera, en temporada regular o en playoffs.

Totales de Basketball-Reference: la suma de la fila total de cada temporada (de un traspasado, la TOT), también la de la
temporada en curso tal y como esté, igual que la carrera de `/players/{player_id}`. Solo NBA y BAA: lo jugado en la ABA
no cuenta (Julius Erving, Artis Gilmore). Cada estadística suma desde que se registra (`since`): los robos y tapones de
quien jugó antes de 1974, solo desde ese año, como en las listas oficiales.

Las victorias no están en esos totales: se cuentan en los box scores, uno por partido jugado (`WINS_QUERY`). En los de
antes de 1980 faltan partidos (casi todos, de antes de 1960) y después, los de algún jugador suelto, así que a quien los
jugó le puede faltar alguna: `games_missing` dice cuántos partidos suyos no tienen box score. Se cuentan equipo a equipo,
y nunca más partidos que los de sus totales: en la temporada en curso los box scores llegan más lejos, y los de Don
Henriksen con Rochester en 1955 no tapan los 14 de Baltimore, que se anularon. La excepción es quien solo cuadra con sus
totales si se cuentan todos: a Bobby Lewis le constan 73 partidos en 1970, pero los minutos y los puntos son los de 78.

La fuente, además, se equivoca a veces de jugador. Hasta 1984 copia la línea de uno también en otro con el mismo apellido
que no jugó (`COPIED_LINES`), y en unos pocos partidos se la apunta solo a un compañero (`TEAMMATE_LINES`) o al equipo
rival (`OTHER_TEAM_LINES`). Y da como de temporada regular los desempates de 1950, 1956 y 1957 (`TIEBREAKERS`).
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
# copia es la que no tiene minutos; si los tienen los dos (o ninguno), la que no tiene rebotes, que la fuente no copia; y si
# tampoco eso las distingue, la de a quien le sobran más puntos esa temporada. Se buscan hasta 1986; la última es de 1984.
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
    QUALIFY row_number() OVER (PARTITION BY b.game_id, b.is_home ORDER BY coalesce(b.minutes, 0) > 0, coalesce(b.trb, 0) > 0, (
        SELECT sum(x.pts) FROM fact_player_game x
        WHERE x.player_id = b.player_id AND x.season = b.season AND x.season_type = b.season_type
    ) - (
        SELECT sum(s.pts) FROM fact_player_season s
        WHERE s.player_id = b.player_id AND s.season = b.season AND s.season_type = b.season_type AND s.is_season_total
    ) DESC NULLS LAST, b.player_id) = 1"""
# Partidos apuntados a un compañero: (a quién, de quién son). Al primero le sobran en la temporada y al segundo le faltan,
# y las sumas de los dos cuadran con sus totales oficiales al cambiarlos (tests/test_api_data.py lo comprueba)
TEAMMATE_LINES = {
    ("jonesed01", "jonesoz01"): """0028400039 0028400040 0028400112 0028400268 0028400339 0028400352 0028400392 0028400400
        0028400417 0028400439 0028400506 0028400527 0028400558 0028400651 0028400667 0028400695 0028400725 0028400743
        0028400765 0028400861 0028400877 0028400900 0028400909 0028400938""",
    ("thompbe01", "thompmy01"): """0028400076 0028400129 0028400138 0028400163 0028400168 0028400361 0028400459 0028400600
        0028400662""",
    ("jonesch01", "jonesca01"): "0028400171 0028400234 0028400278 0028400305",
    ("johnscl01", "johnsge03"): "0028400785 0028400845",
    ("wilkida01", "bensoke01"): "0028400609",
    ("willigu01", "willifr01"): "0028500342 0028500348 0028500356",
    ("johnsfr01", "johnsge03"): "0028500136",
    ("toneyan01", "woodle01"): "0028500151",
    ("willira01", "willibu01"): "0028500372",
    ("kingch01", "kingri01"): "0029300228",
    ("peelean01", "millean01"): "0029400099",
    ("edwarke01", "floydsl01"): "0029400638",
    ("thompbi01", "thompmy01"): "0048600068",
}
# Partidos de un traspasado apuntados al equipo rival, con el que también jugó esa temporada: partido y jugador, con su
# equipo de verdad. En el marcador, a uno le sobran justo esos puntos y al otro le faltan
OTHER_TEAM_LINES = {
    ("0026200028", "naullwi01"): "NYK", ("0027700367", "shumajo01"): "DET", ("0027700694", "dickede01"): "CHI",
    ("0027900365", "jonesdw01"): "CHI", ("0028200175", "mokespa01"): "CLE",
}
MOVED_LINES = ", ".join(
    [f"('{game}', '{wrong}', '{real}', NULL)" for (wrong, real), games in TEAMMATE_LINES.items() for game in games.split()]
    + [f"('{game}', '{player}', '{player}', '{team}')" for (game, player), team in OTHER_TEAM_LINES.items()])
# Desempates por un puesto en los playoffs (1950, 1956 y 1957): la fuente los da como de temporada regular, pero los totales
# no los cuentan. En 1948 hubo dos más y en 1950 otro, sin box score
TIEBREAKERS = "'0024900563', '0025500289', '0025500290', '0025600289', '0025600290'"
# Victorias de cada carrera y partidos sin box score, contados en cada temporada y equipo (`stint` 0 es el total de un
# traspasado). Si hay más box scores que partidos, sobran los últimos de la temporada en curso. En las terminadas, el que
# trae justo lo que le sobra al jugador sobre su total; si ninguno, los que no tienen minutos, y si no, también los últimos.
# Pero si con todos cuadra lo demás (los minutos, con uno de margen por el redondeo), no sobra ninguno de los que jugó
WINS_QUERY = f"""
    WITH stints AS (
        SELECT player_id, season, team_abbr, g, pts, fg, ft, trb, ast, mp
        FROM fact_player_season WHERE season_type = ? AND stint > 0
    ), copied AS ({COPIED_LINES}
    ), lines AS (
        SELECT coalesce(m.real_id, b.player_id) AS player_id, b.season, coalesce(m.team_abbr, b.team_abbr) AS team_abbr,
               CASE WHEN m.team_abbr IS NULL THEN b.win ELSE NOT b.win END AS win,
               b.game_id, b.game_date, coalesce(b.minutes, 0) AS mp, coalesce(b.pts, 0) AS pts, coalesce(b.fg, 0) AS fg,
               coalesce(b.ft, 0) AS ft, coalesce(b.trb, 0) AS trb, coalesce(b.ast, 0) AS ast
        FROM fact_player_game b
        LEFT JOIN (VALUES {MOVED_LINES}) m(game_id, player_id, real_id, team_abbr) USING (game_id, player_id)
        WHERE b.season_type = ? AND b.game_id NOT IN ({TIEBREAKERS}) AND NOT EXISTS (
            SELECT 1 FROM copied c WHERE c.game_id = b.game_id AND c.player_id = b.player_id)
    ), sums AS (
        SELECT player_id, season, team_abbr, count(*) AS n, count(*) FILTER (WHERE win) AS wins, sum(pts) AS pts,
               sum(fg) AS fg, sum(ft) AS ft, sum(trb) AS trb, sum(ast) AS ast, sum(mp) AS mp
        FROM lines GROUP BY player_id, season, team_abbr
    ), left_over AS (
        SELECT l.player_id, l.season, l.team_abbr, l.win
        FROM lines l JOIN stints s USING (player_id, season, team_abbr) JOIN sums t USING (player_id, season, team_abbr)
        JOIN dim_season d USING (season)
        WHERE t.n > s.g
        QUALIFY row_number() OVER (PARTITION BY l.player_id, l.season, l.team_abbr ORDER BY
            d.season_complete AND coalesce(l.pts = t.pts - s.pts AND l.fg = t.fg - s.fg AND l.ft = t.ft - s.ft, false),
            d.season_complete AND l.mp = 0, l.game_date, l.game_id) > s.g
            AND NOT coalesce(d.season_complete AND l.mp > 0 AND t.pts = s.pts AND t.fg = s.fg AND t.ft = s.ft
                AND t.trb = s.trb AND t.ast = s.ast AND abs(t.mp - s.mp) <= 1, false)
    ), left_over_wins AS (
        SELECT player_id, season, team_abbr, count(*) AS wins FROM left_over WHERE win GROUP BY player_id, season, team_abbr
    )
    SELECT s.player_id, CAST(sum(coalesce(t.wins, 0) - coalesce(o.wins, 0)) AS DOUBLE) AS wins,
           sum(greatest(s.g - coalesce(t.n, 0), 0)) AS missing
    FROM stints s LEFT JOIN sums t USING (player_id, season, team_abbr)
    LEFT JOIN left_over_wins o USING (player_id, season, team_abbr) GROUP BY s.player_id"""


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
