"""Contratos de los ficheros Parquet de ML."""

import pandera.pandas as pa

MODEL_VERSION = "game-logit-v4"
NO_HISTORY = "neutral-sin-historia"

GAME_PREDICTIONS = pa.DataFrameSchema(
    {
        "game_id": pa.Column(str, pa.Check.str_length(min_value=1), unique=True),
        "season": pa.Column(int, pa.Check.ge(1947)),
        "season_type": pa.Column(str, pa.Check.isin(["regular", "play_in", "playoffs"])),
        "home_franchise_id": pa.Column(int),
        "away_franchise_id": pa.Column(int),
        "p_home_win": pa.Column(float, pa.Check.in_range(0, 1)),
        "model_version": pa.Column(str, pa.Check.isin([MODEL_VERSION, NO_HISTORY])),
    },
    checks=[
        pa.Check(lambda df: df.home_franchise_id != df.away_franchise_id),
        pa.Check(lambda df: df.model_version.ne(NO_HISTORY) | df.p_home_win.eq(0.5)),
        pa.Check(lambda df: df.season.eq(1947) == df.model_version.eq(NO_HISTORY)),
    ],
    strict=True,
    ordered=True,
)

SIM_VERSION = "playoff-sim-v2+" + MODEL_VERSION


def _probability(nullable=False):
    return pa.Column(float, pa.Check.in_range(0, 1), nullable=nullable)


PLAYOFF_ODDS = pa.DataFrameSchema(
    {
        "season": pa.Column(int, pa.Check.ge(1948)),
        "scenario_id": pa.Column(str, pa.Check.eq("base")),
        "mode": pa.Column(str, pa.Check.isin(["start", "from_game"])),
        "from_game_id": pa.Column(str, pa.Check.str_length(min_value=1), nullable=True),
        "team_abbr": pa.Column(str, pa.Check.str_length(min_value=1)),
        "p_round1": _probability(),
        "p_round2": _probability(nullable=True),
        "p_conf_finals": _probability(nullable=True),
        "p_finals": _probability(),
        "p_champion": _probability(),
        "n_sims": pa.Column(int, pa.Check.eq(10_000)),
        "model_version": pa.Column(str, pa.Check.eq(SIM_VERSION)),
    },
    checks=[
        pa.Check(lambda df: df["mode"].eq("from_game") == df.from_game_id.notna()),
        pa.Check(lambda df: df.p_champion <= df.p_finals),
        pa.Check(lambda df: df.p_finals <= df.p_conf_finals.fillna(df.p_round1)),
        pa.Check(lambda df: df.p_conf_finals.fillna(0) <= df.p_round1),
        pa.Check(lambda df: df.p_round2.isna() | df.p_round2.eq(df.p_conf_finals)),
        pa.Check(lambda df: df.season.lt(1984) | df.p_round2.notna()),
        pa.Check(lambda df: df.groupby(["season", "from_game_id"], dropna=False).p_champion.sum().sub(1).abs() < 1e-9),
    ],
    unique=["season", "scenario_id", "mode", "from_game_id", "team_abbr"],
    strict=True,
    ordered=True,
)

RAPM_VERSION = "rapm-ridge-v1.1"
# Filtro de presentación fijado antes de comparar los rankings de las temporadas.
RAPM_RANKING_SHARE = 0.60


def _rapm_schema(columns, unique, checks=None):
    return pa.DataFrameSchema(
        {**columns, "model_version": pa.Column(str, pa.Check.eq(RAPM_VERSION))},
        checks=checks, strict=True, ordered=True, unique=unique,
    )


def _centered(frame, role):
    products = frame[f"{role}_rapm"] * frame[f"{role}_poss"]
    return products.groupby(frame.season).sum().abs().lt(1e-6).all()


