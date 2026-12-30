"""Franquicias: su historia (temporadas, campeonatos, premios de sus jugadores) y sus líderes de siempre.

Una franquicia es la misma aunque cambie de ciudad o de nombre: los Thunder son también los SuperSonics de Seattle. Se pide
con cualquiera de sus abreviaturas (`OKC` o `SEA`); cada una es de una sola franquicia.
"""
from __future__ import annotations

from typing import Annotated, Any, get_args

import duckdb
from fastapi import APIRouter, Path

from src.api.db import one, rows
from src.api.routes import NOT_FOUND, SEASON_TEAMS, Db, PageParams
from src.api.routes.award_winners import WINNERS
from src.api.routes.career_leaders import STATS, TOP, CareerStat, SeasonType, leaders
from src.api.routes.selections import LINEUPS
from src.api.schemas import AwardKind, CareerLeadersPage, CareerLeadersSummary, Franchise, FranchiseDetail

router = APIRouter(tags=["franquicias"])

TeamAbbr = Annotated[str, Path(pattern=r"^[A-Za-z]{2,4}$",
                               description="Abreviatura BBRef de la franquicia, la actual o cualquiera de las que tuvo")]

# Los totales de cada una. La final de conferencia es la ronda anterior a la final (hasta 1970, casi siempre la de división):
# en todas las temporadas hubo dos series, y las ganaron los dos finalistas. En `names`, un nombre que vuelve tras un hueco (Charlotte, sin
# equipo en 2003 y 2004) o tras otro nombre es un tramo aparte
FRANCHISES = """
    WITH records AS (
        SELECT t.franchise_id, r.season_type, CAST(sum(r.w) AS BIGINT) AS w, CAST(sum(r.l) AS BIGINT) AS l
        FROM dim_team_season t JOIN fact_team_season r USING (season, team_abbr) GROUP BY t.franchise_id, r.season_type
    ), seasons AS (
        SELECT franchise_id, count(*) AS n_seasons, count(*) FILTER (WHERE made_playoffs) AS n_playoffs
        FROM dim_team_season GROUP BY franchise_id
    ), titles AS (
        SELECT winner_franchise_id AS franchise_id,
               coalesce(list(season ORDER BY season) FILTER (WHERE depth_from_finals = 0), []) AS championships,
               coalesce(list(season ORDER BY season) FILTER (WHERE depth_from_finals = 1), []) AS conference_titles
        FROM fact_playoff_series WHERE depth_from_finals <= 1 GROUP BY winner_franchise_id
    ), names AS (
        SELECT franchise_id, list({'team_abbr': team_abbr, 'team_name': team_name, 'first_season': first_season,
                                   'last_season': last_season} ORDER BY first_season) AS names
        FROM (SELECT franchise_id, team_abbr, team_name, min(season) AS first_season, max(season) AS last_season
              FROM (SELECT franchise_id, season, team_abbr, team_name,
                           season - row_number() OVER (PARTITION BY franchise_id, team_abbr, team_name ORDER BY season) AS run
                    FROM dim_team_season)
              GROUP BY franchise_id, team_abbr, team_name, run)
        GROUP BY franchise_id
    )
    SELECT f.franchise_id, f.current_abbr AS team_abbr, f.current_name AS team_name, f.active, f.first_season, f.last_season,
           n.names, s.n_seasons, s.n_playoffs, coalesce(t.championships, []) AS championships,
           coalesce(t.conference_titles, []) AS conference_titles, r.w, r.l, r.w / nullif(r.w + r.l, 0) AS win_pct,
           p.w AS playoff_w, p.l AS playoff_l
    FROM dim_franchise f JOIN seasons s USING (franchise_id) JOIN names n USING (franchise_id)
    LEFT JOIN titles t USING (franchise_id)
    LEFT JOIN records r ON r.franchise_id = f.franchise_id AND r.season_type = 'regular'
    LEFT JOIN records p ON p.franchise_id = f.franchise_id AND p.season_type = 'playoffs'"""

SEASONS = """
    SELECT t.season, t.team_abbr, t.team_name, t.season_complete, t.conference, t.division, t.conference_rank,
           t.division_rank, t.league_rank, r.w, r.l, r.win_pct, p.w AS playoff_w, p.l AS playoff_l, t.played_play_in
    FROM dim_team_season t
    LEFT JOIN fact_team_season r ON r.season = t.season AND r.team_abbr = t.team_abbr AND r.season_type = 'regular'
    LEFT JOIN fact_team_season p ON p.season = t.season AND p.team_abbr = t.team_abbr AND p.season_type = 'playoffs'
    WHERE t.franchise_id = ? ORDER BY t.season DESC"""

