"""Comparación retrospectiva de partidos, eliminatorias y campeones para el notebook de T-11b."""

from dataclasses import dataclass, replace

import duckdb
import numpy as np
import pandas as pd
from scipy.special import logit

from src.common import paths
from src.ml.game_model import MODELS
from src.ml.game_model_v5 import CORRECTED, SRS, V5, V51, _slope, predict
from src.ml.game_v5_features import GameContext
from src.ml.game_v5_sensitivity import sample_lists, sensitivity
from src.ml.matchups_v5 import HistoryV5
from src.ml.playoff_report import _interval
from src.ml.playoff_rosters import PlayoffHistory
from src.ml.playoff_series import lengths
from src.ml.playoff_sim import _priority, load_draws, series_at, simulate


def _without(*features):
    return replace(V51, features=tuple(k for k in V51.features if k not in features))


COMBINATIONS = {
    "Solo SRS": SRS,
    "v5": V5,
    "Ajuste corregido": CORRECTED,
    "v5.1": V51,
    "Sin forma reciente": _without("recent_margin"),
    "Sin Game Score": _without("star_score"),
    "Sin Elo": _without("elo"),
    "Sin series previas": _without("previous_series"),
    "Sin Elo ni series previas": _without("elo", "previous_series"),
}


@dataclass
class Study:
    games: pd.DataFrame
    series: pd.DataFrame
    titles: pd.DataFrame
    sensitivity: pd.DataFrame


def _losses(frame, name, actual, p):
    frame[f"Brier {name}"] = (p - actual) ** 2
    frame[f"Log-loss {name}"] = -np.log(np.clip(np.where(actual, p, 1 - p), 1e-15, 1))


def _playoffs(games, draws, champions, models):
    ties, titles = [], []
    seasons = games.groupby("season")
    for year, draw in draws.items():
        group = seasons.get_group(year)
        day = min(s.first.day for s in draw)
        season = {"season": year, "era": group.era.iloc[0]}
        title = {**season, "Campeón": champions[year]}
        for name, history in models.items():
            cut = history.at(year, day)
            priority = _priority(group, cut.current.teams, day)
            table = simulate(cut, draw, priority)
            won = table.team_abbr.eq(champions[year])
            p = table.p_champion.loc[won].item()
            title[name] = p
            title[f"Brier {name}"] = ((table.p_champion - won) ** 2).sum()
            title[f"Log-loss {name}"] = -np.log(max(p, 1e-15))
        titles.append(title)
        for tie in draw:
            if year == 1954 and tie.depth == 2:
                continue
            outcome = sum(g.winner == tie.first.home for g in tie.games) > len(tie.games) / 2
            row = {**season, "depth": tie.depth, "played": len(tie.games)}
            for name, history in models.items():
                series = series_at(history, year, tie)
                _losses(row, name, outcome, series.closed_form)
                if year >= 1997 and len(series.probabilities) == 7 and name in ("v4", "v5", "v5.1"):
                    row[name] = lengths(series.probabilities, rebound=series.rebound)
            ties.append(row)
    return pd.DataFrame(ties), pd.DataFrame(titles)


