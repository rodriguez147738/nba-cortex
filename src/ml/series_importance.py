"""T-22/T-61. Generar en una copia con python -m src.ml.series_importance --output-dir RUTA."""

import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml import series_data, series_history, series_signal
from src.ml.schemas import (
    HISTORICAL_STATS,
    HISTORY_VERSION,
    PLAYER_SERIES,
    SERIES,
    SERIES_ERRORS,
    SERIES_METHOD,
    SERIES_VERSION,
    TITLE_RUNS,
    series_method,
)
from src.ml.series_data import STATS, TEAM, YEARS

OUTPUT = paths.DATA_DIR / "ml" / "series_importance"
FALLBACK = np.array([-1.0, -0.5])
KEY = ["season", "player_id"]
SID = "series_id"
ERROR = 1.9
BOX_VARIANCE = 2153
OPPONENT_DEFENSE_WEIGHT = 0.166
OPPONENT_OFFENSE_WEIGHT = 0.041


def box_coefficients(regular, year):
    """Primer bloque común en 1997–2001. Desde 2002 solo se usan cierres anteriores."""
    train = regular[regular.season.between(1997, max(2001, year - 1)) & regular.mp.ge(500)]
    train = train.dropna(subset=[*STATS, "net", "obpm", "dbpm"])
    w = np.sqrt(train.mp.to_numpy())[:, None]
    x = np.column_stack([np.ones(len(train)), train[STATS], train.net])
    return np.linalg.lstsq(x * w, train[["obpm", "dbpm"]].to_numpy() * w, rcond=None)[0]


def box_value(beta, stats, net):
    x = np.column_stack([np.ones(len(net)), stats, net])
    return np.clip(x @ beta, [-15, -10], [20, 12])


def box_inputs(regular, participants, *, legacy=False):
    """Se mantienen los ajustes históricos. R usa el contexto del equipo de la serie."""
    models = {year: box_coefficients(regular, year) for year in regular.season.unique()}
    keys = [*KEY, "team_abbr"]
    roster = participants[[*keys, "regular_net"]].drop_duplicates().merge(regular, on=KEY, validate="m:1")
    previous = []
    for year, frame in roster.groupby("season"):
        score = box_value(models[year], frame[STATS].fillna(0), frame.net if legacy else frame.regular_net)
        weight = (frame.mp / (frame.mp + 200)).to_numpy()[:, None]
        r = weight * score + (1 - weight) * FALLBACK
        previous.append(
            frame[[*keys, "pos", "experience"]].assign(
                regular_minutes=frame.mp, regular_off=r[:, 0], regular_def=r[:, 1]
            )
        )
    return models, pd.concat(previous, ignore_index=True)


def opponent_adjustments(frame):
    """Fuerza de la rotación contraria con P sin atenuar, también para el contraste v1."""
    w = frame.possessions
    totals = frame.assign(o=frame.off_corrected * w, d=frame.def_b * w).groupby(TEAM)[["o", "d", "possessions"]].sum()
    rivals = totals.reindex(pd.MultiIndex.from_frame(frame[[SID, "opponent"]]))
    scale = 5 / rivals.possessions
    return (OPPONENT_DEFENSE_WEIGHT * rivals.d * scale).to_numpy(), (
        OPPONENT_OFFENSE_WEIGHT * rivals.o * scale
    ).to_numpy()


def changes(frame, *, adjust_rival=False):
    out = frame.copy()
    weights = out.possessions
    total = weights.groupby(out.season).transform("sum")
    bonuses = opponent_adjustments(out) if adjust_rival else (0, 0)
    for role, bonus in zip(("off", "def"), bonuses, strict=True):
        raw = out[f"series_{role}"] - out[f"regular_{role}"] + bonus
        out[f"raw_{role}"] = raw
        out[f"change_{role}"] = raw - (raw * weights).groupby(out.season).transform("sum") / total
    out["change"] = out.change_off + out.change_def
    return out