RAPM = _rapm_schema(
    {
        "season": pa.Column(int, pa.Check.in_range(1997, 2026)),
        "season_type": pa.Column(str, pa.Check.eq("regular")),
        "player_id": pa.Column(str, pa.Check.str_length(min_value=1)),
        "off_rapm": pa.Column(float),
        "def_rapm": pa.Column(float),
        "rapm": pa.Column(float),
        "off_poss": pa.Column(int, pa.Check.ge(0)),
        "def_poss": pa.Column(int, pa.Check.ge(0)),
        "estimator_variability": pa.Column(float, pa.Check.ge(0)),
        "rapm_posterior_sd": pa.Column(float, pa.Check.ge(0)),
        "alpha": pa.Column(int, pa.Check.gt(0)),
        "team_poss": pa.Column(float, pa.Check.gt(0)),
        "ranking_eligible": pa.Column(bool),
    },
    ["season", "player_id"],
    [
        pa.Check(lambda df: (df.off_rapm + df.def_rapm - df.rapm).abs().lt(1e-9)),
        pa.Check(lambda df: df.alpha.nunique() == 1 and df.groupby("season").team_poss.nunique().eq(1).all()),
        pa.Check(lambda df: df.ranking_eligible == ((df.off_poss + df.def_poss) / 2 >= RAPM_RANKING_SHARE * df.team_poss)),
        pa.Check(lambda df: _centered(df, "off") and _centered(df, "def")),
    ],
)

RAPM_VALIDATION = _rapm_schema(
    {
        "season": pa.Column(int, pa.Check.in_range(1997, 2026)),
        "model": pa.Column(str, pa.Check.isin(["base", "teams", "rapm"])),
        "alpha": pa.Column(int, pa.Check.ge(0)),
        "sse": pa.Column(float, pa.Check.ge(0)),
        "margin_sse": pa.Column(float, pa.Check.ge(0)),
        "poss": pa.Column(float, pa.Check.gt(0)),
        "games": pa.Column(int, pa.Check.gt(0)),
        "excluded": pa.Column(int, pa.Check.ge(0)),
        "scoring_excluded": pa.Column(int, pa.Check.ge(0)),
        "lost_points": pa.Column(int, pa.Check.ge(0)),
        "raw_mean": pa.Column(float, nullable=True),
        "spread": pa.Column(float, pa.Check.ge(0), nullable=True),
    },
    ["season", "model", "alpha"],
)

RAPM_STABILITY = _rapm_schema(
    {
        "minimum": pa.Column(int, pa.Check.ge(0), unique=True),
        "n": pa.Column(int, pa.Check.gt(0)),
        "both": pa.Column(float, pa.Check.gt(0)),
        "correlation": pa.Column(float, pa.Check.in_range(-1, 1)),
        "sd": pa.Column(float, pa.Check.ge(0)),
    },
    ["minimum"],
)


INFORMED_VERSION = "rapm-informed-v1"


def _informed_centered(frame):
    return all(_centered(rows, role) for _, rows in frame.groupby("model") for role in ("off", "def"))


INFORMED = pa.DataFrameSchema(
    {
        "season": pa.Column(int, pa.Check.in_range(1997, 2026)),
        "season_type": pa.Column(str, pa.Check.eq("regular")),
        "model": pa.Column(str, pa.Check.isin(["closing", "previous", "historical"])),
        "player_id": pa.Column(str),
        "off_rapm": pa.Column(float),
        "def_rapm": pa.Column(float),
        "rapm": pa.Column(float),
        "off_poss": pa.Column(int, pa.Check.ge(0)),
        "def_poss": pa.Column(int, pa.Check.ge(0)),
        "rapm_posterior_sd": pa.Column(float, pa.Check.gt(0)),
        "alpha": pa.Column(int, pa.Check.gt(0)),
        "model_version": pa.Column(str, pa.Check.eq(INFORMED_VERSION)),
    },
    checks=[
        pa.Check(lambda d: (d.off_rapm + d.def_rapm - d.rapm).abs().lt(1e-9)),
        pa.Check(_informed_centered),
        pa.Check(lambda d: d.groupby(["season", "model"]).alpha.nunique().eq(1).all()),
        pa.Check(lambda d: d.model.ne("previous") | d.season.gt(1997)),
    ],
    unique=["season", "model", "player_id"], strict=True, ordered=True,
)

