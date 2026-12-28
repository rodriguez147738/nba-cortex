"""T-56. Regenerar con python -m src.ml.rapm_combined. Solo necesita Gold en lectura."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from src.common import paths
from src.ml import rapm
from src.ml import rapm_informed as informed
from src.ml.schemas import (
    COMBINED,
    COMBINED_ALPHA,
    COMBINED_METRICS,
    COMBINED_RANKING_SHARE,
    COMBINED_VERSION,
)

OUTPUT = paths.DATA_DIR / "ml" / "rapm_combined"


def combined_prior(players, current_bpm, last_bpm, last_pure):
    """Por lado, 50 % BPM de t, 25 % BPM de t−1 y 25 % RAPM puro de t−1."""
    closing = informed.prior(players, current_bpm)
    previous = informed.prior(players, last_bpm, last_pure)
    return closing + 0.5 * previous


def _parts(data, stats, alpha, mean):
    beta, _ = informed.solve(stats, alpha, mean)
    effects, _ = rapm._center(beta, rapm._exposure(data.x, data.weight))
    return pd.DataFrame(effects.T, index=data.players, columns=informed.ROLES)


def _aligned(frame, players, fallback):
    return frame[informed.ROLES].reindex(players).fillna(dict(zip(informed.ROLES, fallback, strict=True)))


@dataclass
class SeasonFit:
    year: int
    players: pd.DataFrame
    pure: pd.DataFrame
    bpm: pd.DataFrame
    base: np.ndarray
    comparisons: dict[str, pd.DataFrame]


def ranking_eligible(off_poss, def_poss, team_poss):
    """Compara la exposición media de ambos lados con el mínimo de la temporada."""
    return (off_poss + def_poss) / 2 >= team_poss * COMBINED_RANKING_SHARE


def fit(data, year, current_bpm, last_bpm, last_pure):
    """Un único ajuste para cada jugador de la liga, también si ha cambiado de equipo."""
    stats = rapm._cross_products(data.x, data.y, data.weight)
    ids = data.players
    mean = combined_prior(ids, current_bpm, last_bpm, last_pure)
    players = informed.estimate(data, stats, COMBINED_ALPHA, mean)
    team_poss = rapm._mean_team_possessions(data)
    players = players.assign(
        season=year,
        season_type="regular",
        off_prior=mean[0],
        def_prior=mean[1],
        has_previous_rapm=players.index.isin(last_pure.index),
        team_poss=team_poss,
        ranking_eligible=ranking_eligible(players.off_poss, players.def_poss, team_poss),
    )
    # La siguiente temporada hereda el ajuste puro de T-39. Nunca se realimenta el combinado.
    pure = _parts(data, stats, informed.PURE, np.zeros_like(mean))
    base = np.linalg.solve(stats[0][:2, :2], stats[1][:2])
    comparisons = {}
    if year > 1997:
        comparisons["closing"] = _parts(data, stats, informed.CLOSING, informed.prior(ids, current_bpm))
        comparisons["previous"] = _parts(data, stats, informed.PREVIOUS, informed.prior(ids, last_bpm, last_pure))
    return SeasonFit(year, players, pure, current_bpm, base, comparisons)


def within_error(data, prediction):
    """Quita la media del residuo de cada equipo atacante dentro de cada partido."""
    key = 2 * data.game + (data.side < 0)
    residual = data.y - prediction
    weights = np.bincount(key, weights=data.weight)
    totals = np.bincount(key, weights=data.weight * residual)
    return data.weight @ (residual - totals[key] / weights[key]) ** 2


def validate_transfer(origin, data, target):
    """La media, la ventaja de campo y las valoraciones se congelan antes del destino."""
    ids = data.players
    pure = _aligned(origin.pure, ids, (-0.5, -0.5))
    bpm = origin.bpm.rename(columns={"obpm": "off_rapm", "dbpm": "def_rapm"})
    blend = (pure + _aligned(bpm, ids, (-1.5, -0.5))) / 2
    models = {"pure": pure, "blend": blend, **origin.comparisons, "combined": origin.players}
    base = data.x[:, :2] @ origin.base
    rows = []
    for model, frame in models.items():
        parts = _aligned(frame, ids, (-1.0, -0.5))
        predicted = base + data.x[:, 2:] @ parts.to_numpy().T.ravel()
        sse, margin = informed.errors(data, slice(None), predicted)
        rows.append(
            (
                origin.year,
                target,
                model,
                sse,
                within_error(data, predicted),
                margin,
                data.weight.sum(),
                len(data.margin),
            )
        )
    return pd.DataFrame(rows, columns=["season", "target", "model", "sse", "within_sse", "margin_sse", "poss", "games"])


def measure(con):
    players, validation = [], []
    # Hay BPM de 1996, pero los tramos empiezan en 1997. La parte de RAPM ausente aporta cero.
    last_bpm = informed.box(con, 1996)
    last_pure = pd.DataFrame(columns=informed.ROLES, dtype=float)
    origin = None
    for year in rapm.YEARS:
        data = rapm.Season.build(rapm.read_season(con, year))
        if origin is not None and origin.year >= 1998:
            validation.append(validate_transfer(origin, data, "next_regular"))
        origin = fit(data, year, informed.box(con, year), last_bpm, last_pure)
        players.append(origin.players.reset_index())
        if year >= 1998:
            validation.append(validate_transfer(origin, informed.playoffs(con, year), "playoffs"))
        last_bpm, last_pure = origin.bpm, origin.pure
    return pd.concat(players, ignore_index=True), pd.concat(validation, ignore_index=True)


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con, threadpool_limits(1, user_api="blas"):
        players, validation = measure(con)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for frame, schema, name in [(players, COMBINED, "players"), (validation, COMBINED_METRICS, "validation")]:
        result = frame.assign(model_version=COMBINED_VERSION)
        schema.validate(result[list(schema.columns)]).to_parquet(OUTPUT / f"{name}.parquet", index=False)
    print(f"{len(players):,} estimaciones en {OUTPUT}")


if __name__ == "__main__":
    run()
