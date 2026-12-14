from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from src.api.db import one, rows, scalar
from src.api.routes import NOT_FOUND, Db, PageParams, invalid
from src.api.schemas import Page, PlayerDetail, PlayerSearchItem
from src.common.text import SPECIAL_LETTERS

router = APIRouter(tags=["jugadores"])

PLAYER_ID = Path(pattern=r"^[a-z.'-]{1,12}\d{2}$", description="ID de Basketball-Reference (jamesle01)")
PER_GAME = ["mp", "pts", "trb", "ast", "stl", "blk"]
# letras que strip_accents (NFKD) no descompone: las mismas que el cruce de jugadores (T-05), en minúscula
_FOLD = {letter.lower(): plain.lower() for letter, plain in SPECIAL_LETTERS.items()}


def search_key(expr: str) -> str:
    """SQL que normaliza un nombre para buscarlo: sin mayúsculas ni acentos, ß → ss, ð → d, ı → i…, sin apóstrofos
    ni puntos ("O'Neal" → "oneal", "J.R. Smith" → "jr smith") y con los guiones como espacios. Solo entran
    constantes de este módulo en el SQL: `expr` es una columna o un `?`."""
    sql = f"lower({expr})"
    for letter, plain in _FOLD.items():
        sql = f"replace({sql}, '{letter}', '{plain}')"
    sql = f"regexp_replace(strip_accents({sql}), '[''’.]', '', 'g')"
    return f"trim(regexp_replace({sql}, '[\\s-]+', ' ', 'g'))"


NORMALIZED_NAME = search_key("player_name")


@router.get("/players", response_model=Page[PlayerSearchItem])
def search_players(q: Annotated[str, Query(min_length=2, max_length=60, description="Parte del nombre (lillard)")],
                   page: PageParams, db: Db):
    """Búsqueda por nombre sin distinguir mayúsculas, acentos, apóstrofos ni puntos (`oneal`, `jr smith`, `pleiss`).
    Primero el nombre exacto y luego los más recientes."""
    key = scalar(db, f"SELECT {search_key('?')}", [q])
    if len(key.replace(" ", "")) < 2:
        raise invalid("q", "La búsqueda necesita al menos 2 letras o números", q)
    literal = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    where = f"{NORMALIZED_NAME} LIKE ? ESCAPE '\\'"
    pattern = f"%{literal}%"
    items = rows(db, f"""
        SELECT player_id, player_name, position, from_season, to_season, hall_of_fame FROM dim_player
        WHERE {where}
        ORDER BY {NORMALIZED_NAME} = ? DESC, to_season DESC NULLS LAST, player_name, player_id
        LIMIT ? OFFSET ?""", [pattern, key, page.limit, page.offset])
    return {"items": items, "total": scalar(db, f"SELECT COUNT(*) FROM dim_player WHERE {where}", [pattern])}


@router.get("/players/{player_id}", response_model=PlayerDetail, responses=NOT_FOUND)
def player_detail(player_id: Annotated[str, PLAYER_ID], db: Db):
    """Ficha, temporadas (regular y playoffs; de un traspasado, la fila TOT y luego sus equipos en el orden en que
    jugó con ellos) y premios."""
    bio = one(db, """
        SELECT player_id, player_name, nba_person_id, position, height_in, weight_lb,
               CAST(birth_date AS DATE) AS birth_date, country, colleges, from_season, to_season, hall_of_fame,
               CASE WHEN draft_year > 0 THEN draft_year END AS draft_year,
               CASE WHEN draft_round > 0 THEN draft_round END AS draft_round,
               CASE WHEN draft_number > 0 THEN draft_number END AS draft_number
        FROM dim_player WHERE player_id = ?""", [player_id], not_found=f"No existe el jugador {player_id}")
    per_game = ", ".join(f"CASE WHEN g > 0 THEN {c} / g END AS {c}_per_g" for c in PER_GAME)
    # stint: 0 la fila TOT y 1, 2… sus equipos en el orden de BBRef; es único por temporada y tipo
    seasons = rows(db, f"""
        SELECT season, season_type, team_abbr, is_season_total, n_teams, stint, age, pos, g, gs, mp,
               pts, trb, ast, stl, blk, tov, {per_game}, fg_pct, fg3_pct, ft_pct, efg_pct, ts_pct, per, ws, bpm, vorp
        FROM fact_player_season WHERE player_id = ?
        ORDER BY season, season_type DESC, stint""", [player_id])
    awards = rows(db, """SELECT season, award, award_share, first_place_votes, COALESCE(winner, FALSE) AS winner
                         FROM fact_award_vote WHERE player_id = ? ORDER BY season, award""", [player_id])
    all_league = rows(db, """SELECT season, selection_type, team_number FROM fact_all_league WHERE player_id = ?
                             ORDER BY season, selection_type, team_number""", [player_id])
    all_star = [r["season"] for r in rows(
        db, "SELECT DISTINCT season FROM fact_all_star WHERE player_id = ? ORDER BY 1", [player_id])]
    return {**bio, "seasons": seasons, "awards": awards, "all_league": all_league, "all_star_seasons": all_star}