def deviation_fit(frame):
    sample = frame[frame.possessions >= 60]
    x = np.column_stack([np.ones(len(sample)), 1 / sample.possessions])
    return np.linalg.lstsq(x, sample.change.to_numpy() ** 2, rcond=None)[0]


def components(aggregated, box, prior, *, legacy=False):
    models, regular = box
    frames = []
    for year, g in aggregated.groupby("season"):
        rates = 100 * g[STATS].to_numpy() / g.possessions.clip(lower=1).to_numpy()[:, None]
        s = box_value(models[year], rates, g.series_net)
        frames.append(g.assign(series_off=s[:, 0], series_def=s[:, 1]))
    f = pd.concat(frames, ignore_index=True).merge(regular, on=[*KEY, "team_abbr"], how="left", validate="m:1")
    f["regular_minutes"] = f.regular_minutes.fillna(0.0)
    f = f.merge(
        prior[[*KEY, "off_corrected", "off_rapm", "def_rapm", "def_a", "def_b"]], on=KEY, how="left", validate="m:1"
    )
    f["missing_prior"] = f.off_corrected.isna()
    for off, defense in [("off_corrected", "def_b"), ("regular_off", "regular_def"), ("off_rapm", "def_rapm")]:
        f[off] = f[off].fillna(FALLBACK[0])
        f[defense] = f[defense].fillna(FALLBACK[1])
    f["def_a"] = f.def_a.fillna(FALLBACK[1])
    f["position"] = f.pos.fillna(f.playoff_pos).str.split("-").str[0]
    # Gold cuenta la campaña en curso como 1. En su ausencia contamos regulares anteriores.
    f["experience"] = (f.experience - 1).fillna(f.previous_seasons).astype(int)
    return changes(f, adjust_rival=not legacy)


def adjustments(f, offense, defense):
    """La mitad del residuo corresponde al ataque y la otra mitad a la defensa rival."""
    grouped = f.assign(o=offense * f.possessions, d=defense * f.possessions).groupby(TEAM)
    totals = grouped[["o", "d", "possessions"]].sum()
    means = 5 * totals[["o", "d"]].div(totals.possessions, axis=0)
    teams = grouped[["opponent", "rating", "base"]].first()
    opponent = pd.MultiIndex.from_arrays([teams.index.get_level_values(SID), teams.opponent])
    missing = teams.rating - teams.base - means.o + means.d.reindex(opponent).to_numpy()
    own = pd.MultiIndex.from_frame(f[TEAM])
    rival = pd.MultiIndex.from_frame(f[[SID, "opponent"]])
    return missing.reindex(own).to_numpy() / 10, -missing.reindex(rival).to_numpy() / 10


def estimate(frame, *, prior="B", young=True, error=ERROR):
    f = frame.copy()
    f["prior_off"] = f.off_rapm if prior == "v1" else f.off_corrected
    f["prior_def"] = f[{"v1": "def_rapm", "A": "def_a", "B": "def_b"}[prior]]
    f["prior"] = f.prior_off + f.prior_def
    f["low_reliability"] = f.experience.le(1) | f.missing_prior
    offense = f.prior_off + f.change_off
    defense = f.prior_def + f.change_def
    if young:
        defense = defense - 0.5 * (f.prior_def - f.regular_def).where(f.experience.le(1), 0)
    f["adjustment_off"], f["adjustment_def"] = adjustments(f, offense, defense)
    f["impact_off"] = offense + f.adjustment_off
    f["impact_def"] = defense + f.adjustment_def
    f["impact"] = f.impact_off + f.impact_def
    f["contribution"] = (f.impact + 2) * f.possessions / 100
    variance = error**2 + BOX_VARIANCE / (2 * f.regular_minutes).clip(lower=100)
    f["impact_margin95"] = 1.96 * np.sqrt(variance)
    f["level_margin95"] = 1.96 * np.sqrt(variance + BOX_VARIANCE / f.possessions.clip(lower=1))
    f["margin95"] = f.impact_margin95 * f.possessions / 100
    f["contribution_level_margin95"] = f.level_margin95 * f.possessions / 100
    return f


