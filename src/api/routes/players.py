from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from src.api.db import one, rows, scalar
from src.api.routes import FROM_TOTALS, NOT_FOUND, PLAYER_SEASONS, Db, PageParams, invalid
from src.api.schemas import Page, PlayerDetail, PlayerSearchItem
from src.common.text import SPECIAL_LETTERS

router = APIRouter(tags=["jugadores"])

PLAYER_ID = Path(pattern=r"^[a-z.'-]{1,12}\d{2}$", description="ID de Basketball-Reference (jamesle01)")
PER_GAME = ["mp", "pts", "trb", "ast", "stl", "blk", "fg", "fga", "fg3", "fg3a", "ft", "fta"]
SHOTS = [("fg", "fga"), ("fg3", "fg3a"), ("ft", "fta")]
TOTALS = ["g", "gs", "mp", "fg", "fga", "fg3", "fg3a", "ft", "fta", "trb", "ast", "stl", "blk", "tov", "pf", "pts"]
# avanzadas que se suman de temporada en temporada, y las que son una tasa sin totales de los que recalcularla
SUMMED = ["ows", "dws", "ws", "vorp"]
WEIGHTED = ["per", "orb_pct", "drb_pct", "trb_pct", "ast_pct", "stl_pct", "blk_pct", "usg_pct", "ws_per_48", "obpm",
            "dbpm", "bpm", "off_rtg", "def_rtg", "on_court_plus_minus_per_100_poss", "net_plus_minus_per_100_poss"]
ADVANCED = [*FROM_TOTALS, *WEIGHTED, *SUMMED]
# Carrera en un tipo de temporada: la suma de la fila total de cada temporada (de un traspasado, la TOT, no sus
# equipos), también la de la temporada en curso tal y como esté. Como en Basketball-Reference, cada dato cuenta solo
# las temporadas en las que se registró: el promedio divide entre los partidos de esas temporadas (Kareem Abdul-Jabbar:
# robos y tapones desde 1974) y lo que sale de los totales (los porcentajes de tiro, eFG%, TS%, 3PAr, FTr y TOV%), de
# las temporadas que tienen todos los que usa. El resto de tasas (`WEIGHTED`): media de sus temporadas ponderada por
# minutos (en las que son por 100 posesiones, una aproximación: fact_player_season no tiene las de cada jugador), menos el
# +/- en pista y el On-Off de playoffs, que pesan por posesiones (`WEIGHTS`). OWS, DWS, WS y VORP: la suma, a una décima
# como cada temporada (suma valores ya redondeados: puede diferir en una o dos décimas de BBRef; `+ 0` convierte en 0.0
# el -0.0 de las décimas que se anulan, como -0.1 - 0.2 + 0.3).
# Solo NBA y BAA: de quien jugó en la ABA (Julius Erving), no es la carrera completa.


def _ratio(num: str, den: str, needs: tuple[str, ...]) -> str:
    """Cociente de sumas en las temporadas que tienen todos los totales de `needs`; null sin denominador."""
    where = " AND ".join(f"s.{c} IS NOT NULL" for c in needs)
    return f"sum({num}) FILTER (WHERE {where}) / nullif(sum({den}) FILTER (WHERE {where}), 0)"


# Peso de cada temporada en la media de una tasa: sus minutos. Las posesiones, donde las hay (el +/- en pista y el On-Off
# de playoffs). El On-Off compara dos muestras y es tan fiable como la menor: pesa n·m / (n + m), con n posesiones con él
# y m sin él. Por minutos, unos playoffs sin apenas descanso valdrían como los demás (Stephen Curry: +11,8 en vez de
# +9,0); sumando las posesiones de todos los años se compararía con él en un equipo y sin él en otro (T.J. Warren, con
# On-Off positivo en sus tres playoffs, saldría en -2,7).
WEIGHTS = {
    "on_court_plus_minus_per_100_poss": "coalesce(s.on_poss, s.mp)",
    "net_plus_minus_per_100_poss": "coalesce(s.on_poss * s.off_poss / nullif(s.on_poss + s.off_poss, 0), s.mp)",
}


def _weighted(stat: str) -> str:
    weight = WEIGHTS.get(stat, "s.mp")
    return _ratio(f"s.{stat} * {weight}", weight, (stat, "mp"))


# `s.`: la columna de cada temporada, no el alias de su suma. Va sobre `s`, filas de `PLAYER_SEASONS`.
CAREER = ", ".join([
    "count(*) AS n_seasons",
    *(f"sum(s.{c}) AS {c}" for c in TOTALS),
    *(f"{_ratio(f's.{c}', 's.g', (c,))} AS {c}_per_g" for c in PER_GAME),
    *(f"{_ratio(f's.{m}', f's.{a}', (m, a))} AS {m}_pct" for m, a in SHOTS),
    *(f"{_ratio(*formula)} AS {c}" for c, formula in FROM_TOTALS.items()),
    *(f"{_weighted(c)} AS {c}" for c in WEIGHTED),
    *(f"round(sum(s.{c}), 1) + 0 AS {c}" for c in SUMMED),
])
# Sin ORDER BY: al ordenar sumas hechas sobre un cruce, DuckDB 2.0.1 falla con algún jugador (Kareem Abdul-Jabbar, Alaa
# Abdelnaby: «Type INT128 with value 227 can't be cast because the value is out of range»). Se ordena en Python.
CAREER_QUERY = f"""SELECT season_type, {CAREER} FROM {PLAYER_SEASONS} s
                   WHERE player_id = ? AND is_season_total GROUP BY season_type"""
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
               {per_game}, fg_pct, fg3_pct, ft_pct, {", ".join(ADVANCED)}
        FROM {PLAYER_SEASONS} WHERE player_id = ?
        ORDER BY season, season_type DESC, stint""", [player_id])
    # la temporada regular y luego los playoffs, como en `seasons`
    career = sorted(rows(db, CAREER_QUERY, [player_id]), key=lambda c: c["season_type"], reverse=True)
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
