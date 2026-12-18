"""Simulador experimental de E3. Regenerar con `python -m src.ml.playoff_sim_v3`."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.special import expit, logit, ndtri

from src.common import paths
from src.ml.game_model import KEYS, SEED
from src.ml.game_model_v5 import INDEX, predict
from src.ml.game_v5_features import ELO_SCALE, GameContext
from src.ml.matchups import COLUMN
from src.ml.matchups_v5 import HistoryV5
from src.ml.playoff_rosters import PlayoffHistory
from src.ml.playoff_series import N_SIMS, forecast, venues
from src.ml.playoff_sim import load_draws, simulate
from src.ml.rotation_impact import ImpactHistory
from src.ml.schemas import IMPACT_PREDICTIONS, IMPACT_VERSION, PLAYOFF_ODDS_V3, SIM_VERSION_V3


def home_court(games, state):
    """Prioridad por pareja en cruces hipotéticos. Balance, cara a cara, SRS y orden estable."""
    teams = state.teams
    regular = games.loc[games.season_type.eq("regular") & (games.game_date < state.date)]
    wins = np.zeros((len(teams), len(teams)))
    index = {name: i for i, name in enumerate(teams)}
    a = regular.home_team_abbr.map(index)
    b = regular.away_team_abbr.map(index)
    np.add.at(wins, (a, b), regular.home_win.to_numpy(float))
    np.add.at(wins, (b, a), 1 - regular.home_win.to_numpy(float))
    total = wins.sum(axis=1)
    pct = total / np.maximum(1, total + wins.sum(axis=0))
    srs = state.base.state[:, COLUMN["srs"]]
    result = np.arange(len(teams))[:, None] < np.arange(len(teams))
    for diff in (srs[:, None] - srs, wins - wins.T, pct[:, None] - pct):
        result = np.where(diff == 0, result, diff > 0)
    return result


def margin_scales(games, probability):
    """Dispersión residual en puntos de los playoffs completos anteriores."""
    rows = games.loc[games.season_complete & games.season_type.eq("playoffs") & games.season.ge(1948)]
    margin = (rows.home_pts - rows.away_pts).to_numpy(float)
    expected = ndtri(probability[games.index.get_indexer(rows.index)])
    result = {}
    for year in rows.season.unique():
        before = rows.season.lt(year).to_numpy()
        if before.any():
            # Mínimos cuadrados para margen = sigma * (probit(p) + ruido N(0,1)).
            z = expected[before]
            beta = (z @ margin[before]) / max(z @ z, 1.e-9)
            result[year] = float(np.std(margin[before] - beta * z))
    return result


@dataclass
class Paths:
    won: np.ndarray
    played: np.ndarray
    comeback: np.ndarray


@dataclass
class SeriesEngine:
    state: object
    count: np.ndarray
    scale: float
    correlation: float = 0.

    def draw(self, home, away, schedule, probabilities, rng, wins=0, losses=0):
        """Actualiza Elo, margen y último resultado dentro de la eliminatoria.

        La pareja se expresa siempre desde el punto de vista del local de J1.
        Al cambiar de rival se vuelve a la fuerza del corte.
        """
        state = self.state
        fit = state.fit
        elo = state.extra[home, 0] - state.extra[away, 0]
        margin = state.base.state[:, COLUMN["po_margin"]]
        base = margin[home] - margin[away]
        a, b = 10 + self.count[home], 10 + self.count[away]
        target = len(schedule) // 2 + 1
        left = np.full(N_SIMS, wins, dtype=np.int8)
        right = np.full(N_SIMS, losses, dtype=np.int8)
        behind_left = left + 2 <= right
        behind_right = right + 2 <= left
        points = change = adjustment = 0.
        shared = rng.standard_normal(N_SIMS) * np.sqrt(self.correlation)
        venue = logit(state.base.home_rate)
        for k, p in enumerate(probabilities[wins + losses:]):
            noise = shared + np.sqrt(1 - self.correlation) * rng.standard_normal(N_SIMS)
            q = expit(logit(p) + adjustment) if k else p
            raw = self.scale * (ndtri(q) + noise)
            won = raw > 0
            active = (left < target) & (right < target)
            left += active & won
            right += active & ~won
            behind_left |= left + 2 <= right
            behind_right |= right + 2 <= left
            if k + wins + losses + 1 == len(schedule):
                break
            # El signo de la localía se invierte cuando el local de J1 viaja.
            advantage = (elo + change) / ELO_SCALE + (venue if schedule[k + wins + losses] else -venue)
            m = np.where(won, 1, -1) * np.maximum(1, np.rint(abs(raw)))
            points += m
            change += 40 * ((abs(m) + 3) ** .8 / np.maximum(
                1., 7.5 + .006 * ELO_SCALE * advantage * np.sign(m))) * (won - expit(advantage))
            new_margin = ((a * margin[home] + points) / (a + k + 1)
                          - (b * margin[away] - points) / (b + k + 1))
            adjustment = fit.slope * (change * fit.weights[INDEX["elo"]]
                                      + (new_margin - base) * fit.weights[INDEX["po_margin"]])
            adjustment -= np.sign(m) * state.rebound
        return Paths(left == target, left + right, np.where(left == target, behind_left, behind_right))


def engine(games, state, scale, correlation=0.):
    completed = games.loc[games.season_type.eq("playoffs") & (games.game_date < state.date)]
    count = sum(completed[f"{side}_team_abbr"].value_counts().reindex(state.teams, fill_value=0).to_numpy()
                for side in ("home", "away"))
    return SeriesEngine(state, count, scale, correlation)


def series_paths(cut, tie, simulator, seed=SEED):
    """J1 o marcador al corte, sin consultar los resultados del resto de la serie."""
    state = cut.current
    a, b = tie.first.home, tie.first.away
    wins, losses = tie.score(state.date)
    schedule = list(venues(state.season, tie.depth, teams=(a, b)))
    schedule[wins + losses] = tie.games[wins + losses].home == a
    prediction = forecast(cut, a, b, tie.depth, wins, losses, next_at_home=schedule[wins + losses])
    return simulator.draw(state.teams.index(a), state.teams.index(b), schedule, prediction.probabilities,
                          np.random.default_rng(seed), wins, losses)


def tournament(cut, draw, games, scale, correlation=0.):
    """Inicio o desde un partido. E3 tiene un cuadro de eliminación directa."""
    priority = home_court(games, cut.current)
    return simulate(cut, draw, priority, engine=engine(games, cut.current, scale, correlation))

def load_candidate(con):
    history = PlayoffHistory.load(con)
    ctx = GameContext.load(con, history.matchups.evaluation.games)
    ref = HistoryV5(history, ctx, predict(ctx.games))
    return ImpactHistory.load(con, ref), load_draws(con), margin_scales(ctx.games, ref.prediction.probability)


def predictions(history):
    games = history.reference.context.games
    frame = games[KEYS].assign(p_home_win=history.probability, model_version=IMPACT_VERSION)
    return IMPACT_PREDICTIONS.validate(frame.loc[frame.season.ge(1997)])


def odds(history, draws, scales):
    frames = []
    seasons = history.reference.context.games.groupby("season")
    for year, draw in draws.items():
        if year < 1997:
            continue
        games = seasons.get_group(year)
        by_day = {}
        for tie in draw:
            for game in tie.games:
                by_day.setdefault(game.day, []).append(game.game_id)
        for day in sorted(by_day):
            table = tournament(history.at(year, day), draw, games, scales[year])
            if day == min(by_day):
                frames.append(table.assign(season=year, mode="start", from_game_id=None))
            for game_id in by_day[day]:
                frames.append(table.assign(season=year, mode="from_game", from_game_id=game_id))
    result = pd.concat(frames, ignore_index=True).assign(scenario_id="base", n_sims=N_SIMS, model_version=SIM_VERSION_V3)
    return PLAYOFF_ODDS_V3.validate(result[list(PLAYOFF_ODDS_V3.columns)])


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        history, draws, scales = load_candidate(con)
    output = paths.DATA_DIR / "ml" / "playoff_sim_v3"
    output.mkdir(parents=True, exist_ok=True)
    predictions(history).to_parquet(output / "predictions.parquet", index=False)
    result = odds(history, draws, scales)
    result.to_parquet(output / "odds.parquet", index=False)
    return result


if __name__ == "__main__":
    print(f"{len(run()):,} filas de probabilidades en data/ml/playoff_sim_v3")
