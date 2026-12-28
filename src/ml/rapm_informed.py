"""T-51. Reproducir con python -m src.ml.rapm_informed. No escribe en el directorio de T-39."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.linalg import cho_solve
from threadpoolctl import threadpool_limits

from src.common import paths
from src.ml import rapm
from src.ml.schemas import INFORMED, INFORMED_METRICS, INFORMED_VERSION

OUTPUT = paths.DATA_DIR / "ml" / "rapm_informed"
PURE, PREVIOUS, CLOSING = 2500, 4000, 5000
GRID = (1000, 1500, 2000, PURE, 3000, 4000, 5000, 7000)
ROLES = ["off_rapm", "def_rapm"]


def box(con, year):
    """Solo las componentes de regular, una fila de temporada incluso en traspasos."""
    frame = (
        con.execute(
            """SELECT player_id, obpm, dbpm FROM obt_player_season
           WHERE season = ? AND season_complete""",
            [int(year)],
        )
        .df()
        .set_index("player_id")
    )
    if not frame.index.is_unique:
        raise ValueError(f"BPM duplicado en {year}")
    return frame.clip(lower=[-8.0, -5.0], upper=[10.0, 6.0], axis=1)


def prior(players, bpm, previous=None):
    """Sin RAPM anterior se está construyendo la variante descriptiva de cierre."""
    missing = {"obpm": -1.5 if previous is None else -2.0, "dbpm": -0.5}
    parts = bpm.reindex(players).fillna(missing)[["obpm", "dbpm"]].to_numpy(float)
    if previous is not None:
        parts += previous.reindex(players)[ROLES].fillna(0.0).to_numpy(float)
    return 0.5 * parts.T


def solve(stats, alpha, mean):
    gram, rhs = stats
    shifted = rhs.copy()
    shifted[2:] += alpha * mean.ravel()
    factor = rapm._factor(gram, alpha)
    return cho_solve(factor, shifted, check_finite=False), factor


def estimate(data, stats, alpha, mean):
    beta, factor = solve(stats, alpha, mean)
    exposure = rapm._exposure(data.x, data.weight)
    parts, _ = rapm._center(beta, exposure)
    sd = rapm._posterior_sd(data, stats[0], factor, beta, exposure)
    return pd.DataFrame(
        {
            "player_id": data.players,
            "off_rapm": parts[0],
            "def_rapm": parts[1],
            "rapm": parts.sum(axis=0),
            "off_poss": exposure[0].astype(int),
            "def_poss": exposure[1].astype(int),
            "rapm_posterior_sd": sd,
            "alpha": alpha,
        }
    ).set_index("player_id")


def errors(data, take, values):
    """ECM ponderado por posesión y error del margen entre local y visitante."""
    games, ids = np.unique(data.game[take], return_inverse=True)
    w = data.weight[take]
    signs = data.side[take] * w / 100
    margins = np.bincount(ids, weights=values * signs)
    return np.array([w @ (data.y[take] - values) ** 2, np.sum((data.margin[games] - margins) ** 2)])


def metrics(data, season, target, losses):
    return pd.DataFrame(
        [
            {
                "season": season,
                "target": target,
                "model": name,
                "sse": sse,
                "margin_sse": margin,
                "games": len(data.margin),
                "poss": data.weight.sum(),
            }
            for name, (sse, margin) in losses.items()
        ]
    )


def validate_regular(data, year, previous_mean):
    """Diagnóstico T-39 por partido. La previa nunca incluye el BPM de la regular evaluada."""
    split = rapm.folds(data.game, 5, [rapm.SEED, year])
    losses = {name: np.zeros(2) for name in ("base", "pure", "previous")}
    grid = np.zeros(len(GRID))
    for k in range(5):
        test = split == k
        stats = rapm._cross_products(data.x[~test], data.y[~test], data.weight[~test])
        gram, rhs = stats
        x = data.x[test]
        base = np.linalg.solve(gram[:2, :2], rhs[:2])
        losses["base"] += errors(data, test, x[:, :2] @ base)
        for i, alpha in enumerate(GRID):
            loss = errors(data, test, x @ rapm._coefficients(stats, alpha))
            grid[i] += loss[0]
            if alpha == PURE:
                losses["pure"] += loss
        if previous_mean is not None:
            beta, _ = solve(stats, PREVIOUS, previous_mean)
            losses["previous"] += errors(data, test, x @ beta)
    if previous_mean is None:
        del losses["previous"]
    return metrics(data, year, "regular_cv", losses), grid


@dataclass
class Source:
    year: int
    base: np.ndarray
    pure: pd.DataFrame
    bpm: pd.DataFrame
    closing: pd.DataFrame
    previous: pd.DataFrame | None

    def transfer(self, data, target):
        """El objetivo solo aporta los quintetos y la exposición. Ni siquiera se reajusta la localía."""
        base = data.x[:, :2] @ self.base
        x = data.x[:, 2:]

        def score(frame, fallback):
            parts = frame.reindex(data.players).fillna(dict(zip(ROLES, fallback, strict=True)))
            return x @ parts[ROLES].to_numpy(float).T.ravel()

        pure = score(self.pure, (-0.5, -0.5))
        bpm = score(self.bpm.rename(columns={"obpm": ROLES[0], "dbpm": ROLES[1]}), (-1.5, -0.5))
        values = {
            "base": base,
            "pure": base + pure,
            "bpm": base + bpm,
            "blend": base + (pure + bpm) / 2,
            "closing": base + score(self.closing, (-1.0, -0.5)),
        }
        if self.previous is not None:
            values["previous"] = base + score(self.previous, (-1.0, -0.5))
        losses = {name: errors(data, slice(None), pred) for name, pred in values.items()}
        return metrics(data, self.year, target, losses)


def playoffs(con, year):
    return rapm.Season.build(
        con.execute(
            """SELECT s.* FROM fact_lineup_stint s JOIN dim_season USING (season)
           WHERE s.season = ? AND season_complete AND s.season_type = 'playoffs'
           ORDER BY game_id, stint_number""",
            [int(year)],
        ).df()
    )


def measure(con):
    source = None
    results, scores = [], []
    cumulative = np.zeros(len(GRID))
    for year in rapm.YEARS:
        data = rapm.Season.build(rapm.read_season(con, year))
        stats = rapm._cross_products(data.x, data.y, data.weight)
        previous = None
        mean = None
        if source is not None:
            scores.append(source.transfer(data, "next_regular"))
            mean = prior(data.players, source.bpm, source.pure)
            previous = estimate(data, stats, PREVIOUS, mean)
        cv, grid = validate_regular(data, year, mean)
        scores.append(cv)
        cumulative += grid
        # Para un corte posterior a la regular de t solo se selecciona con regulares hasta t.
        alpha = GRID[cumulative.argmin()]
        zero = np.zeros((2, len(data.players)))
        pure = estimate(data, stats, PURE, zero)
        historical = pure if alpha == PURE else estimate(data, stats, alpha, zero)
        bpm = box(con, year)
        closing = estimate(data, stats, CLOSING, prior(data.players, bpm))
        base = np.linalg.solve(stats[0][:2, :2], stats[1][:2])
        source = Source(year, base, pure, bpm, closing, previous)
        scores.append(source.transfer(playoffs(con, year), "playoffs"))
        for model, frame in (("closing", closing), ("previous", previous), ("historical", historical)):
            if frame is not None:
                results.append(frame.reset_index().assign(season=year, season_type="regular", model=model))
        print(year, alpha, flush=True)
    return pd.concat(results, ignore_index=True), pd.concat(scores, ignore_index=True)


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con, threadpool_limits(1, user_api="blas"):
        players, scores = measure(con)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for frame, contract, name in [(players, INFORMED, "players"), (scores, INFORMED_METRICS, "validation")]:
        result = frame.assign(model_version=INFORMED_VERSION)
        contract.validate(result[list(contract.columns)]).to_parquet(OUTPUT / f"{name}.parquet", index=False)


if __name__ == "__main__":
    run()
