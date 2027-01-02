"""Cobertura y límites de T-22 histórica."""

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml import series_data as source
from src.ml import series_history as history
from src.ml import series_importance as model
from src.ml import series_signal as signal
from src.ml.schemas import HISTORICAL_STATS, PLAYER_SERIES, SERIES_ERRORS
from src.ml.series_history_validation import compare, emulate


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
    box.loc[4:, "mp_per_g"] = [0, np.nan, 2]
    np.testing.assert_allclose(history.complete_minutes(box).minutes.iloc[4:], [28.5, 28.5, 53])


def test_box_uses_shared_available_variables_and_preserves_real_zeros():
    two = pd.DataFrame(0.0, index=[0, 1], columns=[*source.STATS, "trb"])
    assert "tov" in history.available_stats(two, 1984)
    assert "tov" not in history.available_stats(two, 1977)
    assert "trb" not in history.available_stats(two, 1984)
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
    assert features.missing_lag.tolist() == [False, True, False, True]


def test_missing_lag_is_different_from_a_measured_zero_or_a_rookie():
    train = pd.DataFrame(
        {
            **dict.fromkeys(history.BPM, 0.0),
            "net": 0.0,
            "mp": 1000.0,
            "obpm_previous": [0.0, 2.0],
            "off_corrected": [1.0, 5.0],
            "def_b": [1.0, 3.0],
        }
    )
    reg = (
        train.iloc[[0] * 5]
        .reset_index(drop=True)
        .assign(
            missing_lag=[True, False, True, True, True],
            experience=[2, 2, 1, 2, 2],
            mp=[500, 1000, 1000, 250, 0],
        )
    )
    p = history.initial_rating(train, reg, 1974)
    np.testing.assert_allclose(p, [[3, 2], [1, 1], [1, 1], [1, 0.75], [-1, -0.5]])


def test_league_shift_cancels_in_regular_and_series_and_excludes_missing_rates():
    fields = [*source.STATS, "trb"]
    reg = pd.DataFrame(
        {
            "season": [1985, 1985, 1997, 1998],
            "player_id": list("abcd"),
            "mp": [500, 1500, 800, 1200],
            "net": 0.0,
            "experience": 2,
            "missing_lag": False,
            "obpm": [1, 2, 3, 4],
            "dbpm": 1.0,
            **dict.fromkeys(history.BPM, 0.0),
            **{c: [2.0, 6.0, 4.0, 10.0] for c in fields},
        }
    )
    reg.loc[1, "blk"] = np.nan
    centered, _ = history.league_rates(reg)
    # Media moderna (4 + 10) / 2. En 1985 la media de puntos es 5 y la de tapones, 2.
    assert centered.pts.iloc[0] == 4.0 and centered.blk.iloc[0] == 7.0
    assert pd.isna(centered.blk.iloc[1])
    prior = reg.loc[2:, history.KEY].assign(off_corrected=[1.0, 3.0], def_b=[2.0, 4.0])
    agg = reg.loc[:1, history.KEY + fields].copy()
    agg = agg.assign(series_id="s", regular_net=0.0, series_net=0.0, possessions=[50, 150])
    before = history.components(agg, reg, prior)
    reg.loc[:1, fields] += 5.0
    agg[fields] += (5.0 * agg.possessions.to_numpy() / 100)[:, None]
    after = history.components(agg, reg, prior)
    names = ["off_corrected", "def_b", "regular_off", "regular_def", "series_off", "series_def"]
    np.testing.assert_allclose(before[names], after[names], atol=1e-12)
    # En la emulación básica la liga del año evaluado también se estima por minutos y ritmo.
    for col in history.BASIC:
        reg[col + "_estimated"] = [5.0, 9.0, 4.0, 10.0]
    basic = history.components(agg, reg, prior, emulate=1963)
    reg.loc[0, history.BASIC] += 10.0
    expected = history.components(agg, reg, prior, emulate=1963)
    np.testing.assert_allclose(basic[names], expected[names], atol=1e-12)