INFORMED_METRICS = pa.DataFrameSchema(
    {
        "season": pa.Column(int, pa.Check.in_range(1997, 2026)),
        "target": pa.Column(str, pa.Check.isin(["regular_cv", "playoffs", "next_regular"])),
        "model": pa.Column(str, pa.Check.isin(["base", "pure", "bpm", "blend", "previous", "closing"])),
        "sse": pa.Column(float, pa.Check.ge(0)),
        "margin_sse": pa.Column(float, pa.Check.ge(0)),
        "games": pa.Column(int, pa.Check.gt(0)),
        "poss": pa.Column(float, pa.Check.gt(0)),
        "model_version": pa.Column(str, pa.Check.eq(INFORMED_VERSION)),
    },
    checks=[
        pa.Check(lambda d: d.target.ne("regular_cv") | d.model.isin(["base", "pure", "previous"])),
        pa.Check(lambda d: d.target.ne("next_regular") | d.season.lt(2026)),
        pa.Check(lambda d: d.model.ne("previous") | d.season.gt(1997)),
    ],
    unique=["season", "target", "model"], strict=True, ordered=True,
)

COMBINED_VERSION = "rapm-combined-v1"
COMBINED_ALPHA = 7000
COMBINED_RANKING_SHARE = 0.45

COMBINED = pa.DataFrameSchema(
    {
        "season": pa.Column(int, pa.Check.in_range(1997, 2026)),
        "season_type": pa.Column(str, pa.Check.eq("regular")),
        "player_id": pa.Column(str, pa.Check.str_length(min_value=1)),
        "off_prior": pa.Column(float),
        "def_prior": pa.Column(float),
        "has_previous_rapm": pa.Column(bool),
        "off_rapm": pa.Column(float),
        "def_rapm": pa.Column(float),
        "rapm": pa.Column(float),
        "rapm_posterior_sd": pa.Column(float, pa.Check.gt(0)),
        "alpha": pa.Column(int, pa.Check.eq(COMBINED_ALPHA)),
        "off_poss": pa.Column(int, pa.Check.ge(0)),
        "def_poss": pa.Column(int, pa.Check.ge(0)),
        "team_poss": pa.Column(float, pa.Check.gt(0)),
        "ranking_eligible": pa.Column(bool),
        "model_version": pa.Column(str, pa.Check.eq(COMBINED_VERSION)),
    },
    checks=[
        pa.Check(lambda d: d.season.ne(1997) | ~d.has_previous_rapm),
        pa.Check(lambda d: (d.off_rapm + d.def_rapm - d.rapm).abs().lt(1e-9)),
        pa.Check(lambda d: _centered(d, "off") and _centered(d, "def")),
        pa.Check(lambda d: d.groupby("season").team_poss.nunique().eq(1).all()),
        pa.Check(lambda d: d.ranking_eligible == ((d.off_poss + d.def_poss) / 2 >= COMBINED_RANKING_SHARE * d.team_poss)),
    ],
    unique=["season", "player_id"], strict=True, ordered=True,
)

COMBINED_METRICS = pa.DataFrameSchema(
    {
        "season": pa.Column(int, pa.Check.in_range(1998, 2026)),
        "target": pa.Column(str, pa.Check.isin(["playoffs", "next_regular"])),
        "model": pa.Column(str, pa.Check.isin(["pure", "blend", "previous", "closing", "combined"])),
        "sse": pa.Column(float, pa.Check.ge(0)),
        "within_sse": pa.Column(float, pa.Check.ge(0)),
        "margin_sse": pa.Column(float, pa.Check.ge(0)),
        "poss": pa.Column(float, pa.Check.gt(0)),
        "games": pa.Column(int, pa.Check.gt(0)),
        "model_version": pa.Column(str, pa.Check.eq(COMBINED_VERSION)),
    },
    checks=[
        pa.Check(lambda d: d.target.ne("next_regular") | d.season.lt(2026)),
        pa.Check(lambda d: d.groupby(["season", "target"]).model.nunique().eq(5).all()),
        pa.Check(lambda d: d.groupby(["season", "target"])[["games", "poss"]].nunique().eq(1).all().all()),
    ],
    unique=["season", "target", "model"], strict=True, ordered=True,
)


DEFENSE_VERSION = "rapm-defense-v2"

