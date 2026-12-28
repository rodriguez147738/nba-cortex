"""Líderes de una estadística en una temporada.

Lista cerrada de estadísticas (la columna SQL sale de este diccionario, nunca del cliente):
- de conteo (`pts`, `trb`, `ast`…): `per=game` (promedio, por defecto) o `per=total`;
- avanzadas que ya son una tasa (`per`, `ts_pct`, `usg_pct`, `bpm`…) o un acumulado (`ows`, `dws`, `ws`, `vorp`): `per`
  no se aplica. En `def_rtg` y `tov_pct` lidera el valor más bajo, como en Basketball-Reference.

Mínimo de partidos (promedios y tasas): en temporada regular, el 70 % de los partidos del equipo que más ha jugado
esa temporada, redondeado hacia arriba (58 de 82, el criterio actual de la NBA; las reglas oficiales antiguas varían
por época y no se reproducen). Es una regla uniforme: en 2020, con calendarios desiguales por la burbuja, se mide
contra los 75 de DAL. En la temporada en curso se calcula con los partidos jugados hasta ahora. En playoffs,
4 partidos (o los del equipo que más jugó, si fueron menos). En totales y acumulados no hay mínimo.

Las tasas son por minuto o por posesión: además exigen 15 minutos por cada partido del mínimo (870 en la regular de
2016, 60 en playoffs). Sin ese mínimo, en playoffs lideraban jugadores de minutos de la basura (Aaron Holiday, BPM
+49,1 en 20 minutos en 2022). Hasta 1951 no se registraban los minutos: esas temporadas solo tienen el de partidos.
El On-Off compara con los minutos de su equipo sin él, así que en playoffs pide los mismos también sin él: si no, Reggie
Miller lideraría 2001 con 28 posesiones de su equipo sin él. En temporada regular sobran siempre. En playoffs, los
minutos de estas dos se cuentan en los quintetos de los que salen, no en los de BBRef, redondeados: Ansu Sesay, con 60
minutos en BBRef y 59,3 en pista, lideraría 2002.
"""
from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Literal

import duckdb
from fastapi import APIRouter, Path, Query

from src.api.db import one, rows, scalar
from src.api.routes import NOT_FOUND, PLAYER_SEASONS, Db, PageParams, invalid
from src.api.schemas import LeadersPage

router = APIRouter(tags=["líderes"])

COUNTING = {"pts", "trb", "orb", "drb", "ast", "stl", "blk", "tov", "fg", "fg3", "ft", "mp"}
ON_COURT, ON_OFF = "on_court_plus_minus_per_100_poss", "net_plus_minus_per_100_poss"
LOWEST_FIRST = {"def_rtg", "tov_pct"}   # cuanto más bajo, mejor
# tasas: necesitan el mínimo de partidos y de minutos
RATE = {"per", "ts_pct", "efg_pct", "fg3a_rate", "fta_rate", "orb_pct", "drb_pct", "trb_pct", "ast_pct", "stl_pct",
        "blk_pct", "usg_pct", "off_rtg", "ws_per_48", "obpm", "dbpm", "bpm", ON_COURT, ON_OFF, *LOWEST_FIRST}
ACCUMULATED = {"ows", "dws", "ws", "vorp"}  # acumulados de la temporada: sin mínimo
STATS = sorted(COUNTING | RATE | ACCUMULATED)
# lista cerrada: aparece en /openapi.json (y en los argumentos tipados del MCP) y FastAPI rechaza el resto con 422
Stat = StrEnum("Stat", {s: s for s in STATS})
REGULAR_SHARE = 0.7
PLAYOFF_MIN_GAMES = 4
RATE_MINUTES_PER_GAME = 15


def min_games(db: duckdb.DuckDBPyConnection, season: int, season_type: str) -> int:
    most = scalar(db, "SELECT MAX(g) FROM fact_team_season WHERE season = ? AND season_type = ?",
                  [season, season_type]) or 0
    if season_type == "regular":
        return math.ceil(REGULAR_SHARE * most)
    return min(PLAYOFF_MIN_GAMES, most)


