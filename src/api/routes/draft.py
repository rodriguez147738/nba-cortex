"""Draft de un año: todas las elecciones (Basketball-Reference, NBA/BAA, 1947-hoy)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path

from src.api.db import rows
from src.api.routes import NOT_FOUND, Db
from src.api.schemas import Draft

router = APIRouter(tags=["draft"])


@router.get("/draft/{season}", response_model=Draft, responses=NOT_FOUND)
def draft(season: Annotated[int, Path(ge=1947, le=2100, description="Año del draft (2003)")], db: Db):
    """Elecciones del draft por ronda y número: las no numeradas, al final de su ronda; las sin ronda (1949), al final
    del draft. El jugador lleva `player_id` solo si tiene ficha (no la tienen los que no jugaron en la NBA/BAA ni los
    novatos que aún no la tienen) y el equipo, la temporada de su página (`team_season`)."""
    picks = rows(db, """
        SELECT d.round, d.overall_pick, d.team_abbr,
               CASE WHEN nxt.team_abbr IS NOT NULL THEN d.season + 1
                    WHEN cur.team_abbr IS NOT NULL THEN d.season END AS team_season,
               p.player_id, d.player_name, d.college
        FROM fact_draft_pick d
        LEFT JOIN dim_player p USING (player_id)
        LEFT JOIN dim_team_season nxt ON nxt.season = d.season + 1 AND nxt.team_abbr = d.team_abbr
        LEFT JOIN dim_team_season cur ON cur.season = d.season AND cur.team_abbr = d.team_abbr
        WHERE d.season = ?
        ORDER BY d.round NULLS LAST, d.overall_pick NULLS LAST, d.player_name, d.player_id""", [season])
    if not picks:
        raise HTTPException(404, f"No hay draft de {season}")
    years = [r["season"] for r in rows(db, "SELECT DISTINCT season FROM fact_draft_pick ORDER BY season DESC")]
    previous = max((y for y in years if y < season), default=None)
    following = min((y for y in years if y > season), default=None)
    return {"season": season, "previous": previous, "next": following, "years": years, "picks": picks}