DEFENSE = pa.DataFrameSchema(
    {
        "season": pa.Column(int, pa.Check.in_range(1997, 2026)),
        "season_type": pa.Column(str, pa.Check.eq("regular")),
        "player_id": pa.Column(str, pa.Check.str_length(min_value=1)),
        "off_rapm": pa.Column(float),
        "def_rapm": pa.Column(float),
        "def_a": pa.Column(float),
        "def_b": pa.Column(float),
        "off_corrected": pa.Column(float),
        "off_poss": pa.Column(int, pa.Check.ge(0)),
        "def_poss": pa.Column(int, pa.Check.ge(0)),
        "team_poss": pa.Column(float, pa.Check.gt(0)),
        "ranking_eligible": pa.Column(bool),
        "model_version": pa.Column(str, pa.Check.eq(DEFENSE_VERSION)),
    },
    checks=[
        pa.Check(lambda d: _centered(d, "off") and _centered(d, "def")),
        pa.Check(lambda d: _centered(d.assign(def_rapm=d.def_a), "def")),
        pa.Check(lambda d: _centered(d.assign(def_rapm=d.def_b), "def")),
        pa.Check(lambda d: _centered(d.assign(off_rapm=d.off_corrected), "off")),
        pa.Check(lambda d: d.groupby("season").team_poss.nunique().eq(1).all()),
        pa.Check(lambda d: d.ranking_eligible == ((d.off_poss + d.def_poss) / 2 >= COMBINED_RANKING_SHARE * d.team_poss)),
    ],
    unique=["season", "player_id"], strict=True, ordered=True,
)

SERIES_VERSION = "series-impact-v3"
HISTORY_VERSION = "series-history-v1"
SERIES_METHOD = "rapm-box"
# Mínimos empíricos en líderes estimados, redondeados hacia arriba a una décima.
# Recalcular con python -m src.ml.series_history_validation al cambiar el método.
SERIES_ERRORS = {"basic-box": 3.3, "partial-bpm": 2.5, "full-bpm": 2.3, SERIES_METHOD: 1.9}


def series_method(year):
    if year < 1963:
        return "stats-only"
    if year < 1974:
        return "basic-box"
    if year < 1984:
        return "partial-bpm"
    return "full-bpm" if year < 1997 else SERIES_METHOD


def _series_evidence(d):
    expected = d.season.ge(1997).map({True: SERIES_VERSION, False: HISTORY_VERSION})
    return d.method.eq(d.season.map(series_method)) & d.model_version.eq(expected)


HISTORICAL_STATS = pa.DataFrameSchema(
    {
        "series_id": pa.Column(str),
        "season": pa.Column(int, pa.Check.in_range(1947, 1962)),
        "team_abbr": pa.Column(str),
        "player_id": pa.Column(str),
        "nba_person_id": pa.Column(int, pa.Check.gt(0)),
        "games": pa.Column(int, pa.Check.ge(1)),
        "pts": pa.Column(int, pa.Check.ge(0)),
        **{c: pa.Column(float, pa.Check.ge(0), nullable=True) for c in ("minutes", "trb", "ast")},
    },
    unique=["series_id", "nba_person_id"],
    strict=True,
    coerce=True,
)


def _series_keys():
    return {
        "season": pa.Column(int, pa.Check.in_range(1963, 2026)),
        "nba_person_id": pa.Column(int, pa.Check.gt(0)),
        "player_id": pa.Column(str, pa.Check.str_length(min_value=1)),
        "team_abbr": pa.Column(str, pa.Check.str_length(min_value=1)),
    }


def _series_intervals(d):
    variance = d.method.map(SERIES_ERRORS) ** 2 + 2153 / (2 * d.regular_minutes).clip(lower=100)
    observed = 1.96 * variance.pow(0.5)
    level = 1.96 * (variance + 2153 / d.possessions.clip(lower=1)).pow(0.5)
    return (
        (d.impact_margin95 - observed).abs().lt(1e-9)
        & (d.level_margin95 - level).abs().lt(1e-9)
        & (d.margin95 - observed * d.possessions / 100).abs().lt(1e-9)
        & (d.contribution_level_margin95 - level * d.possessions / 100).abs().lt(1e-9)
        & (d.margin95_per100_team - observed * d.possessions / d.team_possessions).abs().lt(1e-9)
        & (d.level_margin95_per100_team - level * d.possessions / d.team_possessions).abs().lt(1e-9)
        & (d.level_margin95_per_game * d.series_games - d.contribution_level_margin95).abs().lt(1e-9)
    )