# La última serie de cada temporada: hasta dónde llegó
LAST_SERIES = """
    SELECT season, series_id, stage, round_num, round_name, won, series_result,
           CASE WHEN won THEN loser_abbr ELSE winner_abbr END AS opponent_abbr
    FROM (SELECT *, winner_franchise_id = ? AS won FROM fact_playoff_series WHERE ? IN (winner_franchise_id, loser_franchise_id))
    QUALIFY row_number() OVER (PARTITION BY season ORDER BY round_num DESC, start_date DESC, series_id DESC) = 1"""

KINDS = list(get_args(AwardKind))
_LINEUP_KIND = " ".join(f"WHEN '{selection_type}' THEN '{kind}'" for kind, types in LINEUPS.items() for selection_type in types)
# Premios, quintetos y All-Star de los que jugaron con la franquicia esa temporada. Los que se votan por toda la temporada
# regular cuentan para todos los equipos con los que la jugó (`teams`); el MVP de las Finales y el All-Star, solo para el
# equipo con el que estaba entonces. Parámetros: la franquicia y KINDS
AWARDS = f"""
    WITH teams AS ({SEASON_TEAMS}), honours AS (
        SELECT season, award AS kind, NULL::BIGINT AS team_number, player_id, player_name, finals_team AS teams
        FROM ({WINNERS})
        UNION ALL
        SELECT season, CASE selection_type {_LINEUP_KIND} END, team_number, player_id, player_name, NULL FROM fact_all_league
        UNION ALL
        SELECT season, 'all_star', NULL, player_id, player_name, [team_abbr] FROM fact_all_star
    ), with_teams AS (
        SELECT h.season, h.kind, h.team_number, h.player_id, coalesce(p.player_name, h.player_name) AS player_name,
               coalesce(h.teams, t.teams) AS teams
        FROM honours h LEFT JOIN teams t USING (season, player_id) LEFT JOIN dim_player p USING (player_id)
    )
    SELECT * FROM with_teams a
    WHERE EXISTS (SELECT 1 FROM dim_team_season d
                  WHERE d.franchise_id = ? AND d.season = a.season AND list_contains(a.teams, d.team_abbr))
    ORDER BY a.season DESC, list_position(?, a.kind), a.team_number, a.player_name, a.player_id"""


def _franchise(db: duckdb.DuckDBPyConnection, team_abbr: str) -> dict[str, Any]:
    abbr = team_abbr.upper()
    return one(db, f"{FRANCHISES} WHERE f.franchise_id = (SELECT max(franchise_id) FROM dim_team_season WHERE team_abbr = ?)",
               [abbr], not_found=f"No existe la franquicia {abbr}")


@router.get("/franchises", response_model=list[Franchise])
def list_franchises(db: Db):
    """Todas las franquicias de la historia, por nombre: primero las 30 actuales y luego las que desaparecieron (`active`
    falso; todas, entre 1947 y 1955)."""
    return rows(db, f"{FRANCHISES} ORDER BY f.active DESC, f.current_name, f.franchise_id")


@router.get("/franchises/{team_abbr}", response_model=FranchiseDetail, responses=NOT_FOUND)
def franchise(team_abbr: TeamAbbr, db: Db):
    """Una franquicia con cada temporada (balance y hasta dónde llegó en los playoffs) y los
    premios individuales de sus jugadores, de la temporada más reciente a la primera."""
    info = _franchise(db, team_abbr)
    key = info["franchise_id"]
    last_series = {s.pop("season"): s for s in rows(db, LAST_SERIES, [key, key])}
    seasons = [{**s, "last_series": last_series.get(s["season"])} for s in rows(db, SEASONS, [key])]
    return {**info, "seasons": seasons, "awards": rows(db, AWARDS, [key, KINDS])}


@router.get("/franchises/{team_abbr}/leaders/{season_type}", response_model=CareerLeadersSummary, responses=NOT_FOUND)
def franchise_leaders_summary(team_abbr: TeamAbbr, season_type: SeasonType, db: Db):
    """Los cinco primeros de la franquicia en cada estadística, contando solo lo que hicieron con ella: las mismas listas
    que `/career-leaders/{season_type}`."""
    key = _franchise(db, team_abbr)["franchise_id"]
    return {"season_type": season_type, "stats": leaders(db, STATS, season_type, TOP, franchise_id=key)}


@router.get("/franchises/{team_abbr}/leaders/{season_type}/{stat}", response_model=CareerLeadersPage, responses=NOT_FOUND)
def franchise_leaders(team_abbr: TeamAbbr, season_type: SeasonType,
                      stat: Annotated[CareerStat, Path(description="Estadística de la lista cerrada")],
                      page: PageParams, db: Db):
    """Clasificación de la franquicia en una estadística: el total de cada jugador con ella, como en
    `/career-leaders/{season_type}/{stat}`. `n_seasons`, `first_season` y `last_season` son las que jugó con ella; `since`, la
    primera temporada en la que la liga registra la estadística."""
    key = _franchise(db, team_abbr)["franchise_id"]
    return leaders(db, [stat.value], season_type, page.limit, page.offset, key)[0]