def study():
    """Un único corte por jornada, con la misma muestra y semilla para todas las variantes."""
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        history = PlayoffHistory.load(con)
        draws = load_draws(con)
        champions = dict(con.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete").fetchall())
        ctx = GameContext.load(con, history.matchups.evaluation.games)
        cases, lists = sample_lists(con, draws)
    games = ctx.games
    frame = games[["game_id", "season", "season_type", "era", "home_win"]].copy()
    frame["v4"] = games[MODELS[0]]
    _losses(frame, "v4", games.home_win, frame.v4)
    models = {"v4": history}
    for name, variant in COMBINATIONS.items():
        result = predict(games, variant)
        frame[name] = result.probability
        _losses(frame, name, games.home_win, result.probability)
        models[name] = HistoryV5(history, ctx, result)
    scored = frame.loc[games.season_complete & frame.v4.notna()]
    series, titles = _playoffs(games, draws, champions, models)
    selected = {name: models[name] for name in ("v5", "v5.1", "Sin Game Score", "Sin Elo")}
    return Study(scored, series, titles, sensitivity(cases, lists, selected))


def _comparison(sample, name, reference="v4"):
    row = {"N": len(sample)}
    for metric in ("Brier", "Log-loss"):
        loss = sample[f"{metric} {name}"]
        delta = loss - sample[f"{metric} {reference}"]
        low, high = _interval(sample.season, delta)
        row[metric] = loss.mean()
        row[f"Δ {metric}"] = delta.mean()
        row[f"IC95 Δ {metric}"] = f"[{low:+.6f}, {high:+.6f}]" if name != reference else "—"
    return row


def variants(results):
    """Los modelos se reentrenan sin las columnas retiradas, en todas las temporadas."""
    rows = []
    games = results.games
    po = games.season_type.eq("playoffs")
    for name in ("v4", *COMBINATIONS):
        row = {"Modelo": name}
        for label, sample in [("Todos", games), ("Playoffs", games[po]), ("PO E3", games[po & games.era.eq(3)]),
                              ("Series E3", results.series.query("era == 3"))]:
            row[f"Brier {label}"] = sample[f"Brier {name}"].mean()
        for start in (1948, 1984, 1997, 2022):
            titles = results.titles.loc[results.titles.season.ge(start)]
            row[f"LL título ≥{start}"] = titles[f"Log-loss {name}"].mean()
        rows.append(row)
    return pd.DataFrame(rows).set_index("Modelo").round(6)


def duration_table(series):
    """Frecuencias exactas al mejor de siete en E3. χ² es un diagnóstico descriptivo."""
    sample = series.dropna(subset=["v4", "v5", "v5.1"])
    actual = sample.played.value_counts().reindex(range(4, 8), fill_value=0)
    rows = {"Real": actual}
    for model in ("v4", "v5", "v5.1"):
        rows[model] = np.stack(sample[model]).sum(axis=0)
    result = pd.DataFrame(rows, index=actual.index).T
    result["χ²"] = ((result - actual) ** 2 / result).sum(axis=1)
    return result.round(2)


def paired_changes(results):
    """Cambios respecto a la candidata v5.1, en las mismas temporadas."""
    rows = []
    for label, sample in [
        ("Liga E3", results.games.query("era == 3 and season_type == 'regular'")),
        ("Playoffs E3", results.games.query("era == 3 and season_type == 'playoffs'")),
        ("Series E3", results.series.query("era == 3")),
        ("Campeón E3", results.titles.query("era == 3")),
        ("Campeón 1984–26", results.titles.query("season >= 1984")),
    ]:
        for name in ("v5", "Sin Elo", "Sin Game Score", "Sin forma reciente"):
            rows.append({"Muestra": label, "Modelo": name, **_comparison(sample, name, "v5.1")})
    return pd.DataFrame(rows).set_index(["Muestra", "Modelo"]).round(6)


def comparison(results, *, since=1948):
    """Comparación por objetivo, con intervalos pareados por temporada."""
    rows = []
    playoffs = results.games.query("season_type == 'playoffs'")
    for label, frame in [("Partido PO", playoffs), ("Serie", results.series), ("Campeón", results.titles)]:
        sample = frame.loc[frame.season.ge(since)]
        for model in ("v4", "Solo SRS", "v5", "v5.1"):
            rows.append({"Objetivo": label, "Modelo": model, **_comparison(sample, model)})
    return pd.DataFrame(rows).set_index(["Objetivo", "Modelo"]).round(6)


def by_era(results):
    rows = []
    for label, frame in [
        ("Partidos", results.games), ("Playoffs", results.games.query("season_type == 'playoffs'")),
        ("Series", results.series), ("Campeón", results.titles),
    ]:
        for era, sample in frame.groupby("era"):
            rows.append({"Objetivo": label, "Época": f"E{era}", **_comparison(sample, "v5.1")})
    return pd.DataFrame(rows).set_index(["Objetivo", "Época"]).round(6)


def calibration(games):
    """Pendiente descriptiva de los logits finales. No se usa para recalibrar el modelo."""
    rows = []
    for label, sample in [
        ("Todos", games), ("Liga E3", games.query("season_type == 'regular' and era == 3")),
        ("Playoffs", games.query("season_type == 'playoffs'")),
        ("Playoffs E3", games.query("season_type == 'playoffs' and era == 3")),
        ("Playoffs 2021–26", games.query("season_type == 'playoffs' and season >= 2021")),
    ]:
        for name in ("v4", "v5", "v5.1"):
            y, p = sample.home_win.to_numpy(float), sample[name].to_numpy()
            rows.append({"Muestra": label, "Modelo": name, "Pendiente": _slope(logit(p), y),
                         "Sesgo local (pp)": 100 * (p - y).mean(), **_comparison(sample, name)})
    return pd.DataFrame(rows).set_index(["Muestra", "Modelo"]).round(6)


def champions_table(titles):
    return titles.query("season >= 2017").set_index(["season", "Campeón"])[["Solo SRS", "v4", "v5", "v5.1"]]


def playoff_calibration(games):
    """Solo para el notebook. Requiere matplotlib de requirements-dev.txt."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter

    _, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained", sharey=True)
    playoffs = games.loc[games.season_type.eq("playoffs")]
    for ax, start in zip(axes, (1948, 1997), strict=True):
        sample = playoffs.loc[playoffs.season.ge(start)]
        ax.plot([0, 1], [0, 1], linestyle="--", color="#94a3b8", label="Ideal")
        for model, color in (("v4", "#075985"), ("v5.1", "#c2410c")):
            bins = pd.qcut(sample[model], 10, duplicates="drop")
            grouped = sample.groupby(bins, observed=True)[[model, "home_win"]].mean()
            ax.plot(grouped[model], grouped.home_win, "o-", color=color, label=model)
        ax.set_title(f"Playoffs {start}–{sample.season.max()} · {len(sample):,} partidos")
        ax.set_xlabel("Probabilidad prevista de victoria local")
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(alpha=0.15)
    axes[0].set_ylabel("Victorias locales observadas")
    axes[1].legend(frameon=False)
    plt.show()
