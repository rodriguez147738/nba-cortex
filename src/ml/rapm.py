"""RAPM de liga regular por temporada. Regenerar con `python -m src.ml.rapm`."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.linalg import cho_factor, cho_solve
from threadpoolctl import threadpool_limits

from src.common import paths
from src.ml.schemas import RAPM, RAPM_RANKING_SHARE, RAPM_STABILITY, RAPM_VALIDATION, RAPM_VERSION

OUTPUT = paths.DATA_DIR / "ml" / "rapm" / "rapm.parquet"
SEED = 42
YEARS = range(1997, 2027)
ALPHAS = (500, 1000, 1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 6000, 7000, 10000)
TEAM_ALPHAS = (100, *ALPHAS, 15000, 20000, 30000)
REPEATS = 20
BINS = np.arange(0, 5001, 1000)
HOME = [f"home_player_{i}" for i in range(1, 6)]
AWAY = [f"away_player_{i}" for i in range(1, 6)]


def read_season(con, year):
    return con.execute(
        """
        SELECT s.* FROM fact_lineup_stint s JOIN dim_season d USING (season)
        WHERE s.season = ? AND s.season BETWEEN 1997 AND 2026 AND d.season_complete
          AND s.season_type = 'regular' AND game_validated AND possessions_validated
        ORDER BY game_id, stint_number
    """,
        [int(year)],
    ).df()


def _indicators(names):
    """Una columna por ID de la temporada, incluso si ha cambiado de equipo."""
    if pd.isna(names).any():
        raise ValueError("ID nulo en un quinteto validado")
    codes, ids = pd.factorize(names.ravel(), sort=True)
    n, k = names.shape
    x = sparse.csr_matrix((np.ones(n * k), codes, np.arange(0, n * k + 1, k)), shape=(n, len(ids)))
    x.sort_indices()
    return x, ids


def _design(block, fixed, keep):
    # La primera mitad son los ataques locales. La segunda son los visitantes.
    home, away = block[: block.shape[0] // 2], block[block.shape[0] // 2 :]
    roles = sparse.bmat([[home, -away], [away, -home]], format="csr")
    return sparse.hstack([fixed, roles[keep]], format="csr")


@dataclass
class Season:
    players: np.ndarray
    x: sparse.csr_matrix
    teams: sparse.csr_matrix
    game: np.ndarray
    side: np.ndarray
    weight: np.ndarray
    y: np.ndarray
    margin: np.ndarray
    excluded: int
    scoring_excluded: int
    lost_points: int

    @classmethod
    def build(cls, stints):
        if stints.empty:
            raise ValueError("Faltan tramos de temporada regular")
        game = pd.factorize(stints.game_id, sort=True)[0]
        margin = np.bincount(game, weights=(stints.home_pts - stints.away_pts).to_numpy(float))
        poss = np.r_[stints.home_poss, stints.away_poss].astype(float)
        points = np.r_[stints.home_pts, stints.away_pts].astype(float)
        keep = poss > 0
        side = np.repeat([1.0, -1.0], len(stints))[keep]
        neutral = stints.season.eq(2020) & stints.game_date.ge("2020-07-30")
        venue = np.where(np.tile(neutral, 2)[keep], 0.0, side)
        fixed = sparse.csr_matrix(np.column_stack([np.ones(len(side)), venue]))
        lineup, players = _indicators(np.vstack([stints[HOME].to_numpy(), stints[AWAY].to_numpy()]))
        teams, _ = _indicators(np.r_[stints.home_franchise_id, stints.away_franchise_id][:, None])
        return cls(
            players,
            _design(lineup, fixed, keep),
            _design(teams, fixed, keep),
            np.tile(game, 2)[keep],
            side,
            poss[keep],
            100 * points[keep] / poss[keep],
            margin,
            int((~keep).sum()),
            int((points[~keep] > 0).sum()),
            int(points[~keep].sum()),
        )


def folds(game, n_splits, seed):
    """El sorteo se hace sobre partidos completos y se expande a ambas direcciones."""
    ids, index = np.unique(game, return_inverse=True)
    return (np.random.default_rng(seed).permutation(len(ids)) % n_splits)[index]


def _cross_products(x, y, weight):
    weighted = x.T.multiply(weight).tocsr()
    return (weighted @ x).toarray(), weighted @ y


def _factor(gram, alpha):
    # Mismo criterio que Ridge(sample_weight=posesiones) sin estandarizar
    # indicadores. Las dos primeras columnas quedan libres.
    system = gram.copy(order="F")
    diagonal = np.arange(2, len(gram))
    system[diagonal, diagonal] += alpha
    return cho_factor(system, overwrite_a=True, check_finite=False)


def _coefficients(stats, alpha):
    gram, rhs = stats
    return cho_solve(_factor(gram, alpha), rhs, check_finite=False)


def cross_validate(data, year):
    """Suma de errores por dirección del tramo y por marcador final fuera del grupo."""
    split = folds(data.game, 5, [SEED, year])
    models = [("base", data.x[:, :2], (0,)), ("teams", data.teams, TEAM_ALPHAS), ("rapm", data.x, ALPHAS)]
    rows = []
    for model, x, alphas in models:
        errors = np.zeros((len(alphas), 2))
        for k in range(5):
            test = split == k
            stats = _cross_products(x[~test], data.y[~test], data.weight[~test])
            beta = np.column_stack([_coefficients(stats, a) for a in alphas])
            prediction = x[test] @ beta
            weight = data.weight[test]
            errors[:, 0] += weight @ (prediction - data.y[test, None]) ** 2
            # Los ceros no tienen exposición prevista. El marcador real incluye
            # también los puntos sin posesión y es común a los tres modelos.
            games, index = np.unique(data.game[test], return_inverse=True)
            signed = weight * data.side[test] / 100
            for i, pred in enumerate(prediction.T):
                margins = np.bincount(index, weights=signed * pred)
                errors[i, 1] += np.sum((margins - data.margin[games]) ** 2)
        for alpha, (sse, margin_sse) in zip(alphas, errors, strict=True):
            rows.append((year, model, alpha, sse, margin_sse, data.weight.sum(), len(data.margin)))
    return pd.DataFrame(rows, columns=["season", "model", "alpha", "sse", "margin_sse", "poss", "games"])


def select_alpha(cv, model):
    """Misma escala cada año. Cada posesión pesa igual al elegir la penalización."""
    return int(cv.loc[cv.model.eq(model)].groupby("alpha").sse.sum().idxmin())


def _exposure(x, weight):
    n = (x.shape[1] - 2) // 2
    return np.abs(x[:, 2:].T @ weight).reshape(2, n)


def _center(beta, exposure):
    parts = beta[2:].reshape(exposure.shape)
    means = (parts * exposure).sum(axis=1) / exposure.sum(axis=1)
    return parts - means[:, None], means


def _standard_errors(data, factor, beta, exposure, centered):
    """Bootstrap linealizado de partidos. Incluye la variación de las medias de centrado.

    La columna g es la derivada de los coeficientes al variar el peso del
    partido g entero. Eliminar la media de esas columnas mantiene fijo G.
    """
    size = len(data.margin)
    w = data.weight
    by_game = sparse.csr_matrix((w, (np.arange(len(w)), data.game)), shape=(len(w), size))
    residual = data.y - data.x @ beta
    scores = data.x.T @ by_game.multiply(residual[:, None])
    derivatives = cho_solve(factor, scores.toarray(), check_finite=False)[2:]
    attack, defense = np.split(derivatives, 2)
    shift = exposure[0] @ attack / exposure[0].sum() + exposure[1] @ defense / exposure[1].sum()
    # La media también cambia por el peso de los diez jugadores de ese partido.
    normalized = centered / exposure.sum(axis=1, keepdims=True)
    shift += by_game.T @ (data.x[:, 2:] @ np.r_[normalized[0], -normalized[1]])
    return np.std(attack + defense - shift, axis=1, ddof=1) * np.sqrt(size)


def _posterior_sd(data, gram, factor, beta, exposure):
    """DT del total centrado con previa normal e intercepto y localía libres."""
    inverse = cho_solve(factor, np.eye(len(gram)), check_finite=False)
    effective_df = np.einsum("ij,ji->", inverse, gram)
    residual = data.y - data.x @ beta
    sigma2 = (data.weight @ residual**2) / (len(data.y) - effective_df)

    # Cada fila suma ataque y defensa del jugador y resta ambas medias.
    # Proyectar conjuntamente conserva la covarianza entre los dos efectos.
    n = exposure.shape[1]
    shares = exposure / exposure.sum(axis=1, keepdims=True)
    total = np.tile(np.eye(n), (1, 2)) - shares.ravel()
    variance = np.einsum("ij,ij->i", total @ inverse[2:, 2:], total)
    return np.sqrt(sigma2 * variance)


def _mean_team_possessions(data):
    """Promedio anual de posesiones por franquicia, común también a traspasados."""
    # Dos columnas sin penalizar y un par ataque/defensa por equipo.
    n_teams = (data.teams.shape[1] - 2) // 2
    return data.weight.sum() / n_teams


def fit(data, alpha):
    gram, rhs = _cross_products(data.x, data.y, data.weight)
    factor = _factor(gram, alpha)
    beta = cho_solve(factor, rhs, check_finite=False)
    exposure = _exposure(data.x, data.weight)
    centered, means = _center(beta, exposure)
    se = _standard_errors(data, factor, beta, exposure, centered)
    team_poss = _mean_team_possessions(data)
    frame = pd.DataFrame(
        {
            "player_id": data.players,
            "off_rapm": centered[0],
            "def_rapm": centered[1],
            "rapm": centered.sum(axis=0),
            "off_poss": exposure[0].astype(int),
            "def_poss": exposure[1].astype(int),
            "estimator_variability": se,
            "rapm_posterior_sd": _posterior_sd(data, gram, factor, beta, exposure),
            "team_poss": team_poss,
            "ranking_eligible": exposure.mean(axis=0) >= RAPM_RANKING_SHARE * team_poss,
            "alpha": alpha,
        }
    )
    # Mostrar cómo varía la escala al penalizar más, sin cambiar el ajuste publicado.
    spreads = {}
    for value in (1000, 2000, 3000, 4500, 7000):
        parts, _ = _center(_coefficients((gram, rhs), value), exposure)
        spreads[value] = np.std(parts.sum(axis=0))
    return frame, means, spreads


def half_samples(data, year, alpha, repeats=REPEATS):
    """Dos estimaciones independientes de los coeficientes a penalización fija."""
    values = np.empty((repeats, 2, len(data.players)))
    for i in range(repeats):
        split = folds(data.game, 2, [SEED, year, i, 2])
        for k in (0, 1):
            mask = split == k
            x, weight = data.x[mask], data.weight[mask]
            beta = _coefficients(_cross_products(x, data.y[mask], weight), alpha)
            exposure = _exposure(x, weight)
            parts, _ = _center(beta, exposure)
            values[i, k] = np.where(exposure.sum(axis=0) > 0, parts.sum(axis=0), np.nan)
    return values


def split_stability(halves, possessions):
    """Correlación de Pearson entre mitades por franja de exposición completa."""
    rows = []
    bins = np.digitize(possessions, BINS) - 1
    for i, lower in enumerate(BINS):
        sample = halves[:, :, bins == i]
        estimates, counts = [], []
        for left, right in sample:
            valid = np.isfinite(left) & np.isfinite(right)
            if valid.sum() >= 3:
                estimates.append(np.corrcoef(left[valid], right[valid])[0, 1])
                counts.append(valid.sum())
        if estimates:
            rows.append((lower, sample.shape[2], np.mean(counts), np.mean(estimates), np.std(estimates)))
    return pd.DataFrame(rows, columns=["minimum", "n", "both", "correlation", "sd"])


def measure(con, cv):
    alpha = select_alpha(cv, "rapm")
    frames, samples, validation = [], [], []
    for year in YEARS:
        data = Season.build(read_season(con, year))
        frame, means, spreads = fit(data, alpha)
        frames.append(frame.assign(season=year, season_type="regular"))
        samples.append(half_samples(data, year, alpha))
        rows = cv.loc[cv.season.eq(year)].copy()
        primary = rows.model.eq("rapm")
        rows["raw_mean"] = np.where(primary & rows.alpha.eq(alpha), means.sum(), np.nan)
        rows["spread"] = rows.alpha.map(spreads).where(primary)
        validation.append(
            rows.assign(excluded=data.excluded, scoring_excluded=data.scoring_excluded, lost_points=data.lost_points)
        )
    results = pd.concat(frames, ignore_index=True)
    exposure = (results.off_poss + results.def_poss) / 2
    stability = split_stability(np.concatenate(samples, axis=2), exposure)
    return results, pd.concat(validation, ignore_index=True), stability


def _validated(frame, schema):
    result = frame.assign(model_version=RAPM_VERSION)
    return schema.validate(result[list(schema.columns)])


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con, threadpool_limits(limits=1, user_api="blas"):
        cv = pd.concat(
            [cross_validate(Season.build(read_season(con, year)), year) for year in YEARS], ignore_index=True
        )
        print(f"Penalización común del RAPM: {select_alpha(cv, 'rapm')}", flush=True)
        results, validation, stability = measure(con, cv)
    players = _validated(results, RAPM)
    metrics = _validated(validation, RAPM_VALIDATION)
    bands = _validated(stability, RAPM_STABILITY)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    players.to_parquet(OUTPUT, index=False)
    metrics.to_parquet(OUTPUT.with_name("validation.parquet"), index=False)
    bands.to_parquet(OUTPUT.with_name("stability.parquet"), index=False)
    return players


if __name__ == "__main__":
    print(f"{len(run()):,} filas en {OUTPUT}")
