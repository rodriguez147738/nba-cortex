"""Validación histórica del simulador y tablas del notebook de T-12."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.metrics import log_loss

from src.common import paths
from src.ml.game_model import MODELS, SEED, _fit_delta
from src.ml.matchups import Matchups
from src.ml.playoff_sim import _priority, load_draws, series_at, simulate

ROUNDS = {3: "Primera ronda", 2: "Semifinales conf.", 1: "Finales conf.", 0: "Final"}
WEST_GAME = "0041700316"


def series_predictions(matchups, draws):
    rng = np.random.default_rng(SEED)
    rows = []
    eras = matchups.evaluation.games.groupby("season").era.first()
    for year, draw in draws.items():
        for series in draw:
            if year == 1954 and series.depth == 2:
                continue  # Liguilla, no eliminatorias independientes.
            start = series_at(matchups, year, series)
            frozen = series_at(matchups, year, series, freeze_rest=True)
            wins = sum(g.winner == start.home for g in series.games)
            rows.append({
                "season": year, "Época": f"E{eras[year]}", "Ronda": ROUNDS[series.depth],
                "actual": int(wins > len(series.games) / 2),
                "exact": start.closed_form, "mc": start.simulate(rng),
                "frozen": frozen.closed_form, "frozen_mc": frozen.simulate(rng),
            })
    return pd.DataFrame(rows)


def _interval(years, values):
    """IC95 percentil para medias de partidos o series, remuestreando temporadas completas."""
    sums = pd.Series(np.asarray(values)).groupby(np.asarray(years)).agg(["sum", "count"])
    if len(sums) < 2:
        return np.nan, np.nan
    ids = np.random.default_rng(SEED).integers(len(sums), size=(2000, len(sums)))
    means = sums["sum"].to_numpy()[ids].sum(axis=1) / sums["count"].to_numpy()[ids].sum(axis=1)
    return np.quantile(means, [0.025, 0.975])


def _metrics(sample, prediction="mc", analytical="exact"):
    p = sample[prediction]
    error = p - sample.actual
    lower, upper = _interval(sample.season, error ** 2)
    return {
        "Series": len(sample), "Real": sample.actual.mean(), "Montecarlo": p.mean(),
        "Exacta": sample[analytical].mean(), "Sesgo (pp)": 100 * error.mean(),
        "Brier": (error ** 2).mean(), "IC95 inf.": lower, "IC95 sup.": upper,
        "Log-loss": log_loss(sample.actual, p, labels=[0, 1]),
    }


def metrics(series, by=("Época",)):
    rows = []
    for key, sample in series.groupby(list(by), sort=False):
        rows.append(dict(zip(by, key, strict=True)) | _metrics(sample))
    result = pd.DataFrame(rows)
    if "Ronda" in by:
        result["Ronda"] = pd.Categorical(result["Ronda"], categories=list(ROUNDS.values()), ordered=True)
    return result.set_index(list(by)).sort_index().round(5)


def reference(series):
    sample = series.loc[series.season.ge(1997) & ~series.season.isin([2020, 2026])]
    return pd.DataFrame({
        "Descanso de J1 fijo": _metrics(sample, "frozen_mc", "frozen"),
        "Descanso actualizado": _metrics(sample),
    }).T.round(6)


def home_court(evaluation):
    """Sensibilidad de δ de playoffs. Solo recalcula el intercepto del diagnóstico."""
    playoffs = evaluation.scored.query("season_type == 'playoffs'").copy()
    playoffs["short"] = playoffs[MODELS[0]]
    seasons = sorted(evaluation.games.loc[evaluation.games.season_complete, "season"].unique())
    for i, year in enumerate(seasons):
        if year < 1997:
            continue
        training = playoffs.loc[playoffs.season.isin(seasons[max(i - 10, 0):i]) & ~playoffs.neutral]
        delta = _fit_delta(training.base_logit.to_numpy(), training.home_win.to_numpy(dtype=int))
        mask = playoffs.season.eq(year) & ~playoffs.neutral
        playoffs.loc[mask, "short"] = expit(playoffs.loc[mask, "base_logit"] + delta)
    rows = []
    for label, sample in [("2021–2026", playoffs.query("2021 <= season <= 2026")), ("E3", playoffs.query("era == 3"))]:
        baseline = (sample[MODELS[0]] - sample.home_win) ** 2
        for model, years in [(MODELS[0], 20), ("short", 10)]:
            error = sample[model] - sample.home_win
            diff = error ** 2 - baseline
            low, high = _interval(sample.season, diff)
            rows.append({
                "Muestra": label, "Ventana": years, "Partidos": len(sample), "Real": sample.home_win.mean(),
                "Prevista": sample[model].mean(), "Sesgo (pp)": 100 * error.mean(),
                "Brier": (error ** 2).mean(), "Δ Brier": diff.mean(), "IC95 inf.": low, "IC95 sup.": high,
            })
    return pd.DataFrame(rows).set_index(["Muestra", "Ventana"]).round(6)


def west_example(matchups, draws):
    tie = next(s for s in draws[2018] if any(g.game_id == WEST_GAME for g in s.games))
    rows = []
    for mode, game_id in [("start", None), ("from_game", WEST_GAME)]:
        prediction = series_at(matchups, 2018, tie, game_id)
        prob = prediction.simulate(np.random.default_rng(SEED))
        rows.append({
            "Modo": mode, "Corte": str(tie.games[prediction.wins + prediction.losses].day),
            "HOU–GSW": f"{prediction.wins}–{prediction.losses}",
            "GSW gana J6 si se juega": 1 - prediction.probabilities[5],
            "HOU gana serie": prob, "GSW gana serie": 1 - prob,
            "HOU exacta": prediction.closed_form,
        })
    return pd.DataFrame(rows).set_index("Modo").round(5)


def west_bracket(matchups, draws):
    """Los mismos cortes de cuadro completo que se escriben en el Parquet."""
    games = matchups.evaluation.games.query("season == 2018")
    series = draws[2018]
    start = min(s.first.day for s in series)
    sixth = next(g.day for s in series for g in s.games if g.game_id == WEST_GAME)
    frames = []
    for mode, date in [("start", start), ("from_game", sixth)]:
        state = matchups.at(2018, date)
        table = simulate(state, series, _priority(games, state.teams, date))
        teams = table.loc[table.team_abbr.isin(["HOU", "GSW"]), ["team_abbr", "p_finals", "p_champion"]]
        frames.append(teams.assign(mode=mode, fecha=str(date)))
    return pd.concat(frames).set_index(["mode", "fecha", "team_abbr"])


@dataclass
class Report:
    series: pd.DataFrame
    local: pd.DataFrame
    west: pd.DataFrame
    bracket: pd.DataFrame


def report():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        matchups = Matchups.load(con)
        draws = load_draws(con)
    return Report(
        series_predictions(matchups, draws), home_court(matchups.evaluation),
        west_example(matchups, draws), west_bracket(matchups, draws),
    )
