from __future__ import annotations

import datetime as dt
import re
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query
from pydantic import BeforeValidator

from src.api.db import one, rows, scalar
from src.api.routes import NOT_FOUND, Db, PageParams
from src.api.schemas import GameDays, GameDetail, GameSummary, Page

router = APIRouter(tags=["partidos"])


def iso_date(value: Any) -> Any:
    """Solo AAAA-MM-DD: Pydantic aceptaría también un número como marca de tiempo Unix (`?date=0` → 1970-01-01)."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("La fecha tiene que ir en formato AAAA-MM-DD")
    return value


IsoDate = Annotated[dt.date, BeforeValidator(iso_date)]

GAME_COLUMNS = """g.game_id, g.season, g.season_type, CAST(g.game_date AS DATE) AS game_date,
    g.home_team_abbr, g.home_franchise_id, g.home_pts, g.away_team_abbr, g.away_franchise_id, g.away_pts,
    g.series_id, g.series_game_number, g.game_label"""
BOX = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]


def game_summary(r: dict[str, Any]) -> dict[str, Any]:
    """Fila de fact_game → GameSummary (local y visitante anidados)."""
    out = {k: v for k, v in r.items() if not k.startswith(("home_", "away_"))}
    for side in ("home", "away"):
        out[side] = {"team_abbr": r[f"{side}_team_abbr"], "franchise_id": r[f"{side}_franchise_id"],
                     "pts": r[f"{side}_pts"]}
    return out


@router.get("/games", response_model=Page[GameSummary])
def games_on_date(date: Annotated[IsoDate, Query(description="Día del partido, AAAA-MM-DD (2016-06-19)")],
                  page: PageParams, db: Db):
    """Partidos de un día (temporada regular, play-in y playoffs)."""
    found = rows(db, f"""SELECT {GAME_COLUMNS} FROM fact_game g WHERE CAST(g.game_date AS DATE) = ?
                         ORDER BY g.game_id LIMIT ? OFFSET ?""", [date, page.limit, page.offset])
    total = scalar(db, "SELECT COUNT(*) FROM fact_game WHERE CAST(game_date AS DATE) = ?", [date])
    return {"items": [game_summary(r) for r in found], "total": total}


# antes que /games/{game_id}: si no, esta ruta caería en esa y daría 422 por no ser un ID de 10 cifras
@router.get("/games/adjacent-days", response_model=GameDays)
def adjacent_game_days(date: Annotated[IsoDate, Query(description="Día de referencia, AAAA-MM-DD (2007-11-14)")],
                       db: Db):
    """Días con partidos más cercanos antes y después de una fecha, para navegar de un día de partidos a otro sin
    pasar por los días vacíos (verano, parones). `null` si no hay ninguno."""
    previous, following = db.execute("""
        SELECT (SELECT max(CAST(game_date AS DATE)) FROM fact_game WHERE CAST(game_date AS DATE) < ?),
               (SELECT min(CAST(game_date AS DATE)) FROM fact_game WHERE CAST(game_date AS DATE) > ?)""",
                                     [date, date]).fetchone()
    return {"date": date, "previous": previous, "next": following}


@router.get("/games/{game_id}", response_model=GameDetail, responses=NOT_FOUND)
def game_detail(game_id: Annotated[str, Path(pattern=r"^\d{10}$", description="ID oficial NBA (0041500407)")],
                db: Db):
    """Partido con el box score de los dos equipos y de cada jugador, y las ausencias (desde 1997)."""
    game = one(db, f"SELECT {GAME_COLUMNS}, g.attendance FROM fact_game g WHERE g.game_id = ?", [game_id],
               not_found=f"No existe el partido {game_id}")
    teams = rows(db, f"""SELECT team_abbr, franchise_id, is_home, win, pts, game_minutes, {", ".join(BOX)},
                                filled_from_players
                         FROM fact_team_game WHERE game_id = ? ORDER BY is_home""", [game_id])
    players = rows(db, f"""
        SELECT player_id, nba_person_id, player_name, team_abbr, franchise_id, starter, minutes, pts,
               {", ".join(BOX)}, plus_minus
        FROM fact_player_game WHERE game_id = ?
        ORDER BY is_home, starter DESC NULLS LAST, minutes DESC NULLS LAST, pts DESC NULLS LAST, player_name,
                 nba_person_id""",
                   [game_id])
    absences = rows(db, """
        SELECT a.player_id, a.nba_person_id, a.player_name, a.team_abbr, a.franchise_id, a.status, a.category, a.reason
        FROM fact_player_game_absence a JOIN fact_game g USING (game_id)
        WHERE a.game_id = ?
        ORDER BY a.franchise_id = g.home_franchise_id, a.player_name, a.nba_person_id""", [game_id])
    return {**game_summary(game), "attendance": game["attendance"], "teams": teams, "players": players,
            "absences": absences}
