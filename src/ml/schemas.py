"""Contratos de los ficheros Parquet de ML."""

import pandera.pandas as pa

MODEL_VERSION = "game-logit-v3.1"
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
        pa.Check(lambda df: df.season.ne(1947) | df.model_version.eq(NO_HISTORY)),
    ],
    strict=True,
    ordered=True,
)
