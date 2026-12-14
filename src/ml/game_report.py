"""Solo para el notebook de validación. Requiere requirements-dev.txt, incluido matplotlib."""

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import PercentFormatter
from sklearn.calibration import calibration_curve
from sklearn.metrics import brier_score_loss, log_loss

from src.ml.game_model import MODELS, Evaluation, block_predictions

COLORS = ["#075985", "#c2410c"]
GAMES = {
    "0049700088": "Final 1998 · J6",
    "0041200406": "Final 2013 · J6",
    "0041500407": "Final 2016 · J7",
    "0041700316": "Oeste 2018 · J6",
}


def metrics_table(result: Evaluation) -> pd.DataFrame:
    return result.metrics().round(5)


def block_comparison(result: Evaluation) -> pd.DataFrame:
    """Cada bloque se añade a v2 de forma independiente, con los mismos cortes anuales."""
    scored = result.scored
    predictions = block_predictions(result)
    rows = []
    for label, sample in [("Todos", scored), ("Playoffs", scored.loc[scored.season_type.eq("playoffs")])]:
        for name, prob in predictions.loc[sample.index].items():
            rows.append({
                "Muestra": label, "Logística": name, "Partidos": len(sample),
                "Brier": brier_score_loss(sample.home_win, prob),
                "Log-loss": log_loss(sample.home_win, prob, labels=[False, True]),
                "Sesgo local": prob.mean() - sample.home_win.mean(),
            })
    return pd.DataFrame(rows).set_index(["Muestra", "Logística"]).round(6)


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
    labels = ["Logística · |coeficiente estandarizado|", "XGBoost · ganancia relativa"]
    for ax, model, color, label in zip(axes, MODELS, COLORS, labels, strict=True):
        ax.barh(np.arange(len(values)), values[model], color=color, height=0.65)
        ax.set_yticks(np.arange(len(values)), values.index)
        ax.set_xlabel(label, fontsize=9)
        ax.spines[["right", "top", "left"]].set_visible(False)
        ax.grid(axis="x", alpha=0.15)
    axes[1].xaxis.set_major_formatter(PercentFormatter(1))
    plt.show()
