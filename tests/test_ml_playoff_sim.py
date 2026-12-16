"""Pronósticos al corte, cuadros contrafactuales y validación temporal por series."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml.game_model import FEATURES, SEED, SeasonFit, _logistic
from src.ml.matchups import COLUMN, Matchup
from src.ml.playoff_report import (
    WEST_GAME,
    home_court,
    reference,
    series_comparison,
    series_predictions,
    title_losses,
    title_metrics,
    west_example,
)
from src.ml.playoff_rosters import PlayoffCut, PlayoffHistory
from src.ml.playoff_series import draw_series, exact, forecast, venues
from src.ml.playoff_sim import Game, Series, bracket, load_draws, odds, series_at, simulate
from src.ml.schemas import PLAYOFF_ODDS, SIM_VERSION


@pytest.mark.parametrize("year,depth,pattern", [
    (1948, 1, "101"), (1950, 3, "101"), (1954, 1, "101"), (1955, 1, "11001"),
    (1954, 0, "1100011"), (1955, 0, "1100011"),
    (1960, 2, "101"), (1967, 2, "10101"), (1968, 2, "1100101"),
    (1983, 3, "101"), (1984, 3, "11001"), (2002, 3, "11001"), (2003, 3, "1100101"),
    (1984, 0, "1100101"), (1985, 0, "1100011"), (2013, 0, "1100011"), (2014, 0, "1100101"),
])
def test_venues(year, depth, pattern):
    assert venues(year, depth) == tuple(c == "1" for c in pattern)
    assert len(venues(1948, 1, bye_1948=True)) == 7


@pytest.mark.parametrize("length", [3, 5, 7])
def test_closed_form_and_simulation(length):
    p = [0.5] * length
    assert exact(p) == 0.5
    assert exact(p, length // 2, 0) == 1 - 0.5 ** (length // 2 + 1)
    p = np.linspace(0.3, 0.9, length)
    wins = draw_series(p, np.random.default_rng(SEED), 1, 0)
    assert wins.shape == (10_000,)
    assert wins.mean() == pytest.approx(exact(p, 1, 0), abs=0.02)
    assert draw_series([1., 1., 0.], np.random.default_rng(SEED)).all()


def _state(day):
    fit = _logistic().fit(np.zeros((2, len(FEATURES))), [0, 1])
    return Matchup(2018, np.datetime64(day), SeasonFit(fit, 0., 0.), tuple("ABCD"),
                   np.zeros((4, len(FEATURES))), np.full(4, np.datetime64("2018-05-01")), 0.5, False)


def _series(depth, home, away, winner, date):
    return Series(depth, tuple(
        Game(np.datetime64(date) + i * 2, f"{home}{away}{i}", home, away, winner) for i in range(4)
    ))


def test_future_finalists_and_results_do_not_select_the_simulated_winners():
    draw = [_series(1, "A", "B", "A", "2018-05-05"), _series(1, "C", "D", "C", "2018-05-05"),
            _series(0, "A", "C", "A", "2018-06-01")]
    alt = [_series(1, "A", "B", "B", "2018-05-05"), _series(1, "C", "D", "D", "2018-05-05"),
           _series(0, "D", "B", "D", "2018-06-01")]
    state = _state("2018-05-05")
    cut = PlayoffCut(state, state)
    base = simulate(cut, draw, np.arange(4))
    pd.testing.assert_frame_equal(base, simulate(cut, alt, np.arange(4)))
    np.testing.assert_allclose(base.p_champion, 0.25, atol=0.025)
    assert base[["p_round2", "p_conf_finals"]].isna().all().all()
    final = _state("2018-06-01")
    fixed = simulate(PlayoffCut(final, final), draw, np.arange(4))
    assert fixed.p_finals.tolist() == [1, 0, 1, 0]
    assert fixed.p_champion.iloc[[1, 3]].eq(0).all()


def test_only_next_game_uses_current_rotation_rest_and_back_to_back():
    state = _state("2018-06-01")
    weights = state.fit.model[1].coef_[0]
    weights[COLUMN["rest"]] = weights[COLUMN["rotation"]] = 1
    weights[COLUMN["back_to_back"]] = -1
    state.state[0, COLUMN["rest"]] = 2
    state.state[1, COLUMN["back_to_back"]] = 1
    later = replace(state, state=state.state.copy())
    later.state[1, COLUMN["rotation"]] = 1
    cut = PlayoffCut(state, later)
    series = forecast(cut, "A", "B", 0)
    assert series.probabilities[0] == pytest.approx(1 / (1 + np.exp(-3)))
    np.testing.assert_allclose(series.probabilities[1:], 1 / (1 + np.exp(1)))
    draw = [_series(0, "A", "B", "A", "2018-06-01")]
    result = simulate(cut, draw, np.arange(4))
    assert result.p_champion.iloc[0] == pytest.approx(series.closed_form, abs=0.005)


def test_neutral_is_symmetric_even_with_nonzero_delta():
    state = _state("2020-09-10")
    neutral = replace(state, season=2020, neutral=True, fit=replace(state.fit, playoff_delta=0.4))
    assert neutral.probability("A", "B") == 0.5


def test_schema_checks_mode_nulls_mass_and_unique_keys():
    valid = pd.DataFrame([
        (2018, "base", "start", None, team, .5, .25, .25, .125, .0625, 10_000, SIM_VERSION)
        for team in "ABCDEFGHIJKLMNOP"
    ], columns=PLAYOFF_ODDS.columns)
    valid["from_game_id"] = valid.from_game_id.astype("string")
    PLAYOFF_ODDS.validate(valid)
    for invalid in [valid.assign(mode="from_game"), valid.assign(p_round2=np.nan),
                    valid.assign(p_champion=0.04), valid.assign(team_abbr="A")]:
        with pytest.raises(SchemaError):
            PLAYOFF_ODDS.validate(invalid)


@pytest.fixture(scope="module")
def history(gold):
    return PlayoffHistory.load(gold), load_draws(gold)


@pytest.mark.data
@pytest.mark.slow
def test_all_played_games_match_v4(history):
    context, _ = history
    matchups = context.matchups
    reference = matchups.evaluation.predictions().set_index("game_id").p_home_win
    games = matchups.evaluation.games.query("season > 1947")
    replay = [
        matchups.at(g.season, g.game_date).probability(g.home_team_abbr, g.away_team_abbr, g.season_type)
        for g in games.itertuples()
    ]
    np.testing.assert_allclose(replay, reference.loc[games.game_id], atol=1e-9, rtol=0)
    bubble = matchups.at(2020, "2020-09-01")
    assert bubble.neutral and bubble.home_rate == 0.5
    np.testing.assert_allclose(bubble.logits(), -bubble.logits().T)


@pytest.mark.data
def test_venues_by_branch_and_matchup(gold):
    exceptions = set()
    for year, draw in load_draws(gold).items():
        knockout = [s for s in draw if not (year == 1954 and s.depth == 2)]
        for slot in bracket(knockout):
            tie = slot.series
            schedule = venues(year, tie.depth, teams=slot.teams, bye_1948=tie.bye_1948)
            pair = (tie.first.home, tie.first.away)
            assert schedule == venues(year, tie.depth, teams=pair, bye_1948=tie.bye_1948)
            for i, game in enumerate(tie.games):
                if schedule[i] != (game.home == tie.first.home):
                    exceptions.add(game.game_id)
    assert exceptions == {"0044701022"}  # J2 de Boston–Chicago en 1948.


@pytest.mark.data
def test_okc_expected_rotation_matches_last_ten_regular_games(history):
    context, draws = history
    cut = context.at(2025, min(s.first.day for s in draws[2025]))
    games = context.matchups.evaluation.games.query(
        "season == 2025 and season_type == 'regular' and (home_team_abbr == 'OKC' or away_team_abbr == 'OKC')"
    )
    idx = cut.current.teams.index("OKC"), COLUMN["rotation"]
    recent = [
        context.matchups.at(2025, day + pd.Timedelta(days=1)).state[idx]
        for day in games.game_date.sort_values().tail(10)
    ]
    assert cut.current.state[idx] < 0.5 * np.median(recent)
    assert cut.expected.state[idx] == pytest.approx(np.median(recent), rel=0.05)


@pytest.mark.data
def test_out_of_sample_series_and_recent_home_court(history):
    context, draws = history
    matchups = context.matchups
    played = matchups.evaluation.games.set_index("game_id")["Logística"]
    for year, draw in draws.items():
        for tie in draw:
            if year == 1954 and tie.depth == 2:
                continue
            for i, game in enumerate(tie.games):
                prediction = series_at(context, year, tie, game.game_id)
                prob = prediction.probabilities[i]
                local = prob if tie.first.home == game.home else 1 - prob
                assert local == pytest.approx(played[game.game_id], abs=1e-9, rel=0)
    series = series_predictions(context, draws)
    assert len(series) == 903
    assert series.loc[series.season.eq(1948), "rate"].isna().all()
    for year, group in series.groupby("season"):
        if year > 1948:
            assert group.rate.eq(series.loc[series.season.lt(year), "actual"].mean()).all()
    comparison = series_comparison(series).loc["E3", "Tasa anterior"]
    assert comparison.Series == 450
    assert comparison["Brier ref."] == pytest.approx(0.19207, abs=1e-5)
    assert comparison["IC95 sup."] < 0
    assert comparison["Mejora (%)"] > 10
    for mc, analytical in (("mc", "exact"), ("frozen_mc", "frozen")):
        errors = series[mc] - series[analytical]
        assert errors.abs().max() < 0.025
        assert abs(errors.mean()) < 0.001
    benchmark = reference(series).iloc[0]
    assert benchmark.Series == 420
    assert benchmark.Real == pytest.approx(314 / 420, abs=1e-6)
    assert benchmark.Exacta == pytest.approx(0.715, abs=0.001)
    assert benchmark.Brier < 0.175
    bias = home_court(matchups.evaluation).loc["2021–2026", "Sesgo (pp)"]
    assert bias[20] == pytest.approx(2.13, abs=0.05)
    assert bias[10] == pytest.approx(0.87, abs=0.05)
    example = west_example(context, draws)
    assert example["HOU–GSW"].tolist() == ["0–0", "3–2"]
    assert example.loc["from_game", "GSW gana J6 si se juega"] == pytest.approx(0.597, abs=0.001)


@pytest.mark.data
def test_title_validation_before_playoffs(history, gold):
    context, draws = history
    champions = dict(gold.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete").fetchall())
    titles = title_losses(context, draws, champions)
    assert len(titles) == 79
    recent = titles.set_index("season")
    assert recent.at[2024, "v2"] == pytest.approx(0.62, abs=0.02)
    assert recent.at[2025, "v2"] == pytest.approx(0.47, abs=0.02)
    report = title_metrics(titles)
    assert report.loc[("E3", "Uniforme"), "Brier"] == pytest.approx(15 / 16)
    assert report.loc[("E3", "Uniforme"), "Log-loss"] == pytest.approx(np.log(16), abs=1e-5)
    assert report.loc[("E3", "v2"), "Log-loss"] < report.loc[("E3", "v1"), "Log-loss"]


@pytest.mark.data
@pytest.mark.slow
def test_all_cuts_and_historical_byes(history):
    context, draws = history
    result = odds(context, draws)
    assert set(result.season) == set(range(1948, 2027))
    assert set(result.from_game_id.dropna()) == {g.game_id for draw in draws.values() for s in draw for g in s.games}
    assert result.groupby(["season", "from_game_id"], dropna=False).p_finals.sum().sub(2).abs().max() < 1e-9
    start = result.loc[result["mode"].eq("start")]
    assert start.query("season == 1954").p_round1.sum() == pytest.approx(4)
    assert start.query("season == 1959").p_conf_finals.isna().sum() == 2
    assert start.query("season == 1983").p_round2.isna().sum() == 4
    assert start.query("season == 1984").p_round1.sum() == pytest.approx(8)
    west = result.loc[result.from_game_id.eq(WEST_GAME)].set_index("team_abbr")
    assert west.loc["GSW", "p_finals"] == pytest.approx(0.20, abs=0.02)
    assert west.loc[["HOU", "GSW"], "p_finals"].sum() == pytest.approx(1)
    assert west.p_champion.gt(0).sum() == 4