def tied(a, b, margin_a, margin_b):
    return np.abs(a - b) < np.hypot(margin_a, margin_b)


def rank_players(f):
    f = f.sort_values([SID, "nba_person_id"]).copy()
    for name, keys in [("series_rank", [SID]), ("team_rank", TEAM), ("position_rank", [SID, "position"])]:
        f[name] = f.groupby(keys).contribution.rank(method="min", ascending=False).astype(int)
    leaders = f.loc[f.series_rank == 1].drop_duplicates(SID).set_index(SID)
    f["tied_first"] = tied(
        f.contribution, f.series_id.map(leaders.contribution), f.margin95, f.series_id.map(leaders.margin95)
    )
    f["v1_rank"] = f.groupby(SID).v1_contribution.rank(method="min", ascending=False).astype("Int64")
    return f.sort_values([SID, "series_rank", "nba_person_id"]).reset_index(drop=True)


def score(frame, *, young=True):
    f = estimate(frame, young=young)
    constant, slope = deviation_fit(f)
    f["vs_expected"] = f.change / np.sqrt(constant + slope / f.possessions.replace(0, np.nan))
    old = estimate(frame, prior="v1", young=young)
    f["v1_contribution"] = old.contribution
    f["v1_before_adjustment"] = old.contribution - (old.adjustment_off + old.adjustment_def) * old.possessions / 100
    return rank_players(f)


def historical_score(frame):
    """Cada época tiene su propia dispersión. Los campos exclusivos de RAPM quedan nulos."""
    f = changes(frame, adjust_rival=True)
    results = []
    for method, group in f.groupby(f.season.map(series_method)):
        scores = estimate(group, error=SERIES_ERRORS[method])
        constant, slope = deviation_fit(group)
        scores["vs_expected"] = scores.change / np.sqrt(constant + slope / scores.possessions)
        scores["low_reliability"] |= scores.minutes_estimated | scores.season.lt(1974)
        results.append(scores.assign(method=method, v1_contribution=np.nan))
    return rank_players(pd.concat(results, ignore_index=True))


def pre_series_difficulty(series, teams, side, rival):
    """Contexto conocido antes de J1, entre 0 y 1 para cada lado."""
    league = teams.set_index(["season", "team_abbr"])
    by_year = league.groupby(level="season")
    percentiles = (
        by_year[["srs", "win_pct"]].rank(method="average").sub(1).div(by_year.srs.transform("size") - 1, axis=0)
    )
    opponents = pd.MultiIndex.from_frame(series[["season", rival]])
    strength = percentiles.mean(axis=1, skipna=False).reindex(opponents).to_numpy()
    road = series[side].ne(series.first_home).astype(float).mask(series.season.eq(2020), 0.5)
    return (4 * strength + road) / 5


def observed_difficulty(series):
    """Coste retrospectivo para el ganador. Un 3-2 y un 4-3 agotan el formato."""
    resistance = series.loser_wins / (series.winner_wins - 1)
    close = series.close_games / series.games
    return 1 + 0.50 * resistance + 0.25 * close + 0.25 * series.winner_pre_difficulty


def series_table(series, teams):
    table = series.copy()
    ranked = table.season.between(1963, YEARS[1])
    table["coverage"] = np.select(
        [table.games_with_box == 0, table.games_with_box == table.games], ["none", "full"], "partial"
    )
    table["method"] = table.season.map(series_method)
    table["winner_pre_difficulty"] = pre_series_difficulty(table[ranked], teams, "winner_abbr", "loser_abbr")
    table["loser_pre_difficulty"] = pre_series_difficulty(table[ranked], teams, "loser_abbr", "winner_abbr")
    table["series_difficulty"] = observed_difficulty(table[ranked])
    finals = table.round_num.eq(table.groupby("season").round_num.transform("max"))
    champions = table.loc[ranked & finals].set_index("season").winner_abbr
    path = table.loc[table.winner_abbr.eq(table.season.map(champions))]
    table["title_weight"] = path.series_difficulty / path.groupby("season").series_difficulty.transform("mean")
    table["model_version"] = np.where(table.season.ge(1997), SERIES_VERSION, HISTORY_VERSION)
    return SERIES.validate(table[list(SERIES.columns)])


