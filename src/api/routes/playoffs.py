from __future__ import annotations

from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Path

from src.api.db import one, rows
from src.api.routes import NOT_FOUND, Db
from src.api.routes.games import game_summary
from src.api.schemas import PlayoffBracket

router = APIRouter(tags=["playoffs"])


@router.get("/playoffs/{season}", response_model=PlayoffBracket, responses=NOT_FOUND)
def playoff_bracket(season: Annotated[int, Path(ge=1947, le=2100)], db: Db):
    """Cuadro de playoffs: series por ronda, con su resultado y sus partidos."""
    info = one(db, "SELECT season, season_complete, champion_abbr FROM dim_season WHERE season = ?", [season],
               not_found=f"No existe la temporada {season}")
    series = rows(db, """
        SELECT series_id, stage, round_num, round_name, winner_abbr, loser_abbr, winner_wins, loser_wins, series_result,
               CAST(start_date AS DATE) AS start_date, CAST(end_date AS DATE) AS end_date
        FROM fact_playoff_series WHERE season = ? ORDER BY round_num, series_id""", [season])
    games = defaultdict(list)
    for g in rows(db, """
            SELECT game_id, CAST(game_date AS DATE) AS game_date, series_game_number, series_id,
                   home_team_abbr, home_franchise_id, home_pts, away_team_abbr, away_franchise_id, away_pts
            FROM fact_game WHERE season = ? AND season_type = 'playoffs' AND series_id IS NOT NULL
            ORDER BY game_date, game_id""", [season]):
        summary = game_summary(g)
        games[summary.pop("series_id")].append(summary)
    return {**info, "series": [{**s, "games": games.get(s["series_id"], [])} for s in series]}