def test_emulation_excludes_two_seasons_on_each_side_and_1974_uses_bpm():
    reg = pd.DataFrame(
        {
            "season": [1998, 1999, 2000, 2001, 2002, 2003],
            "player_id": "p",
            "mp": 1000.0,
            "net": 0.0,
            "obpm": 2.0,
            "dbpm": 1.0,
            **dict.fromkeys(history.BPM, 0.0),
            **dict.fromkeys([*source.STATS, "trb"], 0.0),
            "experience": 2,
            "missing_lag": False,
        }
    )
    reg["ast"] = 1.0
    for field in history.BASIC:
        reg[field + "_estimated"] = reg[field]
    # La media estimada por minutos difiere de la tasa oficial en la temporada de prueba.
    reg = pd.concat([reg, reg.iloc[[3]].assign(player_id="q", ast_estimated=5.0)], ignore_index=True)
    prior = reg[history.KEY].assign(off_corrected=[3.0] + [20.0] * 6, def_b=[1.0] + [10.0] * 6)
    agg = reg.iloc[[3]][history.KEY].assign(series_id="s", ast=0.0, possessions=80.0, regular_net=0.0, series_net=0.0)
    result = history.components(agg, reg, prior, emulate=1974, profiles={"s": ("ast",)}).iloc[0]
    assert result.off_corrected == pytest.approx(3)
    assert result.def_b == pytest.approx(1)
    assert result.regular_off == pytest.approx((1000 * 2 - 200) / 1200)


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
            "impact": [1.0, 2.0],
            "possessions": [250, 249],
        }
    )
    reverse = frame.iloc[::-1].assign(series_rank=[1, 2], contribution=[6.0, 1.0], contribution_per100_team=[3.0, 0.5])
    result = compare(frame, reverse)
    assert result["leaders"] == 0 and result["leader_bias"] == -1.5
    with pytest.raises(ValueError):
        compare(frame, reverse.iloc[:1])


def test_validation_measures_percentile_ranks_top_three_and_estimated_leader_errors():
    a = pd.DataFrame(
        {
            "series_id": ["s"] * 4 + ["t"] * 4,
            "player_id": list("abcd") * 2,
            "season": 2000,
            "series_rank": [1, 2, 3, 4] * 2,
            "contribution": [90, 8, 7, 1] * 2,
            "contribution_per100_team": [9, 8, 7, 1] * 2,
            "impact": 0.0,
            "possessions": [250, 249, 249, 249] * 2,
        }
    )
    b = a.assign(
        series_rank=[3, 1, 2, 4, 4, 1, 2, 3],
        contribution=[3, 5, 4, 2, 1, 5, 4, 2],
        contribution_per100_team=[3, 5, 4, 2, 1, 5, 4, 2],
        impact=[1, 2, 0, 0, 3, 4, 0, 0],
    )
    result = compare(a, b)
    assert result["top3"] == 1
    assert result["slope"] == 0.871
    assert result["rank_corr"] == 0.1
    assert result["estimated_leader_bias"] == -3
    assert result["impact_mse250"] == 5
    assert result["base_error"] == round(np.sqrt(1.9**2 + 10), 4)


@pytest.mark.parametrize("year", [1963, 1974, 1984])
def test_validation_draws_one_profile_per_series_in_the_requested_era(monkeypatch, year):
    hist = pd.DataFrame(
        {
            **dict.fromkeys([*source.STATS, "trb"], 1.0),
            "season": [year, year, year + 12],
            "series_id": ["a", "b", "c"],
            "ast": [np.nan, 1.0, 2.0],
        }
    )
    frame = pd.DataFrame({"series_id": ["y", "x", "x", "y"]})

    def capture(frame, reg, prior, *, emulate, profiles, enhanced):
        assert emulate == year
        assert set(profiles) == {"x", "y"}
        assert "ast" not in profiles["x"] and "ast" in profiles["y"]
        assert ("blk" in profiles["x"]) == (year >= 1974)
        assert ("fg3" in profiles["y"]) == (year >= 1980)
        return frame.series_id.map(profiles)

    monkeypatch.setattr(history, "components", capture)
    masks = emulate(frame, None, None, hist, year, year + 10)
    assert masks[0] == masks[3] and masks[1] == masks[2]


