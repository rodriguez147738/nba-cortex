from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from src.api.db import one, rows
from src.api.routes import NOT_FOUND, Db
from src.api.schemas import TeamSeasonDetail

router = APIRouter(tags=["equipos"])

RECORD = "g, w, l, win_pct, mov, srs, off_rtg, def_rtg, net_rtg, pace"


@router.get("/teams/{team_abbr}/{season}", response_model=TeamSeasonDetail, responses=NOT_FOUND)
def team_season(team_abbr: Annotated[str, Path(pattern=r"^[A-Za-z]{2,4}$",
                                               description="Abreviatura BBRef de esa temporada")],
                season: Annotated[int, Path(ge=1947, le=2100)], db: Db):
    """Balance, clasificación, plantilla con sus estadísticas y series de playoffs de un equipo en una temporada."""
    abbr = team_abbr.upper()
    team = one(db, """
        SELECT season, team_abbr, team_name, franchise_id, season_complete, conference, division, conference_rank,
               division_rank, league_rank, made_playoffs, played_play_in
        FROM dim_team_season WHERE team_abbr = ? AND season = ?""", [abbr, season],
               not_found=f"No existe {abbr} en la temporada {season}")
    records = {r.pop("season_type"): r for r in rows(db, f"""
        SELECT season_type, {RECORD} FROM fact_team_season WHERE team_abbr = ? AND season = ?""", [abbr, season])}
    roster = rows(db, """
        SELECT player_id, player_name, season_type, pos, age, g, gs,
               CASE WHEN g > 0 THEN mp / g END AS mp_per_g, CASE WHEN g > 0 THEN pts / g END AS pts_per_g,
               CASE WHEN g > 0 THEN trb / g END AS trb_per_g, CASE WHEN g > 0 THEN ast / g END AS ast_per_g, per, ws
        FROM fact_player_season WHERE team_abbr = ? AND season = ?
        ORDER BY season_type DESC, mp DESC NULLS LAST, g DESC NULLS LAST, player_name, player_id""", [abbr, season])
    # `stage`: en 1954 la primera fase fue una liguilla (round_robin), no eliminatorias
    series = rows(db, """
        SELECT series_id, stage, round_num, round_name,
               CASE WHEN winner_abbr = ? THEN loser_abbr ELSE winner_abbr END AS opponent_abbr,
               winner_abbr = ? AS won, series_result
        FROM fact_playoff_series WHERE season = ? AND ? IN (winner_abbr, loser_abbr)
        ORDER BY round_num, start_date, series_id""", [abbr, abbr, season, abbr])
    return {**team, "regular": records.get("regular"), "playoffs": records.get("playoffs"), "roster": roster,
            "series": series}
