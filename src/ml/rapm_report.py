"""Tablas y gráficos de notebooks/ml_rapm.ipynb. Los gráficos requieren requirements-dev."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml.rapm import OUTPUT, select_alpha
from src.ml.schemas import RAPM, RAPM_STABILITY, RAPM_VALIDATION


@dataclass
class Study:
    players: pd.DataFrame
    cv: pd.DataFrame
    stability: pd.DataFrame
    omitted: pd.DataFrame


def load():
    players = RAPM.validate(pd.read_parquet(OUTPUT))
    cv = RAPM_VALIDATION.validate(pd.read_parquet(OUTPUT.with_name("validation.parquet")))
    bands = RAPM_STABILITY.validate(pd.read_parquet(OUTPUT.with_name("stability.parquet")))
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        refs = con.execute(
            """
            SELECT o.season, o.player_id, o.player_name, o.team_abbr, o.mp, o.bpm,
                   p.net_plus_minus_per_100_poss AS on_off
            FROM obt_player_season o LEFT JOIN fact_player_season_pbp p USING (season, player_id, team_abbr)
            WHERE o.season BETWEEN ? AND ? AND o.season_complete
        """,
            [1997, 2026],
        ).df()
    paired = players.merge(refs, on=["season", "player_id"], how="outer", validate="1:1", indicator=True)
    paired["exposure"] = (paired.off_poss + paired.def_poss) / 2
    omitted = paired.loc[paired._merge.eq("right_only"), ["season", "player_id", "player_name", "mp"]]
    return Study(paired.loc[paired._merge.ne("right_only")].copy(), cv, bands, omitted)


def _best(cv):
    return {name: select_alpha(cv, name) for name in ("base", "teams", "rapm")}


def _chosen(cv):
    return cv.loc[cv.alpha.eq(cv.model.map(_best(cv)))]


def overview(study):
    chosen = _chosen(study.cv)
    sums = chosen.groupby("model")[["sse", "poss", "margin_sse", "games"]].sum()
    return pd.DataFrame(
        {
            "α": _best(study.cv),
            "ECM tramo": sums.sse / sums.poss,
            "Mejora ECM (%)": 100 * (1 - sums.sse / sums.at["base", "sse"]),
            "RMSE margen (pt)": np.sqrt(sums.margin_sse / sums.games),
        }
    ).round(5)


def seasons(study, start):
    cv = study.cv
    chosen = _chosen(cv)
    sse = chosen.pivot(index="season", columns="model", values="sse")
    margins = chosen.assign(rmse=np.sqrt(chosen.margin_sse / chosen.games)).pivot(
        index="season", columns="model", values="rmse"
    )
    candidates = cv.loc[cv.model.eq("rapm")]
    opt = candidates.loc[candidates.groupby("season").sse.idxmin()].set_index("season")
    base = chosen.loc[chosen.model.eq("base")].set_index("season")
    table = pd.DataFrame(
        {
            "Partidos": base.games,
            "α óptimo": opt.alpha,
            "Coste α común (%)": 100 * (sse.rapm / opt.sse - 1),
            "ECM base": sse.base / base.poss,
            "Mejora equipos (%)": 100 * (1 - sse.teams / sse.base),
            "Mejora RAPM (%)": 100 * (1 - sse.rapm / sse.base),
            "RMSE base": margins.base,
            "RMSE equipos": margins.teams,
            "RMSE RAPM": margins.rapm,
        }
    )
    return table.loc[start : start + 14].round(4)


def penalty_plot(study):
    import matplotlib.pyplot as plt

    cv = study.cv
    grid = cv.loc[cv.model.eq("rapm")].groupby("alpha")
    change = 100 * (1 - grid.sse.sum() / cv.loc[cv.model.eq("base"), "sse"].sum())
    spread = grid.spread.mean().dropna()
    _, axes = plt.subplots(1, 2, figsize=(10, 3.6), layout="constrained")
    for ax, series, label, color in zip(
        axes,
        (change, spread),
        ("Reducción del ECM de tramo (%)", "Desviación típica media (pt / 100)"),
        ("#036987", "#b45309"),
        strict=True,
    ):
        ax.plot(series.index, series, marker="o", color=color, linewidth=2)
        ax.axvline(select_alpha(cv, "rapm"), linestyle="--", color="#64748b", label="α común")
        ax.set(title=label, xlabel="Penalización α")
        ax.grid(alpha=0.18)
        ax.legend()
    plt.show()


def stability(study):
    table = study.stability.drop(columns="model_version").copy()
    table["Tramo"] = [f"{i}–<{j}" for i, j in zip(table.minimum, table.minimum[1:], strict=False)] + ["5000+"]
    return (
        table.drop(columns="minimum")
        .set_index("Tramo")
        .rename(
            columns={
                "n": "Jugador-temporadas",
                "both": "Presentes en ambas (media)",
                "correlation": "r mitades",
                "sd": "Desv. entre repartos",
            }
        )
        .round(3)
    )


def correlations(study):
    players = study.players
    rows = []
    for threshold in sorted({2000, int(players.min_poss.iloc[0])}):
        sample = players.loc[players.exposure.ge(threshold)]
        previous = sample[["season", "player_id", "rapm"]].copy()
        previous["season"] += 1
        years = sample.merge(previous, on=["season", "player_id"], suffixes=("", "_prev"))
        for label, frame, column in (
            ("BPM", sample, "bpm"),
            ("On/off", sample, "on_off"),
            ("RAPM año anterior", years, "rapm_prev"),
        ):
            pairs = frame.dropna(subset=[column])
            rows.append((threshold, label, len(pairs), pairs.rapm.corr(pairs[column])))
    return (
        pd.DataFrame(rows, columns=["Posesiones mín.", "Referencia", "Pares", "r"])
        .set_index(["Posesiones mín.", "Referencia"])
        .round(3)
    )


def _display(frame):
    result = frame[["season", "player_name", "team_abbr", "exposure", "off_rapm", "def_rapm", "rapm"]].copy()
    result["± 1,96 EE"] = 1.96 * frame.rapm_se
    result.columns = ["Año", "Jugador", "Equipo", "Posesiones", "Ataque", "Defensa", "RAPM", "± 1,96 EE"]
    return result.round(2).reset_index(drop=True)


def ranking(study, year):
    players = study.players
    result = _display(players.loc[players.reliable & players.season.eq(year)].nlargest(10, "rapm"))
    result.index = np.arange(1, len(result) + 1)
    return result


def examples(study):
    years = {
        "jordami01": (1997, 1998, 2002, 2003),
        "jamesle01": (2009, 2016, 2020),
        "curryst01": (2015, 2016, 2022),
        "jokicni01": (2021, 2023, 2025),
    }
    rows = pd.concat(
        [
            study.players.loc[study.players.player_id.eq(pid) & study.players.season.isin(seasons)]
            for pid, seasons in years.items()
        ]
    )
    result = _display(rows)
    result["Supera el corte"] = rows.reliable.to_numpy()
    return result


def penalty_check(study):
    """Coste máximo de compartir α y control de selección al dejar fuera un año."""
    rows = []
    for model in ("rapm", "teams"):
        sample = study.cv.loc[study.cv.model.eq(model)]
        errors = sample.pivot(index="season", columns="alpha", values="sse")
        common = select_alpha(sample, model)
        cost = 100 * (errors[common] / errors.min(axis=1) - 1)
        other = (errors.sum() - errors).idxmin(axis=1)
        rows.append(
            {
                "Modelo": model,
                "α común": common,
                "Mismo α sin el año evaluado": (other == common).sum(),
                "Año de mayor coste": cost.idxmax(),
                "Coste máximo ECM (%)": cost.max(),
            }
        )
    return pd.DataFrame(rows).set_index("Modelo").round(5)


def audit(study):
    base = study.cv.loc[study.cv.model.eq("base")]
    return pd.Series(
        {
            "Partidos válidos": base.games.sum(),
            "Ataques sin posesiones": base.excluded.sum(),
            "De ellos con puntos": base.scoring_excluded.sum(),
            "Puntos excluidos del ajuste": base.lost_points.sum(),
            "Jugador-temporadas con tramos": len(study.players),
            "Sin tramos válidos": len(study.omitted),
            "Superan el umbral": study.players.reliable.sum(),
        },
        name="Casos",
    ).to_frame()
