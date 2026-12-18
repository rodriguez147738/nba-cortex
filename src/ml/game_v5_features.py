"""Señales adicionales de v5. Los estados de una jornada se usan desde el día siguiente."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.special import expit, logit

from src.ml.game_context import ABSENCES, PLAYER_VALUES
from src.ml.playoff_rosters import RECENT_LISTS

PLAYER = ("on_off", "star_score", "star_bpm", "inactive")
EXTRA = ("elo", "previous_series", *PLAYER)
ELO_SCALE = 400 / np.log(10)

# El Game Score acumula solo la regular. La fila total evita contar dos veces a
# los traspasados. En las tasas de la campaña anterior reducimos las muestras
# pequeñas hacia cero con 500 minutos de referencia.
PLAYER_LISTS = PLAYER_VALUES + RECENT_LISTS + """,
prior AS (
    SELECT s.season + 1 AS season, d.nba_person_id,
           s.bpm * s.mp / (s.mp + 500) AS bpm,
           p.net_plus_minus_per_100_poss * s.mp / (s.mp + 500) AS net
    FROM fact_player_season s JOIN dim_season USING (season)
    JOIN dim_player d USING (player_id)
    LEFT JOIN fact_player_season_pbp p USING (season, player_id, team_abbr)
    WHERE season_complete AND s.season_type = 'regular' AND s.is_season_total
      AND d.nba_person_id IS NOT NULL
), scores AS (
    SELECT game_id, season, nba_person_id,
           pts + .4*fg - .7*fga - .4*(fta-ft) + .7*orb + .3*drb
           + stl + .7*ast + .7*blk - .4*pf - tov AS score
    FROM fact_player_game WHERE season_type = 'regular' AND season >= 1996
), prior_score AS (
    SELECT season + 1 AS season, nba_person_id, avg(score) AS baseline
    FROM scores JOIN dim_season USING (season) WHERE season_complete GROUP BY ALL
), metrics AS (
    SELECT c.game_id, c.nba_person_id, c.franchise_id, coalesce(bpm, 0) AS bpm,
           coalesce(net, 0) AS net,
           (coalesce(sum(score) OVER w, 0) + 10 * coalesce(baseline, 0))
             / (count(score) OVER w + 10) AS game_score,
           IF(a.status = 'inactive' AND a.category = 'unknown', greatest(c.value, 0), 0) AS inactive
    FROM contributions c JOIN fact_game g USING (season, game_id)
    LEFT JOIN prior USING (season, nba_person_id)
    LEFT JOIN prior_score USING (season, nba_person_id)
    LEFT JOIN scores USING (season, game_id, nba_person_id)
    LEFT JOIN fact_player_game_absence a USING (season, game_id, nba_person_id, franchise_id)
    WINDOW w AS (PARTITION BY c.season, c.nba_person_id ORDER BY g.game_date::DATE
                 RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
), lists AS (
    SELECT season, NULL::DATE AS cutoff, game_id AS list_id, franchise_id, game_id, nba_person_id, value
    FROM contributions WHERE NOT missing
    UNION ALL
    SELECT season, cutoff, team_abbr, franchise_id, game_id, nba_person_id, value
    FROM latest WHERE NOT missing
)
"""

_PLAYERS = PLAYER_LISTS + """, rotation AS (
    SELECT * FROM lists
    QUALIFY row_number() OVER (
        PARTITION BY season, cutoff, list_id, franchise_id ORDER BY value DESC, nba_person_id
    ) <= 8
)
SELECT season, cutoff, list_id, franchise_id,
       coalesce(sum(net * greatest(value, 0)) / nullif(sum(greatest(value, 0)), 0), 0) AS on_off,
       list_sum(max(game_score, 2)) AS star_score, max(bpm) AS star_bpm, sum(inactive) AS inactive
FROM rotation JOIN metrics USING (game_id, franchise_id, nba_person_id)
GROUP BY ALL
"""


def player_signals(con):
    rows = con.execute(_PLAYERS, [ABSENCES]).df()
    observed = rows.loc[rows.cutoff.isna()].set_index(["list_id", "franchise_id"])[list(PLAYER)]
    expected = {}
    for year, day, team, _, *values in rows.loc[rows.cutoff.notna()].itertuples(index=False, name=None):
        expected.setdefault((year, np.datetime64(day.date())), {})[team] = values
    return observed, expected


def _elo_change(home, away, margin, rate):
    """Elo en puntos, con margen atenuado cuando el ganador era favorito."""
    advantage = (home - away) / ELO_SCALE + logit(rate)
    multiplier = (abs(margin) + 3) ** 0.8 / max(1.0, 7.5 + 0.006 * ELO_SCALE * advantage * np.sign(margin))
    return 20 * multiplier * ((margin > 0) - expit(advantage))


@dataclass
class ExtraSeason:
    dates: np.ndarray
    values: np.ndarray
    last_opponent: np.ndarray
    last_result: np.ndarray

    def before(self, day):
        i = self.dates.searchsorted(day)
        previous = self.last_opponent[i]
        index = np.arange(len(previous))
        same_pair = (previous[:, None] == index) & (previous[None, :] == index[:, None])
        return self.values[i], np.where(same_pair, -self.last_result[i, :, None], 0)


def build_season(games, teams, initial, previous, players):
    """Misma matriz para los cruces hipotéticos y para las filas de entrenamiento."""
    dates, day = np.unique(games.game_date.to_numpy("datetime64[D]"), return_inverse=True)
    index = {name: i for i, name in enumerate(teams)}
    home = games.home_team_abbr.map(index).to_numpy()
    away = games.away_team_abbr.map(index).to_numpy()
    ids = np.empty(len(teams), dtype=np.int64)
    ids[home] = games.home_franchise_id
    ids[away] = games.away_franchise_id
    shape = (len(dates) + 1, len(ids))
    values = np.zeros((*shape, len(EXTRA)))
    values[0, :, 2:] = np.nan
    values[0, :, 0] = [initial.get(t, 0) * 0.75 for t in ids]
    values[0, :, 1] = [previous.get(t, 0) for t in ids]
    opponent = np.full(shape, -1, dtype=int)
    result = np.zeros(shape)
    po = games.season_type.eq("playoffs").to_numpy()
    margins = (games.home_pts - games.away_pts).to_numpy(float)
    rates = games.home_rate.to_numpy()
    zigzag = np.zeros(len(day))
    updates = [
        players.reindex(pd.MultiIndex.from_arrays([games.game_id, ids[side]])).to_numpy()
        for side in (home, away)
    ]
    # La ordenación por fecha e ID procede de game_features. Dos partidos en
    # la misma fecha comparten el mismo estado previo, incluso para Elo.
    for j, (d, a, b) in enumerate(zip(day, home, away, strict=True)):
        if not j or d != day[j - 1]:
            values[d + 1] = values[d]
            opponent[d + 1] = opponent[d]
            result[d + 1] = result[d]
        change = _elo_change(values[d, a, 0], values[d, b, 0], margins[j], rates[j])
        values[d + 1, a, 0] += change
        values[d + 1, b, 0] -= change
        values[d + 1, a, 2:] = updates[0][j]
        values[d + 1, b, 2:] = updates[1][j]
        if po[j]:
            if opponent[d, a] == b and opponent[d, b] == a:
                zigzag[j] = -result[d, a]
            opponent[d + 1, [a, b]] = b, a
            result[d + 1, [a, b]] = np.sign(margins[j]) * np.array([1, -1])
    delta = values[day, home] - values[day, away]
    extra = pd.DataFrame(delta, index=games.index, columns=EXTRA).fillna(0)
    extra["zigzag"] = zigzag
    ending = dict(zip(ids, values[-1, :, 0], strict=True))
    return ExtraSeason(dates, values, opponent, result), extra, ending


@dataclass
class GameContext:
    games: pd.DataFrame
    seasons: dict[int, ExtraSeason]
    expected: dict

    @classmethod
    def load(cls, con, games):
        players, expected = player_signals(con)
        previous = con.execute("""
            SELECT season + 1 AS year, franchise_id, coalesce(playoff_series_won, 0) AS wins
            FROM obt_team_season WHERE season_complete
        """).df()
        prior = {y: dict(zip(g.franchise_id, g.wins, strict=True)) for y, g in previous.groupby("year")}
        initial, seasons, extra = {}, {}, []
        for year, group in games.groupby("season"):
            teams = sorted(set(group.home_team_abbr) | set(group.away_team_abbr))
            season, rows, end = build_season(group, teams, initial, prior.get(year, {}), players)
            seasons[year] = season
            extra.append(rows)
            if group.season_complete.all():
                initial = end
        return cls(games.join(pd.concat(extra)), seasons, expected)
