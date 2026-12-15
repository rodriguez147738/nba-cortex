"""Solo para el notebook de validación. Requiere requirements-dev.txt, incluido matplotlib."""

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import PercentFormatter
from sklearn.calibration import calibration_curve
from sklearn.metrics import brier_score_loss, log_loss

from src.ml.game_model import MODELS, SEED, Evaluation, block_predictions

COLORS = ["#075985", "#c2410c"]
GAMES = {
    "0049700088": "Final 1998 · J6",
    "0041200406": "Final 2013 · J6",
    "0041500407": "Final 2016 · J7",
    "0041700316": "Oeste 2018 · J6",
}


def metrics_table(result: Evaluation) -> pd.DataFrame:
    return result.metrics().round(5)


def brier_difference(games: pd.DataFrame, prediction: pd.Series, reference: pd.Series) -> dict:
    """IC95 percentil de la diferencia pareada, conservando temporadas enteras."""
    difference = (prediction - games.home_win) ** 2 - (reference - games.home_win) ** 2
    totals = difference.groupby(games.season).agg(["sum", "count"])
    draws = np.random.default_rng(SEED).integers(len(totals), size=(2000, len(totals)))
    samples = totals["sum"].to_numpy()[draws].sum(axis=1) / totals["count"].to_numpy()[draws].sum(axis=1)
    lower, upper = np.quantile(samples, [0.025, 0.975])
    return {"Δ Brier": difference.mean(), "IC95 inferior": lower, "IC95 superior": upper}


def block_comparison(result: Evaluation) -> pd.DataFrame:
    """Cada diferencia compara v4 con la variante de la fila en los mismos partidos."""
    scored = result.scored
    predictions = block_predictions(result)
    playoffs = scored.loc[scored.season_type.eq("playoffs")]
    rows = []
    for label, sample in [("Todos", scored), ("Playoffs", playoffs), ("Playoffs E3", playoffs.loc[playoffs.era.eq(3)])]:
        for name, prob in predictions.loc[sample.index].items():
            rows.append({
                "Muestra": label, "Logística": name, "Partidos": len(sample),
                "Brier": brier_score_loss(sample.home_win, prob),
                "Log-loss": log_loss(sample.home_win, prob, labels=[False, True]),
                **brier_difference(sample, sample[MODELS[0]], prob),
            })
    return pd.DataFrame(rows).set_index(["Muestra", "Logística"]).round(6)


def _bias(games: pd.DataFrame, group: pd.Series) -> pd.DataFrame:
    table = games.groupby(group).agg(
        Partidos=("game_id", "size"), Real=("home_win", "mean"), Prevista=(MODELS[0], "mean")
    )
    table["Sesgo (pp)"] = 100 * (table.Prevista - table.Real)
    return table.round(5)


def phase_metrics(result: Evaluation) -> pd.DataFrame:
    games = result.scored.query("era == 3")
    phase = games.season_type.rename("Fase")
    errors = (games[MODELS[0]] - games.home_win) ** 2
    return _bias(games, phase).assign(Brier=errors.groupby(phase).mean().round(6))


def playoff_decades(result: Evaluation) -> pd.DataFrame:
    games = result.scored.query("season_type == 'playoffs'")
    return _bias(games, (games.season // 10 * 10).rename("Década"))


def series_numbers(playoffs: pd.DataFrame) -> pd.Series:
    """En E3 cada pareja se cruza en una sola serie al año. Gold omite el número en 2026."""
    ordered = playoffs.sort_values(["season", "game_date", "game_id"])
    teams = ordered[["home_franchise_id", "away_franchise_id"]]
    return ordered.groupby([ordered.season, teams.min(axis=1), teams.max(axis=1)]).cumcount() + 1


def playoff_numbers(result: Evaluation) -> pd.DataFrame:
    games = result.scored.query("era == 3 and season_type == 'playoffs'")
    return _bias(games, series_numbers(games).rename("Partido de la serie"))


def annual_calibration(result: Evaluation) -> pd.DataFrame:
    """Medias por temporada regular. Un sesgo positivo favorece al local."""
    scored = result.scored
    regular = scored.loc[scored.season_type.eq("regular")]
    means = regular.groupby("season")[["home_win", *MODELS]].mean().rename(columns={"home_win": "Real"})
    for model in MODELS:
        means[f"Sesgo · {model}"] = means[model] - means["Real"]
    return means.rename_axis("Temporada")


def annual_tables(result: Evaluation) -> None:
    """Muestra primero las temporadas recientes en bloques de hasta 20 filas."""
    from IPython.display import display

    table = annual_calibration(result).sort_index(ascending=False).round(4)
    for start in range(0, len(table), 20):
        display(table.iloc[start:start + 20])


def examples(result: Evaluation) -> pd.DataFrame:
    games = result.scored.set_index("game_id").loc[list(GAMES)]
    table = pd.DataFrame(index=games.index)
    table["Local"] = games.home_team_abbr
    table["Visitante"] = games.away_team_abbr
    for model in MODELS:
        table[model] = games[model].map("{:.1%}".format)
    table["Marcador"] = games.home_pts.astype(str) + " – " + games.away_pts.astype(str)
    table["Ganador"] = games.home_team_abbr.where(games.home_win, games.away_team_abbr)
    return table.rename(index=GAMES).rename_axis("Partido")


def calibration(result: Evaluation) -> None:
    games = result.scored
    _, ax = plt.subplots(figsize=(7, 4.8), layout="constrained")
    ax.plot([0, 1], [0, 1], "--", color="#64748b", label="Calibración perfecta")
    for model, color in zip(MODELS, COLORS, strict=True):
        observed, predicted = calibration_curve(games.home_win, games[model], n_bins=12, strategy="quantile")
        ax.plot(predicted, observed, "o-", color=color, label=model, markersize=5)
    ax.set(xlim=(0, 1), ylim=(0, 1), xlabel="Probabilidad media prevista", ylabel="Frecuencia de victorias locales")
    ax.set_title("Victoria local  /  Calibración fuera de muestra", loc="left", weight="bold", pad=12)
    ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.spines[["right", "top"]].set_visible(False)
    ax.grid(alpha=0.15)
    ax.legend(frameon=False, loc="upper left")
    plt.show()


def importance(result: Evaluation) -> None:
    values = result.importance.sort_values("Logística")
    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(9, 6.5), layout="constrained")
    fig.suptitle(f"Importancia de las variables  /  Modelo para {result.importance_season}", weight="bold")
    labels = ["Logística · coeficiente estandarizado", "XGBoost · ganancia relativa"]
    for ax, model, color, label in zip(axes, MODELS, COLORS, labels, strict=True):
        ax.barh(np.arange(len(values)), values[model], color=color, height=0.65)
        ax.set_yticks(np.arange(len(values)), values.index)
        ax.set_xlabel(label, fontsize=9)
        ax.spines[["right", "top", "left"]].set_visible(False)
        ax.grid(axis="x", alpha=0.15)
    axes[0].axvline(0, color="#64748b", linewidth=0.8)
    axes[1].xaxis.set_major_formatter(PercentFormatter(1))
    plt.show()
