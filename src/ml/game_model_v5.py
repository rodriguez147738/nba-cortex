"""Candidato a modelo de partido. Regenerar con `python -m src.ml.game_model_v5`."""

from dataclasses import dataclass, replace

import duckdb
import numpy as np
import pandas as pd
from scipy.special import expit, logit
from threadpoolctl import threadpool_limits

from src.common import paths
from src.ml.game_model import FEATURES, KEYS, _fit_delta, game_features
from src.ml.game_v5_features import EXTRA, GameContext
from src.ml.schemas import GAME_PREDICTIONS_V5, MODEL_VERSION_V5, NO_HISTORY

OUTPUT = paths.DATA_DIR / "ml" / "game_model_v5_1" / "predictions.parquet"
COLUMNS = (*FEATURES, *EXTRA, "zigzag")
INDEX = {key: i for i, key in enumerate(COLUMNS)}


@dataclass(frozen=True)
class Variant:
    features: tuple[str, ...] = tuple(FEATURES)
    decay: bool = False
    offset: bool = False
    platt: bool = False
    no_playoff_rest: bool = False
    original: bool = False  # Réplica de 521a561 para la comparación, sin publicar.


SRS = Variant(("srs",))
V5 = Variant(tuple(k for k in COLUMNS if k != "inactive"), decay=True, offset=True,
             platt=True, no_playoff_rest=True, original=True)
CORRECTED = replace(V5, original=False)
V51 = replace(CORRECTED, features=tuple(k for k in V5.features if k not in ("balance", "rest")))


@dataclass(frozen=True)
class Fit:
    weights: np.ndarray
    slope: float
    regular_delta: float
    playoff_delta: float
    no_playoff_rest: bool
    original: bool = False

    def phase_weights(self, phase):
        weights = self.weights.copy()
        if phase != "regular":
            weights[INDEX["recent_margin"]] = 0
        if phase != "playoffs":
            weights[INDEX["previous_series"]] = weights[INDEX["zigzag"]] = 0
        elif self.no_playoff_rest:
            weights[INDEX["rest"]] = 0
        return weights


@dataclass
class Forecast:
    probability: np.ndarray
    fits: dict[int, Fit]
    variant: Variant

    def predictions(self, games):
        if self.variant != V51:
            raise ValueError("Solo el candidato v5.1 puede publicar esta versión.")
        first = games.season.eq(1947)
        frame = games[KEYS].assign(
            p_home_win=np.where(first, 0.5, self.probability),
            model_version=np.where(first, NO_HISTORY, MODEL_VERSION_V5),
        )
        return GAME_PREDICTIONS_V5.validate(frame)


def _coefficients(x, y, weights, offset=None, *, original=False):
    """Newton con localía conocida, intercepto libre y L2 en escala estandarizada.

    Al invertir los equipos se cancela el intercepto. La varianza ponderada
    equivale a estandarizar con el mismo peso que cada partido tuvo al ajustar.
    """
    if original:
        penalty = np.var(x, axis=0)
    else:
        center = np.average(x, axis=0, weights=weights)
        penalty = np.average((x - center) ** 2, axis=0, weights=weights)
    penalty[penalty < 1e-12] = 1
    intercept = not original or offset is None
    if intercept:
        x = np.column_stack((x, np.ones(len(x))))
        penalty = np.r_[penalty, 0.]
    if offset is None:
        offset = 0.
    beta = np.zeros(x.shape[1])
    for _ in range(30):
        p = expit(x @ beta + offset)
        gradient = x.T @ ((p - y) * weights) + penalty * beta
        curvature = weights * p * (1 - p)
        hessian = (x.T * curvature) @ x + np.diag(penalty)
        step = np.linalg.solve(hessian, gradient)
        beta -= step
        if np.max(np.abs(step)) < 1e-9:
            return beta[:-1] if intercept else beta
    raise RuntimeError("La logística no ha convergido")


def _slope(raw, wins, venue=None):
    """Pendiente común sobre pronósticos previos sin calibrar y fuera de muestra."""
    if len(wins) < 500 or np.unique(wins).size < 2 or np.std(raw) < 1e-8:
        return 1.0
    return float(_coefficients(raw[:, None], wins, np.ones(len(raw)), venue)[0])


def predict(games: pd.DataFrame, variant: Variant = V51) -> Forecast:
    """Cada temporada se entrena y calibra exclusivamente con campañas ya cerradas."""
    columns = [INDEX[k] for k in variant.features]
    x = games[list(variant.features)].to_numpy(float, copy=True)
    y = games.home_win.to_numpy(float)
    regular = games.season_type.eq("regular").to_numpy()
    po = games.season_type.eq("playoffs").to_numpy()
    neutral = games.neutral.to_numpy()
    if "previous_series" in variant.features:
        x[~po, variant.features.index("previous_series")] = 0
    if variant.no_playoff_rest and "rest" in variant.features:
        x[po, variant.features.index("rest")] = 0
    seasons = games.season.to_numpy()
    completed = games.season_complete.to_numpy()
    venue = logit(games.home_rate.to_numpy(float))
    # v5 escalaba también la localía. En v5.1 solo se calibra la fuerza.
    fixed = np.zeros_like(venue) if variant.original else venue
    raw = np.full(len(games), np.nan)
    probability = raw.copy()
    fits = {}
    with threadpool_limits(limits=1, user_api="blas"):
        for year in np.unique(seasons):
            train = (seasons < year) & completed
            test = seasons == year
            if not train.any():
                continue
            age = year - 1 - seasons[train]
            weights = np.exp2(-age / 15) if variant.decay else np.ones(len(age))
            beta = _coefficients(x[train], y[train], weights, venue[train] if variant.offset else None,
                                 original=variant.original)
            years = np.unique(seasons[train])
            raw[test] = x[test] @ beta + (venue[test] if variant.original else 0.)
            valid = train & ~neutral & np.isfinite(raw)
            calibration = valid & np.isin(seasons, years[-15:])
            slope = _slope(raw[calibration], y[calibration], fixed[calibration]) if variant.platt else 1.0
            history = valid & np.isin(seasons, years[-20:])
            league = history & regular
            postseason = history & po
            reg_delta = _fit_delta(raw[league] * slope + fixed[league], y[league])
            po_delta = _fit_delta(raw[postseason] * slope + fixed[postseason], y[postseason])
            delta = np.where(po[test], po_delta, reg_delta)
            delta[neutral[test]] = 0
            probability[test] = expit(slope * raw[test] + fixed[test] + delta)
            full = np.zeros(len(COLUMNS))
            full[columns] = beta
            fits[year] = Fit(full, slope, reg_delta, po_delta, variant.no_playoff_rest, variant.original)
    return Forecast(probability, fits, variant)


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        games = GameContext.load(con, game_features(con)).games
    predictions = predict(games).predictions(games)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    predictions.to_parquet(OUTPUT, index=False)
    return predictions


if __name__ == "__main__":
    print(f"{len(run()):,} partidos en {OUTPUT}")