def title_runs(players, series):
    weights = series.loc[series.title_weight.notna(), [SID, "winner_abbr", "title_weight"]].copy()
    # Las exenciones del equipo no cuentan. Una ausencia individual sí cuenta.
    weights["rounds"] = series.loc[weights.index].groupby("season").title_weight.transform("size")
    weights["share"] = weights.title_weight / weights["rounds"]
    wins = players.merge(weights.rename(columns={"winner_abbr": "team_abbr"}), on=TEAM, validate="m:1")
    wins["weighted"] = wins.contribution_per100_team * wins.share
    wins["unweighted"] = wins.contribution_per100_team / wins["rounds"]
    runs = wins.groupby(["season", "team_abbr", "nba_person_id", "player_id"], as_index=False).agg(
        weighted_importance=("weighted", "sum"),
        unweighted_per100_team=("unweighted", "sum"),
        simple_importance=("contribution", "sum"),
        series_with_data=(SID, "size"),
    )
    for metric, rank in [("weighted_importance", "rank"), ("simple_importance", "simple_rank")]:
        runs[rank] = runs.groupby("season")[metric].rank(ascending=False, method="min")
    runs["model_version"] = np.where(runs.season.ge(1997), SERIES_VERSION, HISTORY_VERSION)
    runs["method"] = runs.season.map(series_method)
    return TITLE_RUNS.validate(runs.sort_values(["season", "rank", "nba_person_id"])[list(TITLE_RUNS.columns)])


def comparison_metrics(players, series):
    games = players.series_id.map(series.set_index(SID).games)
    return players.assign(
        series_games=games,
        contribution_per_game=players.contribution / games,
        margin95_per_game=players.margin95 / games,
        level_margin95_per_game=players.contribution_level_margin95 / games,
        contribution_per100_team=100 * players.contribution / players.team_possessions,
        margin95_per100_team=100 * players.margin95 / players.team_possessions,
        level_margin95_per100_team=100 * players.contribution_level_margin95 / players.team_possessions,
    )


def tables(players, series, teams, historical=None):
    players = players.assign(method=SERIES_METHOD, minutes_estimated=False, box_fields=",".join(STATS))
    if historical is None:
        series = series[series.season.between(*YEARS)]
    else:
        players = pd.concat([historical, players], ignore_index=True)
    meta = series_table(series, teams)
    if set(players.series_id) != set(meta.loc[meta.method.ne("stats-only"), SID]):
        raise ValueError("Cobertura incompleta de las series valoradas")
    published = comparison_metrics(players, meta).assign(
        model_version=np.where(players.season.ge(1997), SERIES_VERSION, HISTORY_VERSION)
    )
    published = PLAYER_SERIES.validate(published[list(PLAYER_SERIES.columns)])
    return {"series": meta, "player_series": published, "title_runs": title_runs(published, meta)}


def run(output_dir=OUTPUT):
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        data = series_data.load(con)
        scale = series_history.possession_scale(con, data.stints)
        history = series_history.aggregate(con, data.teams, box_scale=scale)
        regular = series_signal.enhanced_regular(con, data.prior)
        stats = HISTORICAL_STATS.validate(series_history.descriptive(con))
    games = series_data.game_inputs(data)
    agg = series_data.aggregate(games, data.teams)
    frame = components(agg, box_inputs(data.regular, agg), data.prior)
    historical = historical_score(series_history.components(history, regular, data.prior, enhanced=True))
    results = tables(score(frame), data.series, data.teams, historical)
    results["historical_stats"] = stats
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, table in results.items():
        table.to_parquet(output_dir / f"{name}.parquet", index=False)
        print(f"{name}: {len(table):,}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    run(parser.parse_args().output_dir)
