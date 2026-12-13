"""Contratos de los ficheros Parquet de ML."""

import pandera.pandas as pa

GAME_PREDICTIONS = pa.DataFrameSchema(
    {
        "game_id": pa.Column(str, pa.Check.str_length(min_value=1), unique=True),
        "season": pa.Column(int, pa.Check.ge(1947)),
        "season_type": pa.Column(str, pa.Check.isin(["regular", "play_in", "playoffs"])),
        "home_franchise_id": pa.Column(int),
        "away_franchise_id": pa.Column(int),
        "p_home_win": pa.Column(float, pa.Check.in_range(0, 1)),
        "model_version": pa.Column(str, pa.Check.str_length(min_value=1)),
    },
    checks=pa.Check(lambda df: df.home_franchise_id != df.away_franchise_id),
    strict=True,
    ordered=True,
)
