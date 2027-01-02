"""Entradas de T-22. Gold en lectura y RAPM retrospectivo de T-58."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.ml import rapm_defense
from src.ml.schemas import DEFENSE

YEARS = (1997, 2026)
STATS = ["pts", "fga", "fta", "fg3", "orb", "drb", "ast", "stl", "blk", "tov", "pf"]
TEAM = ["series_id", "team_abbr"]
PLAYER = [*TEAM, "player_id"]
COUNTS = ["points", "opponent_points", "own_poss", "opponent_poss"]


@dataclass
class Inputs:
    regular: pd.DataFrame
    teams: pd.DataFrame
    series: pd.DataFrame
    games: pd.DataFrame
    box: pd.DataFrame
    stints: pd.DataFrame
    prior: pd.DataFrame


def load(con):
    regular = con.execute(
        """SELECT o.season, o.player_id, o.pos, o.experience, o.mp, o.obpm, o.dbpm, t.net,
                  pts_per100 pts, fga_per100 fga, fta_per100 fta, fg3_per100 fg3,
                  orb_per100 orb, drb_per100 drb, ast_per100 ast, stl_per100 stl,
                  blk_per100 blk, tov_per100 tov, pf_per100 pf
           FROM obt_player_season o JOIN (
             SELECT season, team_abbr, avg(pts-opp_pts) net FROM fact_team_game
             WHERE season_type='regular' GROUP BY ALL
           ) t ON o.season=t.season AND o.main_team_abbr=t.team_abbr
           WHERE o.season BETWEEN ? AND ? AND o.season_complete ORDER BY o.season,o.player_id""",
        YEARS,
    ).df()
    teams = con.execute(
        """SELECT o.season,o.team_abbr,o.srs,o.win_pct,o.pace,avg(t.pts-t.opp_pts) net
           FROM obt_team_season o JOIN fact_team_game t USING(season,team_abbr)
           WHERE o.season BETWEEN ? AND ? AND o.season_complete AND t.season_type='regular'
           GROUP BY ALL""",
        [1963, YEARS[1]],
    ).df()
    series = con.execute(
        """WITH boxes AS (SELECT DISTINCT game_id FROM fact_player_game WHERE season_type='playoffs')
           SELECT s.series_id,s.season,s.round_num,s.winner_abbr,s.loser_abbr,s.games,
                  s.winner_wins,s.loser_wins,count(*) FILTER (WHERE abs(g.home_pts-g.away_pts)<=5) close_games,
                  count(b.game_id) games_with_box, arg_min(g.home_team_abbr,(g.game_date,g.game_id)) first_home
           FROM fact_playoff_series s JOIN dim_season d USING(season)
           JOIN fact_game g USING(series_id) LEFT JOIN boxes b USING(game_id)
           WHERE d.season_complete AND s.season<=? GROUP BY ALL ORDER BY s.series_id""",
        [YEARS[1]],
    ).df()
    games = con.execute(
        """SELECT g.season,g.series_id,g.game_id,
                  row_number() OVER (PARTITION BY series_id ORDER BY game_date,game_id) game_number
           FROM fact_game g JOIN dim_season USING(season)
           WHERE g.season_type='playoffs' AND season_complete AND g.season BETWEEN ? AND ?
           ORDER BY series_id,game_number""",
        YEARS,
    ).df()
    box = con.execute(
        """SELECT p.game_id,p.team_abbr,p.player_id,p.nba_person_id,p.minutes,p.pts,p.fga,p.fta,p.fg3,
                  p.orb,p.drb,p.ast,p.stl,p.blk,p.tov,p.pf,po.pos playoff_pos,
                  (SELECT count(*) FROM obt_player_season o
                   WHERE o.player_id=p.player_id AND o.season<p.season) previous_seasons
           FROM fact_player_game p LEFT JOIN fact_player_season po
           USING(season,season_type,team_abbr,player_id)
           WHERE p.season_type='playoffs' AND p.season BETWEEN ? AND ? AND p.minutes>0
           ORDER BY p.game_id,p.nba_person_id""",
        YEARS,
    ).df()
    stints = con.execute(
        """SELECT * FROM fact_lineup_stint WHERE season_type='playoffs'
           AND season BETWEEN ? AND ? ORDER BY game_id,stint_number""",
        YEARS,
    ).df()
    prior = DEFENSE.validate(pd.read_parquet(rapm_defense.OUTPUT))
    return Inputs(regular, teams, series, games, box, stints, prior)


def on_court(stints):
    """Conserva ambos lados de todos los tramos, incluso con cero posesiones."""
    sides, players = [], []
    for own, opp in (("home", "away"), ("away", "home")):
        counts = pd.DataFrame(
            {
                "game_id": stints.game_id,
                "team_abbr": stints[f"{own}_team_abbr"],
                "opponent": stints[f"{opp}_team_abbr"],
                "points": stints[f"{own}_pts"],
                "opponent_points": stints[f"{opp}_pts"],
                "own_poss": stints[f"{own}_poss"],
                "opponent_poss": stints[f"{opp}_poss"],
            }
        )
        sides.append(counts.groupby(["game_id", "team_abbr", "opponent"], as_index=False)[COUNTS].sum())
        five = stints[[f"{own}_player_{i}" for i in range(1, 6)]].to_numpy()
        long = counts.iloc[np.repeat(np.arange(len(counts)), 5)].assign(player_id=five.ravel())
        players.append(long.groupby(["game_id", "team_abbr", "player_id"], as_index=False)[COUNTS].sum())
    return pd.concat(sides, ignore_index=True), pd.concat(players, ignore_index=True)


def game_inputs(data):
    teams, players = on_court(data.stints)
    if set(teams.game_id) != set(data.games.game_id) or set(data.box.game_id) != set(data.games.game_id):
        raise ValueError("Hay partidos sin tramos o sin box score")
    keys = ["game_id", "team_abbr", "player_id"]
    box = data.box.merge(players[keys + ["own_poss", "opponent_poss"]], on=keys, how="left", validate="1:1")
    box["possessions"] = ((box.own_poss + box.opponent_poss) / 2).fillna(2 * box.minutes)
    return tuple(frame.merge(data.games, on="game_id", validate="m:1") for frame in (teams, players, box))


def team_context(teams, regular_teams):
    t = teams.groupby(["season", *TEAM, "opponent"], as_index=False).agg(
        **{c: (c, "sum") for c in COUNTS}, team_games=("game_id", "size")
    )
    t["rating"] = 100 * t.points / t.own_poss
    t["margin"] = t.points - t.opponent_points
    phase = t.groupby("season")
    t["base"] = 100 * phase.points.transform("sum") / phase.own_poss.transform("sum")
    net = regular_teams.set_index(["season", "team_abbr"]).net
    own = net.reindex(pd.MultiIndex.from_frame(t[["season", "team_abbr"]])).to_numpy()
    t["regular_net"] = own
    t["team_possessions"] = (t.own_poss + t.opponent_poss) / 2
    opp = net.reindex(pd.MultiIndex.from_frame(t[["season", "opponent"]])).to_numpy()
    t["series_net"] = (t.margin + t.team_games * opp + 5 * own) / (t.team_games + 5)
    return t


def aggregate(games, regular_teams, parity=None):
    """El tiempo fuera de pista incluye también los partidos que el jugador no disputó."""
    teams, players, box = games
    if parity is not None:
        teams, players, box = (f[f.game_number % 2 == parity] for f in games)
    t = team_context(teams, regular_teams)
    totals = box.groupby(["season", *PLAYER, "nba_person_id"], as_index=False).agg(
        **{c: (c, "sum") for c in [*STATS, "possessions", "minutes"]},
        games=("game_id", "size"),
        playoff_pos=("playoff_pos", "first"),
        previous_seasons=("previous_seasons", "first"),
    )
    court = players.groupby(PLAYER)[COUNTS].sum()
    total = t.set_index(TEAM)[COUNTS].reindex(court.index.droplevel("player_id"))
    total.index = court.index

    def net_rating(x):
        return 100 * (x.points / x.own_poss.replace(0, np.nan) - x.opponent_points / x.opponent_poss.replace(0, np.nan))

    info = pd.DataFrame(
        {"plus_minus": court.points - court.opponent_points, "on_off": net_rating(court) - net_rating(total - court)}
    )
    return totals.join(info, on=PLAYER, validate="1:1").merge(t, on=["season", *TEAM], validate="m:1")
