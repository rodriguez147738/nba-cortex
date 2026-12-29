"""Tablas y curvas para notebooks/ml_rapm_combinado.ipynb. Requiere las dependencias de desarrollo."""

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml.rapm import SEED
from src.ml.rapm_combined import OUTPUT
from src.ml.schemas import COMBINED, COMBINED_METRICS, COMBINED_RANKING_SHARE

EXTENDED_SHARE = 0.20
MAIN_LABEL = f"{COMBINED_RANKING_SHARE * 100:.0f} %"
EXTENDED_LABEL = f"{EXTENDED_SHARE * 100:.0f} %"
PLAYERS = ("jamesle01", "jordami01", "onealsh01", "curryst01", "jokicni01", "antetgi01")
LABELS = {
    "pure": "Puro",
    "previous": "Año anterior",
    "closing": "Cierre",
    "blend": "Media puro y BPM",
    "combined": "Combinado",
}


def ranked(players):
    """El filtro se aplica antes de calcular los puestos. Los empates comparten posición."""
    data = players.sort_values(["rapm", "season", "player_id"], ascending=[False, True, True]).copy()
    data["exposure"] = (data.off_poss + data.def_poss) / 2
    data["share"] = data.exposure / data.team_poss
    data["margin"] = 1.96 * data.rapm_posterior_sd
    extended = data.rapm.where(data.share >= EXTENDED_SHARE)
    data["extended_rank"] = extended.rank(method="min", ascending=False).astype("Int64")
    eligible = data.rapm.where(data.ranking_eligible)
    data["eligible_rank"] = eligible.rank(method="min", ascending=False).astype("Int64")
    data["year_rank"] = extended.groupby(data.season).rank(method="min", ascending=False).astype("Int64")
    return data


def load():
    players = COMBINED.validate(pd.read_parquet(OUTPUT / "players.parquet"))
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        names = con.execute(
            """SELECT season, player_id, player_name, main_team_abbr, mp
               FROM obt_player_season WHERE season BETWEEN ? AND ? AND season_complete""",
            [1997, 2026],
        ).df()
    return ranked(players.merge(names, on=["season", "player_id"], how="left", validate="1:1"))


def table(rows):
    sample = rows.assign(percentage=100 * rows.share)
    columns = {
        "eligible_rank": f"Puesto ≥{MAIN_LABEL}",
        "extended_rank": f"Puesto ≥{EXTENDED_LABEL}",
        "player_name": "Jugador",
        "season": "Año",
        "main_team_abbr": "Equipo",
        "off_rapm": "Ataque",
        "def_rapm": "Defensa",
        "rapm": "Total",
        "margin": "± 95 %",
        "percentage": "Exp. (%)",
        "year_rank": f"Anual ≥{EXTENDED_LABEL}",
    }
    return sample[list(columns)].rename(columns=columns).round(2).reset_index(drop=True)


def ranking(data, *, eligible=True, unique=False, n=15):
    rows = data.loc[data.ranking_eligible if eligible else data.extended_rank.notna()]
    if unique:
        rows = rows.drop_duplicates("player_id")
    return table(rows.head(n))


def additional_seasons(data, n=10):
    """Temporadas que solo aparecen al ampliar el ranking."""
    return ranking(data.loc[~data.ranking_eligible], eligible=False, n=n)


def peaks(data, eligible=True):
    selected = data.loc[data.player_id.isin(PLAYERS)]
    selected = selected.loc[selected.ranking_eligible if eligible else selected.extended_rank.notna()]
    return table(selected.drop_duplicates("player_id"))


def annual_leaders(data, start, end):
    sample = data.loc[data.season.between(start, end) & data.extended_rank.notna()]

    def leaders(rows):
        return rows.drop_duplicates("season").set_index("season")[["player_name", "rapm", "mp"]]

    return (
        pd.concat({MAIN_LABEL: leaders(sample[sample.ranking_eligible]), EXTENDED_LABEL: leaders(sample)}, axis=1)
        .sort_index()
        .rename(columns={"player_name": "Jugador", "rapm": "Total", "mp": "Minutos"})
        .round(2)
    )


def careers(data):
    """Cada punto es una temporada regular. Las interrupciones de carrera dejan huecos."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    fig, axes = plt.subplots(3, 2, figsize=(13, 10), sharex=True, sharey=True, layout="constrained")
    fig.suptitle("Impacto por 100 posesiones frente a la media de cada liga", fontsize=16)
    for ax, player in zip(axes.flat, PLAYERS, strict=True):
        frame = data.loc[data.player_id.eq(player)].set_index("season")
        best = frame.loc[frame.ranking_eligible, "rapm"].idxmax()
        annual = frame.reindex(range(1997, 2027))
        ax.fill_between(
            annual.index, annual.rapm - annual.margin, annual.rapm + annual.margin, color="#99c8ee", alpha=0.38
        )
        ax.plot(annual.index, annual.rapm, color="#146487", lw=2)
        for flag, color in [(True, "#146487"), (False, "white")]:
            points = frame[frame.ranking_eligible.eq(flag)]
            ax.scatter(points.index, points.rapm, edgecolors="#146487", color=color, zorder=3, s=34)
        ax.set_title(frame.player_name.iloc[0], loc="left", fontweight="bold")
        ax.set_title(f"{best} · {frame.at[best, 'rapm']:+.2f}", loc="right", color="#146487")
        ax.axhline(0, color="#858f96", lw=0.8)
        ax.grid(axis="y", alpha=0.22)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.set_xticks([1997, 2002, 2007, 2012, 2017, 2022, 2026])
        ax.set_xlim(1996, 2027)
        ax.set_ylim(-5, 17)
        ax.tick_params(labelbottom=True, labelsize=9)
    handles = [
        Line2D([], [], marker="o", mfc=color, mec="#146487", linestyle="none", label=label)
        for color, label in [("#146487", f"Alcanza el {MAIN_LABEL}"), ("white", f"Por debajo del {MAIN_LABEL}")]
    ]
    fig.legend(handles=handles, ncol=2, loc="outside lower center", frameon=False)
    return fig


def comparison():
    metrics = COMBINED_METRICS.validate(pd.read_parquet(OUTPUT / "validation.parquet"))
    rows = []
    for target, label in [("playoffs", "Playoffs"), ("next_regular", "Siguiente regular")]:
        selected = metrics[metrics.target.eq(target)]
        wide = selected.pivot(index="season", columns="model", values="within_sse")
        idx = np.random.default_rng(SEED).integers(len(wide), size=(2000, len(wide)))
        for model, name in LABELS.items():
            total = selected.loc[selected.model.eq(model), ["sse", "margin_sse", "games", "poss"]].sum()
            reference = wide[model].to_numpy()
            proposed = wide.combined.to_numpy()
            change = 100 * (proposed[idx].sum(1) / reference[idx].sum(1) - 1)
            rows.append(
                [
                    label,
                    name,
                    int(total.games),
                    total.sse / total.poss,
                    np.sqrt(total.margin_sse / total.games),
                    100 * (proposed.sum() / reference.sum() - 1),
                    *np.quantile(change, [0.025, 0.975]),
                ]
            )
    return pd.DataFrame(
        rows,
        columns=[
            "Destino",
            "Referencia",
            "Partidos",
            "ECM tramo",
            "RMSE margen",
            "Δ dentro del partido (%)",
            "P2,5",
            "P97,5",
        ],
    ).round(4)