PLAYER_SERIES = pa.DataFrameSchema(
    {
        "series_id": pa.Column(str),
        **_series_keys(),
        "position": pa.Column(str, pa.Check.isin(["PG", "SG", "SF", "PF", "C", "F", "G"])),
        "experience": pa.Column(int, pa.Check.ge(0)),
        "games": pa.Column(int, pa.Check.in_range(1, 7)),
        "series_games": pa.Column(int, pa.Check.in_range(2, 7)),
        "minutes_estimated": pa.Column(bool),
        "box_fields": pa.Column(str, pa.Check.str_length(min_value=1)),
        "regular_minutes": pa.Column(float, pa.Check.ge(0)),
        "team_possessions": pa.Column(float, pa.Check.gt(0)),
        "minutes": pa.Column(float, pa.Check.gt(0)),
        "possessions": pa.Column(float, pa.Check.ge(0)),
        **{
            f"{stage}_{side}": pa.Column(float)
            for stage in ("prior", "regular", "series", "change", "adjustment", "impact")
            for side in ("off", "def")
        },
        **{c: pa.Column(float) for c in ("prior", "change", "impact", "contribution")},
        "v1_contribution": pa.Column(float, nullable=True),
        "margin95": pa.Column(float, pa.Check.ge(0)),
        "contribution_per_game": pa.Column(float),
        "margin95_per_game": pa.Column(float, pa.Check.ge(0)),
        "impact_margin95": pa.Column(float, pa.Check.gt(0)),
        "level_margin95": pa.Column(float, pa.Check.gt(0)),
        "contribution_level_margin95": pa.Column(float, pa.Check.ge(0)),
        "level_margin95_per_game": pa.Column(float, pa.Check.ge(0)),
        "contribution_per100_team": pa.Column(float),
        "margin95_per100_team": pa.Column(float, pa.Check.ge(0)),
        "level_margin95_per100_team": pa.Column(float, pa.Check.ge(0)),
        "vs_expected": pa.Column(float, nullable=True),
        "plus_minus": pa.Column(float, nullable=True),
        "on_off": pa.Column(float, nullable=True),
        **{c: pa.Column(int, pa.Check.ge(1)) for c in ("series_rank", "team_rank", "position_rank")},
        "v1_rank": pa.Column("Int64", pa.Check.ge(1), nullable=True),
        "tied_first": pa.Column(bool),
        "low_reliability": pa.Column(bool),
        "missing_prior": pa.Column(bool),
        "method": pa.Column(str, pa.Check.isin(list(SERIES_ERRORS))),
        "model_version": pa.Column(str),
    },
    checks=[
        pa.Check(_series_evidence),
        pa.Check(lambda d: (d.prior_off + d.prior_def - d.prior).abs().lt(1e-9)),
        pa.Check(lambda d: (d.change_off + d.change_def - d.change).abs().lt(1e-9)),
        pa.Check(lambda d: (d.impact_off + d.impact_def - d.impact).abs().lt(1e-9)),
        pa.Check(lambda d: d.v1_rank.isna() == d.season.lt(1997)),
        pa.Check(lambda d: d.v1_contribution.isna() == d.season.lt(1997)),
        pa.Check(lambda d: d.loc[d.season.lt(1997), ["plus_minus", "on_off"]].isna().all().all()),
        pa.Check(lambda d: ((d.impact + 2) * d.possessions / 100 - d.contribution).abs().lt(1e-9)),
        pa.Check(_series_intervals),
        pa.Check(lambda d: (d.contribution_per100_team * d.team_possessions / 100 - d.contribution).abs().lt(1e-9)),
        pa.Check(lambda d: d.games <= d.series_games),
        pa.Check(lambda d: (d.contribution_per_game * d.series_games - d.contribution).abs().lt(1e-9)),
        pa.Check(lambda d: (d.margin95_per_game * d.series_games - d.margin95).abs().lt(1e-9)),
        pa.Check(lambda d: d.vs_expected.isna() == d.possessions.eq(0)),
        pa.Check(
            lambda d: (
                d.low_reliability == (d.experience.le(1) | d.missing_prior | d.minutes_estimated | d.season.lt(1974))
            )
        ),
        pa.Check(lambda d: d.series_rank == d.groupby("series_id").contribution.rank(method="min", ascending=False)),
    ],
    unique=["series_id", "nba_person_id"],
    strict=True,
    ordered=True,
    coerce=True,
)

