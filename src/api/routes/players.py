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
SHOTS = [("fg", "fga"), ("fg3", "fg3a"), ("ft", "fta")]
TOTALS = ["g", "gs", "mp", "fg", "fga", "fg3", "fg3a", "ft", "fta", "trb", "ast", "stl", "blk", "tov", "pf", "pts"]
# Carrera en un tipo de temporada: la suma de la fila total de cada temporada (de un traspasado, la TOT, no sus
# equipos), también la de la temporada en curso tal y como esté. Como en Basketball-Reference, cada dato cuenta solo
# las temporadas en las que se registró: el promedio divide entre los partidos de esas temporadas (Kareem Abdul-Jabbar:
# robos y tapones desde 1974) y cada porcentaje sale de las temporadas con anotados e intentados. PER y BPM: media de
# sus temporadas ponderada por minutos. WS y VORP: la suma, a una décima como cada temporada (suma valores ya
# redondeados: puede diferir en una o dos décimas de BBRef; `+ 0` convierte en 0.0 el -0.0 de las décimas que se
# anulan, como -0.1 - 0.2 + 0.3). Solo NBA y BAA: de quien jugó en la ABA (Julius Erving), no es la carrera completa.
# Va sobre `fact_player_season s`.
_TS = "pts IS NOT NULL AND fga IS NOT NULL AND fta IS NOT NULL"
CAREER = ", ".join([
    "count(*) AS n_seasons",
    *(f"sum({c}) AS {c}" for c in TOTALS),
    *(f"sum({c}) / nullif(sum(g) FILTER (WHERE {c} IS NOT NULL), 0) AS {c}_per_g" for c in PER_GAME),
    *(f"sum({m}) FILTER (WHERE {a} IS NOT NULL) / nullif(sum({a}) FILTER (WHERE {m} IS NOT NULL), 0) AS {m}_pct"
      for m, a in SHOTS),
    (f"sum(pts) FILTER (WHERE {_TS}) "
     f"/ nullif(2 * (sum(fga) FILTER (WHERE {_TS}) + 0.44 * sum(fta) FILTER (WHERE {_TS})), 0) AS ts_pct"),
    # `s.mp`: los minutos de cada temporada, no el alias `mp` de su suma
    *(f"sum(s.{c} * s.mp) / nullif(sum(s.mp) FILTER (WHERE s.{c} IS NOT NULL AND s.mp IS NOT NULL), 0) AS {c}"
      for c in ("per", "bpm")),
    *(f"round(sum({c}), 1) + 0 AS {c}" for c in ("ws", "vorp")),
])
# letras que strip_accents (NFKD) no descompone: las mismas que el cruce de jugadores (T-05), en minúscula
_FOLD = {letter.lower(): plain.lower() for letter, plain in SPECIAL_LETTERS.items()}
# Anillos: quién estuvo en la plantilla del campeón en los playoffs (en playoffs, un solo equipo por temporada). Porque
# los jugó o, sin jugarlos, porque consta en sus ausencias: los que no jugaron, desde 1997; los inactivos, solo de
# 2007 a 2023 (Kevon Looney, 2017). Antes de 1997 no consta quién estaba sin jugar (Jim Loscutoff, 1960), ni después
# de 2023 quién estaba inactivo (Nikola Topić, 2025). Estar en su plantilla solo en la temporada regular no cuenta:
# no dice si seguía en los playoffs. Una fila por jugador y temporada (UNION quita lo que repiten las dos fuentes).
CHAMPION_ROSTERS = """
    SELECT r.player_id, r.season, r.team_abbr FROM (
        SELECT player_id, season, team_abbr FROM fact_player_season WHERE season_type = 'playoffs'
        UNION
        SELECT a.player_id, g.season, a.team_abbr FROM fact_player_game_absence a JOIN fact_game g USING (game_id)
        WHERE g.season_type = 'playoffs' AND a.player_id IS NOT NULL) r
    JOIN dim_season d USING (season) WHERE r.team_abbr = d.champion_abbr"""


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

# Draft: el oficial de la NBA (dim_player) si dice en qué ronda lo eligieron; si no (Gold guarda -1, 0 o -22 para los
# no drafteados, y la NBA no tiene a algunos que sí lo fueron, como Kenny Higgs en 1978), la elección de BBRef con la
# que llegó a la liga: la última hasta su primera temporada (a Sabonis lo eligieron en 1985 y 1986; una posterior a
# su debut no cuenta). Si no, null. De la NBA, cada campo sin centinela: la ronda vale aunque falte el año.
BBREF_PICK = """
    SELECT d.season, d.round, d.overall_pick FROM fact_draft_pick d JOIN dim_player p USING (player_id)
    WHERE d.player_id = ? AND d.season <= p.from_season
    ORDER BY d.season DESC, d.overall_pick NULLS LAST LIMIT 1"""
