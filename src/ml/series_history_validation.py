"""Comparabilidad histórica de T-22. Ejecutar python -m src.ml.series_history_validation."""

import duckdb
import numpy as np

from src.common import paths
from src.ml import series_data as source
from src.ml import series_history as history
from src.ml import series_importance as model

KEY = ["series_id", "player_id"]


def compare(reference, estimated):
    """Compara por clave y remuestrea temporadas completas, no jugadores sueltos."""
    a = reference.set_index(KEY).sort_index()
    b = estimated.set_index(KEY).sort_index()
    if not a.index.equals(b.index):
        raise ValueError("Jugadores distintos entre las dos valoraciones")
    delta = b.contribution_per100_team - a.contribution_per100_team
    leaders = a.series_rank.eq(1)
    retained = b[leaders].series_rank.eq(1)
    counts = retained.groupby(a.loc[leaders, "season"]).agg(["sum", "size"]).to_numpy()
    idx = np.random.default_rng(42).integers(len(counts), size=(2000, len(counts)))
    wins, n = counts[idx].sum(axis=1).T
    ranks = [df.groupby(level="series_id").contribution.rank(pct=True) for df in (a, b)]
    estimated_leaders = b.series_rank.eq(1)
    squared = (b.impact - a.impact).pow(2)
    estimated_rate = b.contribution_per100_team
    slope = estimated_rate.cov(a.contribution_per100_team) / estimated_rate.var()
    return {
        "leaders": int(retained.sum()),
        "ci95": np.quantile(wins / n, [0.025, 0.975]).round(4).tolist(),
        "top3": int(b[leaders].series_rank.le(3).sum()),
        "rank_corr": round(float(ranks[0].corr(ranks[1])), 4),
        "mae": round(float(delta.abs().mean()), 3),
        "leader_bias": round(float(delta[leaders].mean()), 3),
        "leader_mae": round(float(delta[leaders].abs().mean()), 3),
        "leader_p90": round(float(delta[leaders].abs().quantile(0.9)), 3),
        "impact_mse250": round(float(squared[a.possessions.ge(250)].mean()), 4),
        "slope": round(float(slope), 3),
        "estimated_leader_bias": round(float(delta[estimated_leaders].mean()), 3),
        "base_error": round(float(np.sqrt(model.ERROR**2 + squared[estimated_leaders].mean())), 4),
    }


def emulate(frame, regular, prior, historical, start, end):
    """Una máscara sorteada por serie, compartida entre ambos equipos."""
    cohort = historical[historical.season.between(start, end)]
    masks = [history.available_stats(g, g.season.iloc[0]) for _, g in cohort.groupby("series_id")]
    series = sorted(frame.series_id.unique())
    sample = np.random.default_rng(42).integers(len(masks), size=len(series))
    profiles = {sid: masks[i] for sid, i in zip(series, sample, strict=True)}
    return history.components(frame, regular, prior, emulate=start, profiles=profiles)


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        data = source.load(con)
        reg = history.regular_data(con)
        historical = history.aggregate(con, data.teams)
        control = history.aggregate(con, data.teams, source.YEARS)
        incomplete = history.aggregate(con, data.teams, source.YEARS, hide_minutes=0.15)
    agg = source.aggregate(source.game_inputs(data), data.teams)
    full = model.score(model.components(agg, model.box_inputs(data.regular, agg), data.prior))
    reference = model.comparison_metrics(full, data.series)
    for start, end, frame in [
        (1984, 1996, control),
        (1974, 1983, control),
        (1963, 1973, control),
        (1963, 1973, incomplete),
    ]:
        x = emulate(frame, reg, data.prior, historical, start, end)
        estimate = model.historical_score(x)
        result = model.comparison_metrics(estimate, data.series)
        print(start, end, "minutos ocultos" if frame is incomplete else "", compare(reference, result))


if __name__ == "__main__":
    run()
