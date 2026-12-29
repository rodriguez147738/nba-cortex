"""T-57. Intentos al aro y corrección del acierto rival en triples."""

import numpy as np
import pandas as pd
from scipy import linalg, sparse
from scipy.linalg import cho_solve

from src.ml import rapm
from src.ml.rapm_informed import PURE

ALPHAS = (300, 600, 1000, 1500, 2500)
INITIAL_ALPHA = 1500


def prior_alpha(losses, year):
    previous = [errors for season, errors in losses.items() if season < year]
    if not previous:
        return INITIAL_ALPHA
    return ALPHAS[np.argmin(np.sum(previous, axis=0))]


def standardize(raw, weight):
    """El coeficiente original aumenta los tiros rivales. Se invierte antes de centrar."""
    use = (weight > 0) & np.isfinite(raw)
    result = np.zeros_like(raw, dtype=float)
    if use.any():
        centered = np.average(raw[use], weights=weight[use]) - raw[use]
        std = np.sqrt(np.average(centered**2, weights=weight[use]))
        if std > 0:
            result[use] = centered / std
    return result


def per_attack(stints, by_side):
    """Mismo orden que Season.build, incluidas las filas sin tiros."""
    key = pd.MultiIndex.from_frame(stints[["game_id", "stint_number"]])
    values = by_side.unstack("is_home").reindex(index=key, columns=[True, False]).fillna(0)
    return values.to_numpy(dtype=float).T.ravel()


def rim_design(stints, shots):
    # Los tiros de equipo de fin de periodo (pid 0) sin coordenadas son lejanos.
    # Solo una distancia desconocida de un jugador invalida ambos ataques del tramo.
    missing = shots.loc[shots.distance_ft.isna() & shots.pid.ne(0), ["game_id", "stint_number"]].drop_duplicates()
    clean = stints.merge(missing, how="left", indicator=True, on=["game_id", "stint_number"])
    clean = clean.loc[clean["_merge"].eq("left_only")]
    data = rapm.Season.build(clean)
    attempts = shots.groupby(["game_id", "stint_number", "is_home"]).is_rim.sum()
    keep = np.r_[clean.home_poss, clean.away_poss] > 0
    y = 100 * per_attack(clean, attempts)[keep] / data.weight
    # El local identifica el pabellón salvo en la burbuja, tratada como una única sede neutral.
    venue = clean.home_franchise_id.mask(clean.season.eq(2020) & clean.game_date.ge("2020-07-30"), -1)
    arena = pd.get_dummies(venue, dtype=float).to_numpy()
    k = len(data.players)
    defense = -data.x[:, 2 + k :]
    x = sparse.hstack([data.x[:, : 2 + k], defense, sparse.csr_matrix(np.tile(arena, (2, 1))[keep])], format="csr")
    penalty = np.r_[0.0, 0.0, np.ones(2 * k), np.full(arena.shape[1], 0.02)]
    return data, x, y, penalty, len(stints) - len(clean)


def solve(stats, penalty, alpha):
    gram, rhs = stats
    a = gram.copy(order="F")
    a[np.diag_indices_from(a)] += alpha * penalty
    return linalg.cho_solve(linalg.cho_factor(a, overwrite_a=True, check_finite=False), rhs, check_finite=False)


def fit_rim(stints, shots, year, alpha):
    data, x, y, penalty, omitted = rim_design(stints, shots)
    w = data.weight
    split = rapm.folds(data.game, 2, [rapm.SEED, year])
    halves = [rapm._cross_products(x[split == i], y[split == i], w[split == i]) for i in range(2)]
    errors = np.zeros(len(ALPHAS))
    for i, train in enumerate(halves):
        test = split != i
        for j, candidate in enumerate(ALPHAS):
            errors[j] += w[test] @ (y[test] - x[test] @ solve(train, penalty, candidate)) ** 2
    full = tuple(a + b for a, b in zip(*halves, strict=True))
    k = len(data.players)
    raw = solve(full, penalty, alpha)[2 + k : 2 + 2 * k]
    weight = rapm._exposure(data.x, w)[1]
    result = pd.DataFrame(
        {
            "season": year,
            "player_id": data.players,
            "rim": standardize(raw, weight),
            "prevented": -raw,
            "def_poss": weight,
            "alpha": alpha,
        }
    )
    return result, errors, omitted


PRIOR_ATTEMPTS = 100


def expected_threes(threes):
    """Probabilidad del tirador en los demás partidos de esa regular, con 100 intentos de liga."""
    made = threes.made.astype(float)
    game = made.groupby(threes.game_id)
    player = made.groupby(threes.pid)
    player_game = made.groupby([threes.pid, threes.game_id])
    league_rate = (made.sum() - game.transform("sum")) / (len(made) - game.transform("size"))
    if league_rate.isna().any():
        raise ValueError("Se necesitan triples de más de un partido")
    hits = player.transform("sum") - player_game.transform("sum")
    attempts = player.transform("size") - player_game.transform("size")
    return (hits + PRIOR_ATTEMPTS * league_rate) / (attempts + PRIOR_ATTEMPTS)


def defensive_delta(data, points):
    """Cambio exacto del ajuste puro al fijar su ataque y reajustar defensa, constante y localía."""
    defense = data.x[:, 2 + len(data.players) :]
    x = sparse.hstack([data.x[:, :2], defense], format="csr")
    gram, rhs = rapm._cross_products(x, 100 * points / data.weight, data.weight)
    change = cho_solve(rapm._factor(gram, PURE), rhs)[2:]
    weight = -np.asarray(defense.T @ data.weight).ravel()
    return change - np.average(change, weights=weight)


def triple_correction(stints, shots, year):
    data = rapm.Season.build(stints)
    # Los lanzamientos de equipo y los de 40 pies o más conservan sus puntos
    # reales y quedan fuera del cálculo del acierto del tirador y de la liga.
    threes = shots.loc[shots.is_three & shots.pid.gt(0) & ~shots.distance_ft.ge(40)].sort_values(
        ["game_id", "stint_number", "is_home", "pid", "made"]
    )
    threes["delta"] = 3 * (expected_threes(threes) - threes.made.astype(float))
    points = per_attack(stints, threes.groupby(["game_id", "stint_number", "is_home"]).delta.sum())
    keep = np.r_[stints.home_poss, stints.away_poss] > 0
    return pd.DataFrame({"season": year, "player_id": data.players, "luck": defensive_delta(data, points[keep])})
