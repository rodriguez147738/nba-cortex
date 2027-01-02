"""Comparabilidad histórica de T-22. Ejecutar python -m src.ml.series_history_validation."""

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml import series_data as source
from src.ml import series_history as history
from src.ml import series_importance as model
from src.ml import series_signal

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


def _draw_profiles(frame, historical, start, end):
    """Un único sorteo para la cobertura de equipo y los campos de los dos planteles."""
    cohort = historical[historical.season.between(start, end)]
    groups = cohort.groupby("series_id")
    series = sorted(frame.series_id.unique())
    sample = np.random.default_rng(42).integers(groups.ngroups, size=len(series))
    return groups, series, sample


def emulate(frame, regular, prior, historical, start, end, *, enhanced=False):
    """Una máscara sorteada por serie, compartida entre ambos equipos."""
    groups, series, sample = _draw_profiles(frame, historical, start, end)
    masks = [history.available_stats(g, g.season.iloc[0]) for _, g in groups]
    profiles = {sid: masks[i] for sid, i in zip(series, sample, strict=True)}
    return history.components(frame, regular, prior, emulate=start, profiles=profiles, enhanced=enhanced)


def roster_changes(teams, minutes, priors, start, end):
    """Compara dos rotaciones valoradas con la misma P de la primera temporada."""
    keys = ["season", "team_abbr"]
    sides = ["team_attack", "team_defense"]
    ratings = ["prior_off", "prior_def"]
    previous = priors[priors.season.between(start, end)]

    def rotation(offset):
        roster = minutes[minutes.season.between(start + offset, end + offset)].copy()
        roster["season"] -= offset
        x = roster.merge(previous, on=history.KEY, how="left", validate="m:1")
        x[ratings] = x[ratings].fillna(dict(zip(ratings, history.FALLBACK, strict=True))).mul(x.mp, axis=0)
        total = x.groupby(keys)[[*ratings, "mp"]].sum()
        values = 5 * total[ratings].div(total.mp, axis=0)
        actual = teams.assign(season=teams.season - offset).set_index(keys)[sides]
        return values.join(actual, how="inner", validate="1:1")

    before = rotation(0)
    delta = (rotation(1) - before).dropna()
    delta -= delta.groupby(level="season").transform("mean")
    # Descontar la regresión a la media en ambas diferencias.
    x = np.column_stack([np.ones(len(delta)), before.loc[delta.index, sides]])
    return delta - x @ np.linalg.lstsq(x, delta, rcond=None)[0]


def partial_r2(frame, predicted, side):
    x, y = frame[predicted], frame[side]
    sums = pd.DataFrame({"xy": x * y, "xx": x * x, "yy": y * y}).groupby(level="season").sum().to_numpy()
    draws = np.random.default_rng(42).integers(len(sums), size=(2000, len(sums)))
    xy, xx, yy = np.vstack([sums.sum(axis=0), sums[draws].sum(axis=1)]).T
    return xy * np.abs(xy) / (xx * yy)


def roster_report(baseline, candidate):
    if not baseline.index.equals(candidate.index):
        raise ValueError("Equipos distintos en el contraste de plantillas")
    for side, predicted in [("team_attack", "prior_off"), ("team_defense", "prior_def")]:
        old, new = partial_r2(baseline, predicted, side), partial_r2(candidate, predicted, side)
        print(
            side,
            len(candidate),
            "R²",
            old[0],
            new[0],
            "Δ",
            new[0] - old[0],
            np.quantile((new - old)[1:], [0.025, 0.975]),
        )


def paired_changes(reference, baseline, candidate):
    """Cambio relativo del ECM y cambio en primeros puestos, emparejados por temporada."""
    a, b, c = (x.set_index(KEY).sort_index() for x in (reference, baseline, candidate))
    if not a.index.is_unique or not a.index.equals(b.index) or not a.index.equals(c.index):
        raise ValueError("Jugadores distintos entre las variantes")
    eligible = a.possessions.ge(250)
    scores = (
        pd.DataFrame(
            {
                "before": (b.impact - a.impact).pow(2).where(eligible, 0),
                "after": (c.impact - a.impact).pow(2).where(eligible, 0),
                "leaders": (c.series_rank.eq(1).astype(int) - b.series_rank.eq(1).astype(int)).where(
                    a.series_rank.eq(1), 0
                ),
            }
        )
        .groupby(a.season)
        .sum()
        .to_numpy()
    )
    idx = np.random.default_rng(42).integers(len(scores), size=(2000, len(scores)))
    before, after, leaders = np.vstack([scores.sum(axis=0), scores[idx].sum(axis=1)]).T

    def interval(x):
        return np.r_[x[0], np.quantile(x[1:], [0.025, 0.975])].round(3).tolist()

    return {"mse_change_pct": interval(100 * (after / before - 1)), "leader_change": interval(leaders)}


def masked_possessions(pace, box, historical, start, end):
    """Respeta la disponibilidad de posesiones de la misma serie que presta los campos."""
    groups, series, sample = _draw_profiles(pace, historical, start, end)
    masks = groups.box_complete.first().to_numpy()
    selected = np.asarray(series)[masks[sample]]
    out = pd.concat([pace[~pace.series_id.isin(selected)], box[box.series_id.isin(selected)]], ignore_index=True)
    teams = out.drop_duplicates(source.TEAM).groupby("season")
    out["base"] = out.season.map(100 * teams.points.sum() / teams.own_poss.sum())
    return out


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        data = source.load(con)
        scale = history.possession_scale(con, data.stints)
        historical = history.aggregate(con, data.teams, box_scale=scale)
        pace = history.aggregate(con, data.teams, source.YEARS)
        box = history.aggregate(con, data.teams, source.YEARS, box_scale=scale)
        incomplete = history.aggregate(con, data.teams, source.YEARS, hide_minutes=0.15)
        teams, minutes = history.team_inputs(con)
        reg = series_signal.enhanced_regular(con, data.prior)
    print("Escala de posesiones", scale)
    agg = source.aggregate(source.game_inputs(data), data.teams)
    full = model.score(model.components(agg, model.box_inputs(data.regular, agg), data.prior))
    reference = model.comparison_metrics(full, data.series)
    ratings = [history.season_priors(reg, data.prior, enhanced=b, years=(1963, 1996)) for b in (False, True)]
    for start, end in [(1963, 1973), (1974, 1996)]:
        print("Cambios de plantilla", start, end)
        roster_report(*(roster_changes(teams, minutes, p, start, end) for p in ratings))
    for start, end in [(1984, 1996), (1974, 1983), (1963, 1973)]:
        variants = [("base", pace, False)]
        if start >= 1974:
            masked = masked_possessions(pace, box, historical, start, end)
            variants += [
                ("box completo", box, False),
                ("solo box disponible", masked, False),
                ("solo señal", pace, True),
                ("señal + box completo", box, True),
                ("v2", masked, True),
            ]
        else:
            variants += [("v2 equipo y minutos", pace, True), ("v2 minutos ocultos", incomplete, True)]
        for label, frame, enhanced in variants:
            x = emulate(frame, reg, data.prior, historical, start, end, enhanced=enhanced)
            result = model.comparison_metrics(model.historical_score(x), data.series)
            if label == "base":
                baseline = result
            print(start, label, compare(reference, result), paired_changes(reference, baseline, result), flush=True)


if __name__ == "__main__":
    run()
