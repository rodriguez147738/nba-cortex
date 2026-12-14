"""Líderes de una estadística en una temporada.

Lista cerrada de estadísticas (la columna SQL sale de este diccionario, nunca del cliente):
- de conteo (`pts`, `trb`, `ast`…): `per=game` (promedio, por defecto) o `per=total`;
- avanzadas que ya son una tasa (`per`, `bpm`, `ws_per_48`) o un acumulado (`ws`, `vorp`): `per` no se aplica.

Mínimo de partidos (promedios y tasas): en temporada regular, el 70 % de los partidos del equipo que más ha jugado
esa temporada, redondeado hacia arriba (58 de 82, el criterio actual de la NBA; las reglas oficiales antiguas varían
por época y no se reproducen). En la temporada en curso se calcula con los partidos jugados hasta ahora. En playoffs,
4 partidos (o los del equipo que más jugó, si fueron menos). En totales y acumulados no hay mínimo.
"""
from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Literal

import duckdb
from fastapi import APIRouter, HTTPException, Path, Query

from src.api.db import one, rows, scalar
from src.api.routes import Db, PageParams
from src.api.schemas import LeadersPage

router = APIRouter(tags=["líderes"])

COUNTING = {"pts", "trb", "orb", "drb", "ast", "stl", "blk", "tov", "fg", "fg3", "ft", "mp"}
RATE = {"per", "bpm", "ws_per_48"}      # tasas: necesitan el mínimo de partidos
ACCUMULATED = {"ws", "vorp"}            # acumulados de la temporada: sin mínimo
STATS = sorted(COUNTING | RATE | ACCUMULATED)
# lista cerrada: aparece en /openapi.json (y en los argumentos tipados del MCP) y FastAPI rechaza el resto con 422
Stat = StrEnum("Stat", {s: s for s in STATS})
REGULAR_SHARE = 0.7
PLAYOFF_MIN_GAMES = 4


def min_games(db: duckdb.DuckDBPyConnection, season: int, season_type: str) -> int:
    most = scalar(db, "SELECT MAX(g) FROM fact_team_season WHERE season = ? AND season_type = ?",
                  [season, season_type]) or 0
    if season_type == "regular":
        return math.ceil(REGULAR_SHARE * most)
    return min(PLAYOFF_MIN_GAMES, most)


@router.get("/leaders/{season}", response_model=LeadersPage)
def leaders(season: Annotated[int, Path(ge=1947, le=2100)],
            stat: Annotated[Stat, Query(description="Estadística de la lista cerrada")],
            page: PageParams, db: Db,
            per: Annotated[Literal["game", "total"], Query()] = "game",
            season_type: Annotated[Literal["regular", "playoffs"],
                                   Query(description="El play-in no tiene estadísticas de jugador")] = "regular"):
    """Clasificación de jugadores en una estadística. Traspasados: su temporada completa y sus equipos reales, en el
    orden en que jugó con ellos."""
    stat = stat.value  # nombre de columna de la lista blanca: es lo único que entra en el SQL
    info = one(db, "SELECT season_complete FROM dim_season WHERE season = ?", [season],
               not_found=f"No existe la temporada {season}")
    if not scalar(db, f"""SELECT COUNT({stat}) FROM fact_player_season
                          WHERE season = ? AND season_type = ? AND is_season_total""", [season, season_type]):
        if info["season_complete"]:
            reason = f"no hay datos de {stat} en {season} ({season_type}): no se registraba en esa época"
        elif season_type == "playoffs":
            reason = f"los playoffs de {season} aún no se han jugado"
        else:
            reason = f"aún no hay datos de {stat} en la temporada en curso ({season})"
        raise HTTPException(422, reason[0].upper() + reason[1:])

    if stat in COUNTING:
        value = f"{stat} / g" if per == "game" else stat
        used_per, minimum = per, (min_games(db, season, season_type) if per == "game" else None)
    else:
        value, used_per = stat, None
        minimum = min_games(db, season, season_type) if stat in RATE else None

    params = [season, season_type] * 3 + [minimum or 0]
    # equipos de un traspasado por fecha de su primer partido con cada uno (sin box score: por partidos jugados)
    base = f"""
        WITH tot AS (
            SELECT player_id, player_name, team_abbr, g, {value} AS value FROM fact_player_season
            WHERE season = ? AND season_type = ? AND is_season_total AND g > 0
        ), first_games AS (
            SELECT player_id, team_abbr, MIN(game_date) AS first_game FROM fact_player_game
            WHERE season = ? AND season_type = ? AND player_id IS NOT NULL GROUP BY ALL
        ), teams AS (
            SELECT s.player_id, list(s.team_abbr ORDER BY f.first_game NULLS LAST, s.g DESC, s.team_abbr) AS teams
            FROM fact_player_season s LEFT JOIN first_games f USING (player_id, team_abbr)
            WHERE s.season = ? AND s.season_type = ? AND NOT s.is_season_total GROUP BY s.player_id
        ), ranked AS (
            SELECT RANK() OVER (ORDER BY value DESC) AS rank, tot.player_id, player_name,
                   COALESCE(teams.teams, [tot.team_abbr]) AS teams, g, value
            FROM tot LEFT JOIN teams USING (player_id)
            WHERE value IS NOT NULL AND g >= ?
        )"""
    items = rows(db, base + " SELECT * FROM ranked ORDER BY rank, player_name, player_id LIMIT ? OFFSET ?",
                 [*params, page.limit, page.offset])
    total = scalar(db, base + " SELECT COUNT(*) FROM ranked", params)
    return {"items": items, "total": total, "season": season, "season_type": season_type, "stat": stat,
            "per": used_per, "min_games": minimum}