@router.get("/leaders/{season}", response_model=LeadersPage, responses=NOT_FOUND)
def leaders(season: Annotated[int, Path(ge=1947, le=2100)],
            stat: Annotated[Stat, Query(description="Estadística de la lista cerrada")],
            page: PageParams, db: Db,
            per: Annotated[Literal["game", "total"], Query()] = "game",
            season_type: Annotated[Literal["regular", "playoffs"],
                                   Query(description="El play-in no tiene estadísticas de temporada agregadas "
                                                     "(sí box scores de cada partido)")] = "regular"):
    """Clasificación de jugadores en una estadística. Traspasados: su temporada completa y sus equipos reales, en el
    orden en que jugó con ellos. En `def_rtg` y `tov_pct` lidera el valor más bajo; en el resto, el más alto.
    `on_court_plus_minus_per_100_poss` y `net_plus_minus_per_100_poss` existen desde 1997; en playoffs, el segundo pide
    además un mínimo de minutos de su equipo sin él (`min_off_minutes`).
    Puede haber varios con `rank` 1: las avanzadas que no salen de los totales del jugador se comparan con los decimales
    que publica Basketball-Reference (DRB% de 1995: 27,5 % los dos primeros), salvo esas dos en playoffs, sin redondear."""
    stat = stat.value  # nombre de columna de la lista blanca: es lo único que entra en el SQL
    info = one(db, "SELECT season_complete FROM dim_season WHERE season = ?", [season],
               not_found=f"No existe la temporada {season}")
    recorded = rows(db, f"""SELECT COUNT(*) AS players, COUNT({stat}) AS stat, COUNT(mp) AS minutes FROM {PLAYER_SEASONS}
                            WHERE season = ? AND season_type = ? AND is_season_total""", [season, season_type])[0]
    if not recorded["stat"]:
        if info["season_complete"]:
            reason = f"No hay datos de {stat} en {season} ({season_type}): no se registraba en esa época"
        elif season_type == "playoffs":
            reason = f"Los playoffs de {season} aún no se han jugado"
        else:
            reason = f"Aún no hay datos de {stat} en la temporada en curso ({season})"
        raise invalid("stat", reason, stat)

    # registrada solo en unos pocos equipos, sus líderes serían falsos: del TRB% de los playoffs de 1956 y 1957 solo hay
    # datos de Minneapolis (el único caso; cualquier otra está completa o casi)
    if 2 * recorded["stat"] < recorded["players"]:
        raise invalid("stat", f"No hay datos de {stat} en {season} ({season_type}) de todos los jugadores, solo de "
                              f"{recorded['stat']} de {recorded['players']}", stat)

    games = min_games(db, season, season_type)
    if stat in COUNTING:
        value = f"{stat} / g" if per == "game" else stat
        used_per, minimum, minutes = per, (games if per == "game" else None), None
    else:
        value, used_per = stat, None
        minimum = games if stat in RATE else None
        minutes = RATE_MINUTES_PER_GAME * games if stat in RATE and recorded["minutes"] else None
    from_lineups = season_type == "playoffs" and stat in (ON_COURT, ON_OFF)
    off_minutes = minutes if from_lineups and stat == ON_OFF else None
    ascending = stat in LOWEST_FIRST

    filters, params = "", [season, season_type, season, season_type]
    if minimum:
        filters, params = filters + " AND g >= ?", [*params, minimum]
    if minutes:
        filters, params = filters + f" AND {'on_minutes' if from_lineups else 'mp'} >= ?", [*params, minutes]
    if off_minutes:
        filters, params = filters + " AND off_minutes >= ?", [*params, off_minutes]
    base = f"""
        WITH tot AS (
            SELECT player_id, player_name, team_abbr, g, mp, on_minutes, off_minutes, {value} AS value
            FROM {PLAYER_SEASONS}
            WHERE season = ? AND season_type = ? AND is_season_total AND g > 0
        ), teams AS (  -- equipos de un traspasado en el orden de BBRef (stint 1, 2…)
            SELECT player_id, list(team_abbr ORDER BY stint) AS teams FROM fact_player_season
            WHERE season = ? AND season_type = ? AND NOT is_season_total GROUP BY player_id
        ), ranked AS (
            SELECT RANK() OVER (ORDER BY value {"ASC" if ascending else "DESC"}) AS rank, tot.player_id, player_name,
                   COALESCE(teams.teams, [tot.team_abbr]) AS teams, g, mp, value
            FROM tot LEFT JOIN teams USING (player_id)
            WHERE value IS NOT NULL{filters}
        )"""
    items = rows(db, base + " SELECT * FROM ranked ORDER BY rank, player_name, player_id LIMIT ? OFFSET ?",
                 [*params, page.limit, page.offset])
    total = scalar(db, base + " SELECT COUNT(*) FROM ranked", params)
    return {"items": items, "total": total, "season": season, "season_type": season_type, "stat": stat,
            "per": used_per, "ascending": ascending, "min_games": minimum, "min_minutes": minutes,
            "min_off_minutes": off_minutes}
