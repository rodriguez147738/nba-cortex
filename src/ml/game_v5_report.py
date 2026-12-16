"""Comparación retrospectiva de partidos, eliminatorias y campeones para el notebook de T-11b."""

from dataclasses import dataclass, replace

import duckdb
import numpy as np
import pandas as pd
from scipy.special import logit

from src.common import paths
from src.ml.game_model import FEATURES, MODELS
from src.ml.game_model_v5 import ALL_SIGNALS, CORE, SRS, V5, Variant, _slope, predict
from src.ml.game_v5_features import EXTRA, GameContext
from src.ml.matchups_v5 import HistoryV5
from src.ml.playoff_report import _interval
from src.ml.playoff_rosters import PlayoffHistory
from src.ml.playoff_sim import _priority, load_draws, series_at, simulate

COMBINATIONS = {
    "Solo SRS": SRS,
    "Equipo": CORE,
    "Todas": ALL_SIGNALS,
    "Inactivos solo liga": replace(ALL_SIGNALS, regular_only=("inactive",)),
    "v5": V5,
}
GAME_TRIALS = {
    "Peso temporal": Variant(decay=True),
    "Localía fija al ajustar": Variant(offset=True),
    "Pendiente": Variant(platt=True),
    "Sin descanso en PO": Variant(no_playoff_rest=True),
    **{key: Variant((*FEATURES, key)) for key in (*EXTRA, "zigzag")},
    "Elo e inactivos solo liga": replace(ALL_SIGNALS, regular_only=("elo", "inactive")),
}


@dataclass
class Study:
    games: pd.DataFrame
    series: pd.DataFrame
    titles: pd.DataFrame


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
            row = {**season, "depth": tie.depth}
            for name, history in models.items():
                p = series_at(history, year, tie).closed_form
                _losses(row, name, outcome, p)
            ties.append(row)
    return pd.DataFrame(ties), pd.DataFrame(titles)


def study():
    """Un único corte por jornada, con la misma muestra y semilla para todas las variantes."""
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        history = PlayoffHistory.load(con)
        draws = load_draws(con)
        champions = dict(con.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete").fetchall())
        ctx = GameContext.load(con, history.matchups.evaluation.games)
    games = ctx.games
    frame = games[["game_id", "season", "season_type", "era", "home_win"]].copy()
    frame["v4"] = games[MODELS[0]]
    _losses(frame, "v4", games.home_win, frame.v4)
    models = {"v4": history}
    for name, variant in (GAME_TRIALS | COMBINATIONS).items():
        result = predict(games, variant)
        frame[name] = result.probability
        _losses(frame, name, games.home_win, result.probability)
        if name in COMBINATIONS:
            models[name] = HistoryV5(history, ctx, result)
    scored = frame.loc[games.season_complete & frame.v4.notna()]
    series, titles = _playoffs(games, draws, champions, models)
    return Study(scored, series, titles)


def _comparison(sample, name):
    row = {"N": len(sample)}
    for metric in ("Brier", "Log-loss"):
        loss = sample[f"{metric} {name}"]
        delta = loss - sample[f"{metric} v4"]
        low, high = _interval(sample.season, delta)
        row[metric] = loss.mean()
        row[f"Δ {metric}"] = delta.mean()
        row[f"IC95 Δ {metric}"] = f"[{low:+.6f}, {high:+.6f}]" if name != "v4" else "—"
    return row


def variants(games):
    """Efecto individual y conjunto en partidos. Menor Brier es mejor."""
    rows = []
    po = games.season_type.eq("playoffs")
    for name in (*GAME_TRIALS, *COMBINATIONS):
        row = {"Cambio": name}
        for label, sample in [("todos", games), ("playoffs", games[po]), ("PO E3", games[po & games.era.eq(3)])]:
            diff = sample[f"Brier {name}"] - sample["Brier v4"]
            row[f"Δ {label}"] = diff.mean()
            if label != "PO E3":
                low, high = _interval(sample.season, diff)
                row[f"IC95 {label}"] = f"[{low:+.6f}, {high:+.6f}]"
        rows.append(row)
    return pd.DataFrame(rows).set_index("Cambio").round(6)


def comparison(results, *, since=1948):
    """Comparación por objetivo, con intervalos pareados por temporada."""
    rows = []
    playoffs = results.games.query("season_type == 'playoffs'")
    for label, frame in [("Partido PO", playoffs), ("Serie", results.series), ("Campeón", results.titles)]:
        sample = frame.loc[frame.season.ge(since)]
        for model in ("v4", *COMBINATIONS):
            rows.append({"Objetivo": label, "Modelo": model, **_comparison(sample, model)})
    return pd.DataFrame(rows).set_index(["Objetivo", "Modelo"]).round(6)


def by_era(results):
    rows = []
    for label, frame in [
        ("Partidos", results.games), ("Playoffs", results.games.query("season_type == 'playoffs'")),
        ("Series", results.series), ("Campeón", results.titles),
    ]:
        for era, sample in frame.groupby("era"):
            rows.append({"Objetivo": label, "Época": f"E{era}", **_comparison(sample, "v5")})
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
        for name in ("v4", "v5"):
            y, p = sample.home_win.to_numpy(float), sample[name].to_numpy()
            rows.append({"Muestra": label, "Modelo": name, "Pendiente": _slope(logit(p), y),
                         "Sesgo local (pp)": 100 * (p - y).mean(), **_comparison(sample, name)})
    return pd.DataFrame(rows).set_index(["Muestra", "Modelo"]).round(6)


def champions_table(titles):
    return titles.query("season >= 2017").set_index(["season", "Campeón"])[["Solo SRS", "v4", "v5"]]


def playoff_calibration(games):
    """Solo para el notebook. Requiere matplotlib de requirements-dev.txt."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter

    _, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained", sharey=True)
    playoffs = games.loc[games.season_type.eq("playoffs")]
    for ax, start in zip(axes, (1948, 1997), strict=True):
        sample = playoffs.loc[playoffs.season.ge(start)]
        ax.plot([0, 1], [0, 1], linestyle="--", color="#94a3b8", label="Ideal")
        for model, color in (("v4", "#075985"), ("v5", "#c2410c")):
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
