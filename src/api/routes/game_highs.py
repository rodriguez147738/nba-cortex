"""Históricos: las mejores marcas en un solo partido (los 100 puntos de Wilt Chamberlain), en temporada regular o en
playoffs. El play-in no cuenta en ninguna de las dos, como en las listas oficiales.

Salen de los box scores de cada partido (NBA.com). Cada marca es de un jugador en un partido, así que un jugador puede
repetir. De los partidos antiguos no están todos, ni con todos los datos: `complete_since` es la primera temporada, de esa
fase, desde la que todos los años hay como mucho dos partidos sin la estadística y los box scores suman entre el 97 y el
102 % de los totales oficiales. En los tapones y los triples solo cuenta lo segundo (hay partidos sin ninguno); en el +/-,
que no tiene total oficial, lo primero; y los tiros de dos intentados piden también, desde 1980, los triples intentados.
Antes puede faltar alguna marca: los 63 puntos de Joe Fulks en 1949 no están. Después solo faltan datos sueltos de algún
jugador (en 1985, Eddie Johnson, de Kansas City, no tiene ningún robo).

La fuente tiene además alguna marca falsa, que no sale (`WRONG_MARKS`).

Sin las faltas personales: el tope es de seis, y la fuente tiene partidos con los puntos copiados en su columna (Don Ohl,
«23 faltas» el 22 de enero de 1963).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any

import duckdb
from fastapi import APIRouter, Path

from src.api.db import rows, scalar
from src.api.routes import Db, PageParams
from src.api.routes.career_leaders import SeasonType
from src.api.schemas import GameHighsPage, GameHighsSummary

router = APIRouter(tags=["históricos"])

# Lista cerrada: la expresión SQL sale de aquí, nunca del cliente. Con cada una, su `complete_since` en temporada regular
# y en playoffs (tests/test_api_data.py los vuelve a calcular con los datos reales). Los tiros de dos son los de campo menos
# los triples, que antes de 1980 son 0; si después no constan (57 triples de 1983, sin sus intentos), tampoco los de dos
STATS = {
    "pts": ("b.pts", 1955, 1954), "mp": ("b.minutes", 1983, 1975), "plus_minus": ("b.plus_minus", 1997, 1997),
    "fg": ("b.fg", 1955, 1954), "fga": ("b.fga", 1983, 1962),
    "fg2": ("b.fg - b.fg3", 1955, 1954), "fg2a": ("b.fga - b.fg3a", 1984, 1962),
    "fg3": ("b.fg3", 1980, 1980), "fg3a": ("b.fg3a", 1984, 1980), "ft": ("b.ft", 1955, 1954),
    "fta": ("b.fta", 1955, 1956), "trb": ("b.trb", 1978, 1962), "orb": ("b.orb", 1984, 1984),
    "drb": ("b.drb", 1984, 1984), "ast": ("b.ast", 1981, 1965), "stl": ("b.stl", 1984, 1983),
    "blk": ("b.blk", 1984, 1983), "tov": ("b.tov", 1984, 1983),
}
# Marcas falsas de la fuente, por estadística: (partido, jugador). A cada uno le sobra la diferencia con su total oficial
# de la temporada, y solo cabe en ese partido: Walt Bellamy, 3 de 38 en tiros libres, suma 29 intentos de más. Los otros
# dos casos: Cleo Hill, 2 de 50 en 20 minutos (su equipo tiró 106 veces, y sin él ya van 101), y los Lakers del
# 0026400003, con el doble justo de intentos que de tiros libres anotados todos ellos (Baylor, 24; West, 30)
WRONG_MARKS = {
    "fga": [("0026100332", "hillcl01")], "fg2a": [("0026100332", "hillcl01")],
    "fta": [("0026300167", "bellawa01"), ("0026400003", "westje01"), ("0026400003", "bayloel01"),
            ("0046200325", "westje01")],
    "stl": [("0028600376", "wilsoot01")], "tov": [("0028600249", "leverfa01")],
}
GameStat = StrEnum("GameStat", {s: s for s in STATS})
LISTED = 500  # las que tiene cada lista: más abajo hay miles de partidos empatados
TOP = 5       # las que salen de cada estadística en el resumen


def _highs(db: duckdb.DuckDBPyConnection, stat: str, season_type: str, limit: int, offset: int = 0) -> dict[str, Any]:
    """Una página de las mejores marcas. A igualdad, comparten puesto y va antes la más antigua."""
    value, *complete_since = STATS[stat]
    wrong = "".join(f" AND NOT (b.game_id = '{game}' AND b.player_id = '{player}')"
                    for game, player in WRONG_MARKS.get(stat, []))
    marks = f"b.season_type = ? AND b.player_id IS NOT NULL AND {value} > 0{wrong}"
    best = f"""
        SELECT b.player_id, b.game_id, b.season, b.game_date, b.team_abbr, b.is_home, b.win,
               CAST({value} AS DOUBLE) AS value
        FROM fact_player_game b WHERE {marks}
        ORDER BY value DESC, b.game_date, b.game_id, b.player_id LIMIT {LISTED}"""
    items = rows(db, f"""
        WITH best AS MATERIALIZED ({best})
        SELECT RANK() OVER (ORDER BY t.value DESC) AS rank, t.player_id, p.player_name, t.value, t.game_id, t.season,
               CAST(t.game_date AS DATE) AS game_date, t.team_abbr, t.is_home, t.win,
               CASE WHEN t.is_home THEN g.away_team_abbr ELSE g.home_team_abbr END AS opp_team_abbr,
               CASE WHEN t.is_home THEN g.home_pts ELSE g.away_pts END AS team_pts,
               CASE WHEN t.is_home THEN g.away_pts ELSE g.home_pts END AS opp_pts,
               count(*) OVER () AS total
        FROM best t JOIN dim_player p USING (player_id) JOIN fact_game g USING (game_id)
        ORDER BY t.value DESC, t.game_date, t.game_id, t.player_id LIMIT ? OFFSET ?""", [season_type, limit, offset])
    # una página más allá del final no trae filas de las que leer cuántas hay
    total = items[0]["total"] if items else scalar(db, f"SELECT count(*) FROM ({best})", [season_type])
    same = scalar(db, f"SELECT count(*) FROM fact_player_game b WHERE {marks} AND {value} = ?",
                  [season_type, items[-1]["value"]]) if items else 0
    return {"items": items, "total": total, "stat": stat, "season_type": season_type,
            "complete_since": complete_since[season_type == "playoffs"],
            "tied_after": items[-1]["rank"] - 1 + same - offset - len(items) if items else 0}


@router.get("/game-highs/{season_type}", response_model=GameHighsSummary)
def game_highs_summary(season_type: SeasonType, db: Db):
    """Las cinco mejores marcas de la historia en un partido, de cada estadística, en una sola petición."""
    return {"season_type": season_type, "stats": [_highs(db, stat, season_type, TOP) for stat in STATS]}


@router.get("/game-highs/{season_type}/{stat}", response_model=GameHighsPage)
def game_highs(season_type: SeasonType,
               stat: Annotated[GameStat, Path(description="Estadística de la lista cerrada")],
               page: PageParams, db: Db):
    """Las 500 mejores marcas de la historia en un partido, con su partido y su resultado. Las empatadas comparten
    puesto y van de la más antigua a la más reciente, también en el corte: en la última página, `tied_after` son las que
    igualan a la última y no han cabido. Antes de `complete_since` puede faltar alguna."""
    return _highs(db, stat.value, season_type, page.limit, page.offset)
