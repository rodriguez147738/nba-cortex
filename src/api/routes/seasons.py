from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from src.api.db import one, rows, scalar
from src.api.routes import NOT_FOUND, Db, PageParams
from src.api.schemas import Page, Season, SeasonDetail

router = APIRouter(tags=["temporadas"])

SEASON_COLUMNS = "season, league, era, era_name, season_complete, n_teams, champion_abbr, runner_up_abbr, finals_result"


@router.get("/seasons", response_model=Page[Season])
def list_seasons(page: PageParams, db: Db):
    """Temporadas (de la más reciente a la más antigua) con su época de datos, campeón y si ya terminó."""
    items = rows(db, f"SELECT {SEASON_COLUMNS} FROM dim_season ORDER BY season DESC LIMIT ? OFFSET ?",
                 [page.limit, page.offset])
    return {"items": items, "total": scalar(db, "SELECT COUNT(*) FROM dim_season")}


@router.get("/seasons/{season}", response_model=SeasonDetail, responses=NOT_FOUND)
def season_detail(season: Annotated[int, Path(ge=1947, le=2100)], db: Db):
    """Una temporada con la clasificación de todos sus equipos (balance de la regular, puestos y SRS), por puesto
    en la liga. La conferencia existe desde 1971; antes, solo la división."""
    info = one(db, f"SELECT {SEASON_COLUMNS} FROM dim_season WHERE season = ?", [season],
               not_found=f"No existe la temporada {season}")
    standings = rows(db, """
        SELECT t.team_abbr, t.team_name, t.franchise_id, t.conference, t.division, t.conference_rank,
               t.division_rank, t.league_rank, r.g, r.w, r.l, r.win_pct, r.srs, t.made_playoffs, t.played_play_in
        FROM dim_team_season t
        LEFT JOIN fact_team_season r
               ON r.season = t.season AND r.team_abbr = t.team_abbr AND r.season_type = 'regular'
        WHERE t.season = ?
        ORDER BY t.league_rank NULLS LAST, r.win_pct DESC NULLS LAST, t.team_abbr""", [season])
    return {**info, "standings": standings}