@pytest.mark.data
def test_history_from_gold_preserves_old_missing_stats_and_won_rounds(gold):
    data = source.load(gold)
    raw = HISTORICAL_STATS.validate(history.descriptive(gold))
    assert raw.series_id.nunique() == 73 and len(raw) == 1437
    assert raw.minutes.isna().sum() == 991 and raw.trb.isna().sum() == 701
    scale = history.possession_scale(gold, data.stints)
    assert scale == pytest.approx(0.973078, abs=1e-6)
    agg = history.aggregate(gold, data.teams, box_scale=scale)
    by_series = agg.drop_duplicates("series_id")
    assert [
        by_series[by_series.season.between(a, b)].box_complete.sum()
        for a, b in [(1963, 1973), (1974, 1983), (1984, 1996)]
    ] == [0, 8, 182]
    regular = signal.enhanced_regular(gold, data.prior)
    # Dos asistencias registradas en cinco apariciones no forman un total de serie.
    incomplete = agg[(agg.series_id == "1963-R1-CIN-SYR") & (agg.player_id == "biancal01")].iloc[0]
    assert incomplete.games == 5 and pd.isna(incomplete.ast)
    basic = regular.query("season == 1963 and player_id == 'roberos01'").iloc[0]
    pts = gold.execute(
        "SELECT pts FROM obt_player_season WHERE season=? AND player_id=?", [1963, "roberos01"]
    ).fetchone()[0]
    assert basic.pts == pytest.approx(100 * pts / (basic.mp / 48 * basic.pace))
    hist = model.historical_score(history.components(agg, regular, data.prior, enhanced=True))
    modern_games = source.aggregate(source.game_inputs(data), data.teams)
    modern = model.score(model.components(modern_games, model.box_inputs(data.regular, modern_games), data.prior))
    original = model.tables(modern, data.series, data.teams)
    combined = model.tables(modern, data.series, data.teams, hist)
    for name, table in original.items():
        subset = combined[name].query("season >= 1997").reset_index(drop=True)
        pd.testing.assert_frame_equal(table.reset_index(drop=True), subset, check_exact=True)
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
    assert players.missing_prior.sum() == 6
    assert players.missing_prior.equals(players.regular_minutes.eq(0))
    assert SERIES_ERRORS == {"basic-box": 3.3, "partial-bpm": 2.5, "full-bpm": 2.3, "rapm-box": 1.9}
    for sid, player, impact, change in [
        ("1963-R1-CIN-SYR", "roberos01", 6.058579, 0.526184),
        ("1974-R3-BOS-MIL", "abdulka01", 7.395924, -0.706487),
        ("1977-R4-POR-PHI", "ervinju01", 9.046761, 1.746125),
    ]:
        row = players[(players.series_id == sid) & (players.player_id == player)].iloc[0]
        assert row.impact == pytest.approx(impact, abs=1e-6)
        assert row.vs_expected == pytest.approx(change, abs=1e-6)
    assert players[["v1_contribution", "v1_rank", "on_off", "plus_minus"]].isna().all().all()
    assert players.loc[players.season.lt(1974), "low_reliability"].all()
    assert players.groupby("series_id").team_abbr.nunique().eq(2).all()
    assert players.groupby("series_id").box_fields.nunique().eq(1).all()
    assert players.groupby("series_id").team_possessions.nunique().eq(1).all()
    assert players.loc[players.season.lt(1980), "box_fields"].str.contains("fg3").sum() == 0
    assert hist.groupby(source.TEAM).team_games.first().sum() == 2 * 1798
    # Los dos equipos comparten la estimación por partido, sin multiplicarla por la duración.
    finals = players[players.series_id.eq("1991-R4-CHI-LAL")]
    np.testing.assert_allclose(finals.team_possessions, 439.227947561)
    jordan = finals.set_index("player_id").loc["jordami01"]
    assert jordan.contribution_per100_team == pytest.approx(15.887285, abs=1e-6)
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
