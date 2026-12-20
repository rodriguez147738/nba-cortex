from __future__ import annotations

from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Path

from src.api.db import one, rows
from src.api.routes import NOT_FOUND, Db
from src.api.routes.games import game_summary
from src.api.schemas import PlayoffBracket, SeriesPlayers

router = APIRouter(tags=["playoffs"])

SERIES_ID = Path(pattern=r"^\d{4}-(R\d|RR)-[A-Z0-9]{2,4}-[A-Z0-9]{2,4}$",
                 description="ID de la serie: temporada, ronda (RR, la liguilla de 1954) y los dos equipos "
                             "(2016-R4-CLE-GSW)")
# Desde 1997 un 0 en minutos es un dato (unos segundos en pista; «Participación» en docs/arquitectura_datos.md).
# Antes, es que no constan: Jerry West, 49 puntos «en 0 minutos» en los playoffs de 1965
MINUTES_ZERO_IS_DATA_SINCE = 1997
# Hasta 1982 la fuente pone 0 a un equipo entero en un partido en lo que no registró (George Mikan, 0 rebotes en tres
# partidos de la serie de 1951 contra Rochester). Desde 1983 un 0 de equipo es un dato: Indiana, 0 robos en el sexto
# partido de la final del Este de 1995 (sus robos de esos playoffs cuadran con Basketball-Reference)
TEAM_ZERO_IS_DATA_SINCE = 1983
# Hasta entonces, columna → totales del equipo en el partido que, si son todos 0, dicen que no se registró: 0 tiros
# intentados, rebotes, asistencias, robos, pérdidas o faltas de todo un equipo no se da (0 robos, en 5 partidos de
# playoffs desde 1983); 0 tapones sí, pero no con 0 robos. Los anotados no se tocan: sin los intentos, la fuente deja
# 0 intentos a quien no anotó, pero las canastas constan (Joe Fulks, 1947). Los rebotes de ataque y de defensa siguen
# al total: Silver ya anula los que no lo suman, y el resto son datos (Tom McMillen, 1976: 1 de ataque, 0 de defensa,
# en un partido en el que su equipo suma 0 de defensa). Un 0 en triples intentados también es real (en los 80 había
# equipos que no tiraban ninguno)
NOT_RECORDED_IF_TEAM_ZERO = {
    "fga": ["fga"], "fta": ["fta"], "orb": ["trb"], "drb": ["trb"], "trb": ["trb"], "ast": ["ast"], "stl": ["stl"],
    "blk": ["stl", "blk"], "tov": ["tov"], "pf": ["pf"],
}
PER_GAME = ["pts", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "fg", "fga", "fg3", "fg3a", "ft", "fta",
            "plus_minus"]
SHOOTING = [("fg", "fga"), ("fg3", "fg3a"), ("ft", "fta")]


def complete_avg(col: str) -> str:
    """Media por partido solo si el dato consta en todos los partidos del jugador: con huecos sería engañosa."""
    return f"CASE WHEN count({col}) = count(*) THEN avg({col}) END"


def series_pct(made: str, att: str) -> str:
    """Acierto sobre el total de la serie, con los mismos huecos que los promedios; null sin intentos."""
    return (f"CASE WHEN count({made}) = count(*) AND count({att}) = count(*) AND sum({att}) > 0 "
            f"THEN sum({made}) / sum({att}) END")


def recorded(col: str, totals: list[str]) -> str:
    zero = " AND ".join(f"sum(p.{t}) OVER team = 0" for t in totals)
    return f"CASE WHEN p.season < {TEAM_ZERO_IS_DATA_SINCE} AND {zero} THEN NULL ELSE p.{col} END AS {col}"


# Box score de los jugadores de los dos equipos en la serie, con null en lo que la fuente no registró
SERIES_BOX = f"""
    SELECT p.game_id, p.game_date, p.franchise_id, p.nba_person_id, p.player_id, p.player_name, p.pts, p.plus_minus,
           p.fg, p.ft,
           CASE WHEN p.minutes > 0 OR (p.minutes = 0 AND p.season >= {MINUTES_ZERO_IS_DATA_SINCE}) THEN p.minutes END
               AS minutes,
           {", ".join(recorded(c, t) for c, t in NOT_RECORDED_IF_TEAM_ZERO.items())},
           -- sin línea de tres (antes de 1980) el 0 de la fuente no es un dato: no había triples
           CASE WHEN d.has_three_point_line THEN p.fg3 END AS fg3,
           CASE WHEN d.has_three_point_line THEN p.fg3a END AS fg3a
    FROM fact_player_game p JOIN fact_game g USING (game_id) JOIN dim_season d ON d.season = p.season
    WHERE g.series_id = ? AND p.franchise_id IN (?, ?)
    WINDOW team AS (PARTITION BY p.game_id, p.franchise_id)"""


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


@router.get("/playoffs/series/{series_id}/players", response_model=SeriesPlayers, responses=NOT_FOUND)
def series_players(series_id: Annotated[str, SERIES_ID], db: Db):
    """Promedios por partido de cada jugador de los dos equipos en una serie (el ganador primero). Un promedio es
    null si el dato falta en alguno de los partidos del jugador; sin box score de la serie, sin jugadores. Por minutos
    si constan los de todo el equipo; si no, por puntos (un suplente con sus minutos no pasa por delante de la
    estrella a la que le falta uno)."""
    s = one(db, """SELECT series_id, season, games, winner_abbr, winner_franchise_id, loser_abbr, loser_franchise_id
                   FROM fact_playoff_series WHERE series_id = ?""", [series_id],
            not_found=f"No existe la serie {series_id}")
    averages = ", ".join([f"{complete_avg('minutes')} AS mp_per_g",
                          *(f"{complete_avg(c)} AS {c}_per_g" for c in PER_GAME),
                          *(f"{series_pct(m, a)} AS {m}_pct" for m, a in SHOOTING)])
    by_team, box_games = defaultdict(list), defaultdict(set)
    for p in rows(db, f"""
            WITH box AS ({SERIES_BOX}),
            by_player AS (
                SELECT franchise_id, nba_person_id, max(player_id) AS player_id,
                       arg_max(player_name, game_date) AS player_name, count(*) AS g, list(game_id) AS game_ids,
                       {averages}
                FROM box GROUP BY franchise_id, nba_person_id)
            SELECT *, bool_and(mp_per_g IS NOT NULL) OVER (PARTITION BY franchise_id) AS all_minutes FROM by_player
            ORDER BY CASE WHEN all_minutes THEN mp_per_g END DESC NULLS LAST, pts_per_g DESC NULLS LAST, player_name,
                     nba_person_id""", [series_id, s["winner_franchise_id"], s["loser_franchise_id"]]):
        team = p.pop("franchise_id")
        box_games[team].update(p.pop("game_ids"))
        del p["all_minutes"]
        by_team[team].append(p)
    teams = [(s["winner_abbr"], s["winner_franchise_id"], True), (s["loser_abbr"], s["loser_franchise_id"], False)]
    return {"series_id": s["series_id"], "season": s["season"], "games": s["games"],
            "teams": [{"team_abbr": abbr, "franchise_id": fid, "won": won, "games_with_box": len(box_games[fid]),
                       "players": by_team[fid]} for abbr, fid, won in teams]}
