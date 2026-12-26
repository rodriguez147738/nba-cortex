"""Quintetos All-NBA, All-Defensive y All-Rookie y elegidos para el All-Star de cada temporada (Basketball-Reference)."""
from __future__ import annotations

from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from src.api.db import rows
from src.api.routes import NOT_FOUND, SEASON_TEAMS, Db
from src.api.schemas import SeasonSelections, SelectionKind

router = APIRouter(tags=["premios"])

# Quintetos de `fact_all_league` de cada lista. Los de la BAA (1947-1949) son los que preceden a los All-NBA.
LINEUPS = {"all_nba": ["All-NBA", "All-BAA"], "all_defense": ["All-Defense"], "all_rookie": ["All-Rookie"]}
NAMES = {"all_nba": "All-NBA", "all_defense": "All-Defensive", "all_rookie": "All-Rookie", "all_star": "All-Star"}

LINEUP_PLAYERS = """
    SELECT season, team_number, NULL::VARCHAR AS all_star_team, player_id, player_name, position
    FROM fact_all_league WHERE list_contains(?, selection_type)"""

# `replaced` no sale en la API: en unos años marca solo a los que causaron baja y en otros también a sus sustitutos
# (1992: Bird y Wilkins, pero también Adams y Willis). En 2023 los equipos vienen sin «Team» («LeBron»)
ALL_STAR_PLAYERS = """
    SELECT season, NULL::BIGINT AS team_number,
           CASE WHEN all_star_team IN ('East', 'West') OR starts_with(all_star_team, 'Team ') THEN all_star_team
                ELSE 'Team ' || all_star_team END AS all_star_team,
           player_id, player_name, NULL::VARCHAR AS position
    FROM fact_all_star"""


@router.get("/selections/{kind}", response_model=SeasonSelections, responses=NOT_FOUND)
def selections(kind: SelectionKind, db: Db,
               season: Annotated[int | None, Query(ge=1947, le=2100,
                                                   description="Temporada; sin ella, la última con datos")] = None):
    """Los elegidos de una temporada, por quinteto (el primero, el segundo…) o por equipo del All-Star: `East` y `West`,
    los de los capitanes (`Team LeBron`, de 2018 a 2023) o tres equipos (2025 y 2026: `Team Stars`, `Team Stripes` y
    `Team World`). En cada quinteto, por posición (G, F, C) si consta, y por nombre; con empate en la votación puede
    haber más de cinco. En el All-Star, todos los elegidos, también los que causaron baja y sus sustitutos, sin
    distinguirlos. Con sus equipos de esa temporada regular, como en `/award-winners`: `teams` vacía si no la jugó
    (Magic Johnson, All-Star de 1992)."""
    players, params = (ALL_STAR_PLAYERS, []) if kind == "all_star" else (LINEUP_PLAYERS, [LINEUPS[kind]])
    years = [r["season"] for r in rows(db, f"SELECT DISTINCT season FROM ({players}) ORDER BY season DESC", params)]
    if season is None and years:
        season = years[0]
    if season not in years:
        raise HTTPException(404, f"No hay {NAMES[kind]}" + (f" de {season}" if season else ""))
    chosen = rows(db, f"""
        -- el nombre, el de su ficha: el de la lista puede traer espacios de más (Detlef Schrempf, All-Star de 1997)
        WITH teams AS ({SEASON_TEAMS}), p AS ({players})
        SELECT p.team_number, p.all_star_team, p.player_id, COALESCE(d.player_name, p.player_name) AS player_name,
               p.position, COALESCE(t.teams, []) AS teams
        FROM p LEFT JOIN dim_player d USING (player_id) LEFT JOIN teams t USING (season, player_id)
        WHERE p.season = ?
        ORDER BY p.team_number, p.all_star_team, list_position(['G', 'F', 'C'], p.position) NULLS LAST,
                 COALESCE(d.player_name, p.player_name), p.player_id""", [*params, season])
    groups = [{"team_number": number, "all_star_team": name, "players": list(group)}
              for (number, name), group in groupby(chosen, key=lambda r: (r["team_number"], r["all_star_team"]))]
    return {"kind": kind, "season": season,
            "previous": max((y for y in years if y < season), default=None),
            "next": min((y for y in years if y > season), default=None), "years": years, "groups": groups}