SERIES = pa.DataFrameSchema(
    {
        "series_id": pa.Column(str, unique=True),
        "season": pa.Column(int, pa.Check.in_range(1947, 2026)),
        "round_num": pa.Column(int),
        "winner_abbr": pa.Column(str),
        "loser_abbr": pa.Column(str),
        "games": pa.Column(int, pa.Check.ge(1)),
        "winner_wins": pa.Column(int, pa.Check.ge(1)),
        "loser_wins": pa.Column(int, pa.Check.ge(0)),
        "close_games": pa.Column(int, pa.Check.ge(0)),
        "games_with_box": pa.Column(int, pa.Check.ge(0)),
        "coverage": pa.Column(str, pa.Check.isin(["full", "partial", "none"])),
        "method": pa.Column(str, pa.Check.isin(["stats-only", *SERIES_ERRORS])),
        "winner_pre_difficulty": pa.Column(float, pa.Check.in_range(0, 1), nullable=True),
        "loser_pre_difficulty": pa.Column(float, pa.Check.in_range(0, 1), nullable=True),
        "series_difficulty": pa.Column(float, pa.Check.in_range(1, 2), nullable=True),
        "title_weight": pa.Column(float, pa.Check.gt(0), nullable=True),
        "model_version": pa.Column(str),
    },
    checks=[
        pa.Check(lambda d: d.games_with_box <= d.games),
        pa.Check(lambda d: d.winner_wins + d.loser_wins == d.games),
        pa.Check(lambda d: d.close_games <= d.games),
        pa.Check(lambda d: d.coverage.eq("full") == d.games.eq(d.games_with_box)),
        pa.Check(lambda d: d.coverage.eq("none") == d.games_with_box.eq(0)),
        pa.Check(_series_evidence),
        pa.Check(lambda d: d.series_difficulty.isna() == d.season.lt(1963)),
        pa.Check(lambda d: d.winner_pre_difficulty.isna() == d.season.lt(1963)),
        pa.Check(lambda d: d.loser_pre_difficulty.isna() == d.season.lt(1963)),
        pa.Check(lambda d: d.loc[d.season.ge(1984)].groupby("season").title_weight.count().eq(4).all()),
        pa.Check(
            lambda d: d.loc[d.season.between(1963, 1983)].groupby("season").title_weight.count().between(2, 4).all()
        ),
        pa.Check(lambda d: d.loc[d.season.lt(1963)].title_weight.isna().all()),
        pa.Check(lambda d: d.groupby("season").title_weight.mean().dropna().sub(1).abs().lt(1e-9).all()),
    ],
    strict=True,
    ordered=True,
    coerce=True,
)

TITLE_RUNS = pa.DataFrameSchema(
    {
        **_series_keys(),
        "series_with_data": pa.Column(int, pa.Check.in_range(1, 4)),
        "method": pa.Column(str, pa.Check.isin(list(SERIES_ERRORS))),
        "simple_importance": pa.Column(float),
        "weighted_importance": pa.Column(float),
        "unweighted_per100_team": pa.Column(float),
        "simple_rank": pa.Column(int, pa.Check.ge(1)),
        "rank": pa.Column(int, pa.Check.ge(1)),
        "model_version": pa.Column(str),
    },
    checks=[
        pa.Check(_series_evidence),
        pa.Check(lambda d: d.groupby("season").team_abbr.nunique().eq(1).all()),
        pa.Check(lambda d: d["rank"] == d.groupby("season").weighted_importance.rank(method="min", ascending=False)),
    ],
    unique=["season", "nba_person_id"],
    strict=True,
    ordered=True,
    coerce=True,
)
