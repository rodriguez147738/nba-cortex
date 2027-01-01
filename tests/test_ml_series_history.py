"""Cobertura y límites de T-22 histórica."""

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml import series_data as source
from src.ml import series_history as history
from src.ml import series_importance as model
from src.ml.schemas import HISTORICAL_STATS, PLAYER_SERIES
from src.ml.series_history_validation import compare


def test_minutes_respect_known_time_and_overtime_even_when_star_is_capped():
    box = pd.DataFrame(
        {
            "game_id": "g",
            "team_abbr": "B",
            "duration": 53,
            "minutes": [50.0, 40.0, 35.0, 30.0, np.nan, np.nan, np.nan],
            "mp_per_g": [40.0, 30.0, 20.0, 10.0, 45.0, 12.0, 7.0],
        }
    )
    result = history.complete_minutes(box)
    assert result.minutes.sum() == pytest.approx(265)
    assert result.minutes.max() == 53
    assert result.minutes_estimated.sum() == 3
    assert result.minutes.iloc[:4].equals(box.minutes.iloc[:4])
    assert result.minutes.iloc[5] / result.minutes.iloc[6] == pytest.approx(12 / 7)
    with pytest.raises(ValueError):
        history.complete_minutes(box.iloc[:5])


def test_box_uses_shared_available_variables_and_preserves_real_zeros():
    two = pd.DataFrame(0.0, index=[0, 1], columns=[*source.STATS, "trb"])
    assert "tov" in history.available_stats(two, 1984)
    two.loc[1, ["tov", "drb", "blk"]] = np.nan
    fields = history.available_stats(two, 1981)
    assert {"stl", "trb", "fg3"} <= set(fields)
    assert not set(fields).intersection(["tov", "blk", "orb", "drb"])
    assert "fg3" not in history.available_stats(two, 1979)
    assert set(history.available_stats(two, 1973)) == set(history.BASIC)


def test_lag_requires_immediately_preceding_season_and_same_player():
    reg = pd.DataFrame(
        {
            "season": [1986, 1984, 1985, 1985],
            "player_id": list("aaab"),
            "obpm": [8.0, 2.0, 4.0, 6.0],
            "dbpm": 0.0,
            "mp": 1000.0,
        }
    )
    features = history.prior_features(reg)
    assert features.obpm_previous.tolist() == [2.0, 0.0, 1.0, 0.0]


def test_emulation_excludes_evaluated_year_and_its_lag_from_fit():
    # El objetivo de los dos años apartados no debe cambiar la reconstrucción.
    reg = pd.DataFrame(
        {
            "season": [2000, 2001, 2002],
            "player_id": "p",
            "mp": 1000.0,
            "net": 0.0,
            "obpm": 2.0,
            "dbpm": 1.0,
            **dict.fromkeys(history.BPM, 0.0),
        }
    )
    prior = reg[history.KEY].assign(off_corrected=[3.0, 20.0, 30.0], def_b=[1.0, 10.0, 20.0])
    agg = reg.iloc[[1]][history.KEY].assign(series_id="s", ast=0.0, possessions=80.0, regular_net=0.0, series_net=0.0)
    result = history.components(agg, reg, prior, emulate=1984, profiles={"s": ("ast",)}).iloc[0]
    assert result.off_corrected == pytest.approx((1000 * 3 - 200) / 1200)
    assert result.def_b == pytest.approx((1000 - 100) / 1200)


def test_short_path_excludes_bye_but_counts_individual_absence():
    bracket = pd.DataFrame(
        {
            "series_id": ["one", "two", "three"],
            "season": 1963,
            "winner_abbr": ["A", "B", "B"],
            "loser_abbr": ["C", "A", "D"],
            "round_num": [1, 2, 3],
            "first_home": ["A", "B", "B"],
            "games": [4, 4, 4],
            "winner_wins": 4,
            "loser_wins": 0,
            "close_games": 0,
            "games_with_box": 4,
        }
    )
    teams = pd.DataFrame({"team_abbr": list("ABCD"), "season": 1963, "srs": 1.0, "win_pct": 0.5})
    meta = model.series_table(bracket, teams)
    assert meta.title_weight.isna().tolist() == [True, False, False]
    player = pd.DataFrame(
        {
            "season": [1963],
            "series_id": ["three"],
            "team_abbr": ["B"],
            "player_id": ["p"],
            "nba_person_id": [1],
            "contribution": [50.0],
            "contribution_per100_team": [12.0],
        }
    )
    run = model.title_runs(player, meta).iloc[0]
    assert run.weighted_importance == run.unweighted_per100_team == 6


