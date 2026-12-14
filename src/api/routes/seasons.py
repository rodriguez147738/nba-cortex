from __future__ import annotations

from fastapi import APIRouter

from src.api.db import rows, scalar
from src.api.routes import Db, PageParams
from src.api.schemas import Page, Season

router = APIRouter(tags=["temporadas"])


@router.get("/seasons", response_model=Page[Season])
def list_seasons(page: PageParams, db: Db):
    """Temporadas (de la más reciente a la más antigua) con su época de datos, campeón y si ya terminó."""
    items = rows(db, """
        SELECT season, league, era, era_name, season_complete, n_teams, champion_abbr, runner_up_abbr, finals_result
        FROM dim_season ORDER BY season DESC LIMIT ? OFFSET ?""", [page.limit, page.offset])
    return {"items": items, "total": scalar(db, "SELECT COUNT(*) FROM dim_season")}
