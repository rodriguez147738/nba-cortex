from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query

from src.api.db import one, rows, scalar
from src.api.routes import Db, PageParams
from src.api.schemas import Page, PlayerDetail, PlayerSearchItem

router = APIRouter(tags=["jugadores"])

PLAYER_ID = Path(pattern=r"^[a-z.'-]{1,12}\d{2}$", description="ID de Basketball-Reference (jamesle01)")
PER_GAME = ["mp", "pts", "trb", "ast", "stl", "blk"]
# nombre sin acentos ni mayúsculas: "doncic" encuentra a Dončić
NORMALIZED_NAME = "strip_accents(lower(player_name))"


@router.get("/players", response_model=Page[PlayerSearchItem])
def search_players(q: Annotated[str, Query(min_length=2, max_length=60, description="Parte del nombre (lillard)")],
                   page: PageParams, db: Db):
    """Búsqueda por nombre, sin distinguir acentos ni mayúsculas. Primero el nombre exacto y luego los más recientes."""
    text = q.strip().lower()
    if len(text) < 2:
        raise HTTPException(422, "La búsqueda necesita al menos 2 caracteres que no sean espacios")
    literal = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{literal}%"
    where = f"{NORMALIZED_NAME} LIKE strip_accents(?) ESCAPE '\\'"
    items = rows(db, f"""
        SELECT player_id, player_name, position, from_season, to_season, hall_of_fame FROM dim_player
        WHERE {where}
        ORDER BY {NORMALIZED_NAME} = strip_accents(?) DESC, to_season DESC NULLS LAST, player_name, player_id
        LIMIT ? OFFSET ?""", [pattern, text, page.limit, page.offset])
    return {"items": items, "total": scalar(db, f"SELECT COUNT(*) FROM dim_player WHERE {where}", [pattern])}


@router.get("/players/{player_id}", response_model=PlayerDetail)
def player_detail(player_id: Annotated[str, PLAYER_ID], db: Db):
    """Ficha, temporadas (regular y playoffs; de un traspasado, la fila TOT y luego sus equipos en el orden en que
    jugó con ellos) y premios."""
    bio = one(db, """
        SELECT player_id, player_name, nba_person_id, position, height_in, weight_lb,
               CAST(birth_date AS DATE) AS birth_date, country, colleges, from_season, to_season, hall_of_fame,
               draft_year, draft_round, draft_number
        FROM dim_player WHERE player_id = ?""", [player_id], not_found=f"No existe el jugador {player_id}")
    per_game = ", ".join(f"CASE WHEN s.g > 0 THEN s.{c} / s.g END AS {c}_per_g" for c in PER_GAME)
    seasons = rows(db, f"""
        WITH first_games AS (
            SELECT season, season_type, team_abbr, MIN(game_date) AS first_game FROM fact_player_game
            WHERE player_id = ? GROUP BY ALL
        )
        SELECT s.season, s.season_type, s.team_abbr, s.is_season_total, s.n_teams, s.age, s.pos, s.g, s.gs, s.mp,
               s.pts, s.trb, s.ast, s.stl, s.blk, s.tov, {per_game}, s.fg_pct, s.fg3_pct, s.ft_pct, s.efg_pct,
               s.ts_pct, s.per, s.ws, s.bpm, s.vorp
        FROM fact_player_season s LEFT JOIN first_games f USING (season, season_type, team_abbr)
        WHERE s.player_id = ?
        ORDER BY s.season, s.season_type DESC, s.is_season_total DESC, f.first_game NULLS LAST, s.g DESC""",
                   [player_id, player_id])
    awards = rows(db, """SELECT season, award, award_share, first_place_votes, COALESCE(winner, FALSE) AS winner
                         FROM fact_award_vote WHERE player_id = ? ORDER BY season, award""", [player_id])
    all_league = rows(db, """SELECT season, selection_type, team_number FROM fact_all_league WHERE player_id = ?
                             ORDER BY season, selection_type""", [player_id])
    all_star = [r["season"] for r in rows(
        db, "SELECT DISTINCT season FROM fact_all_star WHERE player_id = ? ORDER BY 1", [player_id])]
    return {**bio, "seasons": seasons, "awards": awards, "all_league": all_league, "all_star_seasons": all_star}