def test_historical_comparison_aligns_keys_and_refuses_incomplete_series():
    frame = pd.DataFrame(
        {
            "season": [2008, 2008],
            "series_id": ["s", "s"],
            "player_id": ["a", "b"],
            "series_rank": [1, 2],
            "contribution": [5.0, 4.0],
            "contribution_per100_team": [2.0, 1.0],
        }
    )
    reverse = frame.iloc[::-1].assign(series_rank=[1, 2], contribution=[6.0, 1.0], contribution_per100_team=[3.0, 0.5])
    result = compare(frame, reverse)
    assert result["leaders"] == 0 and result["leader_bias"] == -1.5
    with pytest.raises(ValueError):
        compare(frame, reverse.iloc[:1])


@pytest.mark.data
def test_history_from_gold_preserves_old_missing_stats_and_won_rounds(gold):
    data = source.load(gold)
    raw = HISTORICAL_STATS.validate(history.descriptive(gold))
    assert raw.series_id.nunique() == 73 and len(raw) == 1437
    assert raw.minutes.isna().sum() == 991 and raw.trb.isna().sum() == 701
    agg = history.aggregate(gold, data.teams)
    regular = history.regular_data(gold)
    hist = model.historical_score(history.components(agg, regular, data.prior))
    meta = model.series_table(data.series, data.teams)
    scores = model.comparison_metrics(hist, meta).assign(model_version=model.HISTORY_VERSION)
    players = PLAYER_SERIES.validate(scores[list(PLAYER_SERIES.columns)])
    assert len(meta) == 914 and meta.method.eq("stats-only").sum() == 98
    assert set(raw.series_id) == set(meta.loc[meta.season.lt(1963) & meta.coverage.eq("full"), "series_id"])
    assert players.groupby("method").series_id.nunique().to_dict() == {
        "basic-box": 69,
        "partial-bpm": 102,
        "full-bpm": 195,
    }
    assert len(players) == 8139 and players.minutes_estimated.sum() == 238
    assert players[["v1_contribution", "v1_rank", "on_off", "plus_minus"]].isna().all().all()
    assert players.loc[players.season.lt(1974), "low_reliability"].all()
    assert players.groupby("series_id").team_abbr.nunique().eq(2).all()
    assert players.groupby("series_id").box_fields.nunique().eq(1).all()
    assert players.groupby("series_id").team_possessions.nunique().eq(1).all()
    assert players.loc[players.season.lt(1980), "box_fields"].str.contains("fg3").sum() == 0
    assert hist.groupby(source.TEAM).team_games.first().sum() == 2 * 1798
    # El denominador de 1991 es el ritmo medio de las dos franquicias por el tiempo de juego.
    finals = players[players.series_id.eq("1991-R4-CHI-LAL")]
    pace = gold.execute(
        """SELECT avg(pace) FROM obt_team_season WHERE season=? AND team_abbr IN (?,?)""", [1991, "LAL", "CHI"]
    ).fetchone()[0]
    np.testing.assert_allclose(finals.team_possessions, pace * (5 * 48 + 5) / 48)
    jordan = finals.set_index("player_id").loc["jordami01"]
    assert jordan.contribution_per100_team == pytest.approx(13.64, abs=0.005)
    runs = model.title_runs(players, meta)
    assert len(runs) == 397 and runs.season.nunique() == 34
    assert runs.groupby("season")["rank"].min().eq(1).all()
    assert runs.query("season==1963").series_with_data.max() == 2
    assert runs.query("season==1983").series_with_data.max() == 3
    assert runs.query("season==1991").series_with_data.max() == 4
    invalid = players.copy()
    invalid.loc[0, "v1_rank"] = 1
    with pytest.raises(SchemaError):
        PLAYER_SERIES.validate(invalid)