MIN_SEARCH_CHARS = 2


def alnum_count(text: str) -> int:
    return sum(c.isalnum() for c in text)


@router.get("/players", response_model=Page[PlayerSearchItem])
def search_players(q: Annotated[str, Query(min_length=2, max_length=60, description="Parte del nombre (lillard)")],
                   page: PageParams, db: Db):
    """Búsqueda por nombre sin distinguir mayúsculas, acentos, apóstrofos ni puntos (`oneal`, `jr smith`, `pleiss`).
    Primero el nombre exacto y luego los más recientes."""
    key = scalar(db, f"SELECT {search_key('?')}", [q])
    # se cuentan en lo escrito y en la clave: «æ.» es una sola letra aunque la clave sea «ae»
    if min(alnum_count(q), alnum_count(key)) < MIN_SEARCH_CHARS:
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
    """Ficha, temporadas (regular y playoffs; de un traspasado, la fila TOT y luego una fila por equipo en el orden
    de Basketball-Reference, `stint`), carrera en cada tipo de temporada, premios y anillos."""
    bio = one(db, f"""
        WITH bbref_pick AS ({BBREF_PICK})
        SELECT p.player_id, p.player_name, p.nba_person_id, p.position, p.height_in, p.weight_lb,
               CAST(p.birth_date AS DATE) AS birth_date, p.country, p.colleges, p.from_season, p.to_season,
               p.hall_of_fame,
               CASE WHEN p.draft_round > 0 THEN (CASE WHEN p.draft_year > 0 THEN p.draft_year END)
                    ELSE b.season END AS draft_year,
               CASE WHEN p.draft_round > 0 THEN p.draft_round ELSE b.round END AS draft_round,
               CASE WHEN p.draft_round > 0 THEN (CASE WHEN p.draft_number > 0 THEN p.draft_number END)
                    ELSE b.overall_pick END AS draft_number
        FROM dim_player p LEFT JOIN bbref_pick b ON TRUE
        WHERE p.player_id = ?""", [player_id, player_id], not_found=f"No existe el jugador {player_id}")
    per_game = ", ".join(f"CASE WHEN g > 0 THEN {c} / g END AS {c}_per_g" for c in PER_GAME)
    # stint: 0 la fila TOT y 1, 2… sus equipos en el orden de BBRef; es único por temporada y tipo
    seasons = rows(db, f"""
        SELECT season, season_type, team_abbr, is_season_total, n_teams, stint, age, pos, {", ".join(TOTALS)},
               {per_game}, fg_pct, fg3_pct, ft_pct, efg_pct, ts_pct, per, ws, bpm, vorp
        FROM fact_player_season WHERE player_id = ?
        ORDER BY season, season_type DESC, stint""", [player_id])
    # la temporada regular y luego los playoffs, como en `seasons`
    career = rows(db, f"""SELECT season_type, {CAREER} FROM fact_player_season s
                          WHERE player_id = ? AND is_season_total GROUP BY season_type
                          ORDER BY season_type DESC""", [player_id])
    awards = rows(db, """SELECT season, award, award_share, first_place_votes, COALESCE(winner, FALSE) AS winner
                         FROM fact_award_vote WHERE player_id = ? ORDER BY season, award""", [player_id])
    all_league = rows(db, """SELECT season, selection_type, team_number FROM fact_all_league WHERE player_id = ?
                             ORDER BY season, selection_type, team_number""", [player_id])
    all_star = [r["season"] for r in rows(
        db, "SELECT DISTINCT season FROM fact_all_star WHERE player_id = ? ORDER BY 1", [player_id])]
    finals_mvp = [r["season"] for r in rows(
        db, "SELECT season FROM fact_finals_mvp WHERE player_id = ? ORDER BY 1", [player_id])]
    championships = rows(db, f"SELECT season, team_abbr FROM ({CHAMPION_ROSTERS}) WHERE player_id = ? ORDER BY season",
                         [player_id])
    return {**bio, "seasons": seasons, "career": career, "awards": awards, "all_league": all_league,
            "all_star_seasons": all_star, "finals_mvp_seasons": finals_mvp, "championships": championships}
