"""Contratos de los ficheros Parquet de ML."""

import pandera.pandas as pa

MODEL_VERSION = "game-logit-v4"
MODEL_VERSION_V5 = "game-logit-v5.1"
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

GAME_PREDICTIONS_V5 = GAME_PREDICTIONS.update_column(
    "model_version", checks=pa.Check.isin([MODEL_VERSION_V5, NO_HISTORY])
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

# Experimento de E3, aislado de los dos contratos consumidos por la API.
IMPACT_VERSION = "game-impact-v1"
SIM_VERSION_V3 = "playoff-sim-v3+" + IMPACT_VERSION
IMPACT_PREDICTIONS = GAME_PREDICTIONS.update_column(
    "model_version", checks=pa.Check.eq(IMPACT_VERSION)
).update_column("season", checks=pa.Check.ge(1997))
PLAYOFF_ODDS_V3 = PLAYOFF_ODDS.update_column(
    "model_version", checks=pa.Check.eq(SIM_VERSION_V3)
).update_column("season", checks=pa.Check.ge(1997))
