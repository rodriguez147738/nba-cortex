"""Tablas del notebook de T-51. Intervalos pareados por temporada de origen."""

import numpy as np
import pandas as pd

from src.ml import rapm
from src.ml.rapm_informed import OUTPUT
from src.ml.schemas import INFORMED, INFORMED_METRICS, RAPM


def results():
    frame = INFORMED_METRICS.validate(pd.read_parquet(OUTPUT / "validation.parquet"))
    rows = []
    for target, sample in frame[frame.season >= 1998].groupby("target"):
        totals = sample.pivot(index="season", columns="model", values="sse")
        if totals.isna().any().any():
            raise ValueError("Comparación sin emparejar")
        idx = np.random.default_rng(42).integers(len(totals), size=(2000, len(totals)))
        ref = totals.pure.to_numpy()[idx].sum(axis=1)
        for model, column in totals.items():
            selected = sample[sample.model == model]
            delta = 100 * (column.to_numpy()[idx].sum(axis=1) / ref - 1)
            rows.append(
                [
                    target,
                    model,
                    selected.games.sum(),
                    100 * (1 - column.sum() / totals.base.sum()),
                    np.sqrt(selected.margin_sse.sum() / selected.games.sum()),
                    100 * (column.sum() / totals.pure.sum() - 1),
                    *np.quantile(delta, [0.025, 0.975]),
                ]
            )
    return pd.DataFrame(
        rows,
        columns=[
            "Destino",
            "Modelo",
            "Partidos",
            "Mejora vs base (%)",
            "RMSE margen",
            "Δ ECM vs puro (%)",
            "P2,5",
            "P97,5",
        ],
    ).round(4)


def examples():
    players = INFORMED.validate(pd.read_parquet(OUTPUT / "players.parquet"))
    pure = RAPM.validate(pd.read_parquet(rapm.OUTPUT))
    keys = ["season", "player_id"]
    cases = [
        (1997, "jordami01"),
        (1998, "jordami01"),
        (2016, "jamesle01"),
        (2016, "curryst01"),
        (2016, "greendr01"),
        (2023, "jokicni01"),
    ]
    index = pd.MultiIndex.from_tuples(cases, names=keys)
    sample = players.set_index(keys + ["model"])[["rapm", "rapm_posterior_sd"]].unstack().reindex(index)
    result = pure.set_index(keys).loc[index, ["rapm", "ranking_eligible"]].rename(columns={"rapm": "puro"})
    result["anterior"] = sample["rapm", "previous"]
    result["cierre"] = sample["rapm", "closing"]
    result["± cierre (95 %)"] = 1.96 * sample["rapm_posterior_sd", "closing"]
    return result.round(2)
