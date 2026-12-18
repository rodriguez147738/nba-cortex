"""Comparación temporal de v5, paridad de cruces y dependencia dentro de la serie."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError
from scipy.optimize import brentq
from scipy.special import expit, logit

from src.ml.game_model import FEATURES, MODELS, SEED
from src.ml.game_model_v5 import COLUMNS, INDEX, V5, Fit, Variant, _coefficients, predict
from src.ml.game_v5_features import EXTRA, PLAYER, ExtraSeason, GameContext, build_season
from src.ml.game_v5_report import _playoffs, duration_table
from src.ml.game_v5_sensitivity import sample_lists, sensitivity
from src.ml.matchups import Matchup
from src.ml.matchups_v5 import HistoryV5
from src.ml.playoff_rosters import PlayoffCut, PlayoffHistory
from src.ml.playoff_series import draw_series, exact, forecast, lengths
from src.ml.playoff_sim import Game, Series, _round_robin, load_draws, series_at, simulate
from src.ml.schemas import GAME_PREDICTIONS, GAME_PREDICTIONS_V5, MODEL_VERSION_V5, NO_HISTORY


def test_team_signals_are_strictly_prior_and_reset_when_the_opponent_changes():
    games = pd.DataFrame({
        "game_id": list("abcde"), "game_date": pd.to_datetime(["2000-01-01", "2000-01-01", "2000-01-02",
                                                              "2000-01-03", "2000-01-04"]),
        "home_team_abbr": list("AABAA"), "away_team_abbr": list("BBABC"),
        "home_franchise_id": [1, 1, 2, 1, 1], "away_franchise_id": [2, 2, 1, 2, 3],
        "home_pts": [120, 110, 82, 91, 100], "away_pts": 90, "home_rate": 0.5,
        "season_type": ["regular", "regular", "playoffs", "playoffs", "playoffs"],
    })
    player_index = pd.MultiIndex.from_product([games.game_id, [1, 2, 3]])
    players = pd.DataFrame(0.0, columns=PLAYER, index=player_index)
    players.loc[("a", 1), "star_score"] = 99
    players.loc[("b", 1), "star_score"] = 20

    def compute():
        return build_season(games, tuple("ABC"), {1: 100}, {2: 2}, players)

    season, rows, end = compute()
    assert rows.elo.iloc[:2].tolist() == [75, 75]
    assert rows.elo.iloc[2] < -75
    assert sum(end.values()) == pytest.approx(75)
    assert rows.star_score.iloc[:3].tolist() == [0, 0, -20]
    assert rows.previous_series.iloc[2] == 2
    assert rows.zigzag.tolist() == [0, 0, 0, -1, 0]
    _, previous = season.before(np.datetime64("2000-01-03"))
    assert previous[0, 1] == -1 and previous[1, 0] == 1
    games.loc[3:, "home_pts"] = 1
    players.loc[("d", 1), "star_score"] = 100
    _, changed, _ = compute()
    pd.testing.assert_frame_equal(rows.iloc[:4], changed.iloc[:4])
    assert changed.elo.iloc[4] != rows.elo.iloc[4]


def test_walk_forward_excludes_current_future_and_incomplete_campaigns():
    rng = np.random.default_rng(SEED)
    games = pd.DataFrame(rng.normal(size=(2800, len(COLUMNS))), columns=COLUMNS)
    games["season"] = np.repeat([2000, 2001, 2002, 2003], 700)
    games["season_complete"] = games.season.ne(2002)
    games["season_type"] = np.tile(["regular", "playoffs", "play_in", "regular"], 700)
    games["home_win"] = rng.random(len(games)) < expit(games.srs)
    games["neutral"] = False
    games["home_rate"] = 0.6
    base = predict(games)
    games.loc[games.season.ge(2002), "home_win"] ^= True
    games.loc[games.season.eq(2002), "srs"] += 500
    new = predict(games)
    assert np.isnan(base.probability[:700]).all()
    np.testing.assert_array_equal(base.probability[2100:], new.probability[2100:])
    fit = new.fits[2003]
    assert fit.slope == base.fits[2003].slope
    assert fit.slope != pytest.approx(1.0)
    # Solo los resultados de 2001 pueden calibrar 2003. 2002 está incompleta.
    games.loc[games.season.eq(2001), "home_win"] ^= True
    assert predict(games).fits[2003].slope != pytest.approx(fit.slope)
    assert fit.phase_weights("regular")[INDEX["previous_series"]] == 0
    assert fit.phase_weights("playoffs")[INDEX["rest"]] == 0
    assert fit.phase_weights("playoffs")[INDEX["inactive"]] == 0
    assert fit.phase_weights("regular")[INDEX["zigzag"]] == 0


def test_weighted_offset_intercept_and_l2():
    x = np.array([[-3.], [1.], [2.], [4.], [9.]])
    offset = np.array([.5, .2, -.3, .7, .1])
    y = np.array([0., 0., 1., 0., 1.])
    w = np.array([.1, .2, .5, 1., 1.])
    beta = _coefficients(x, y, w, offset)
    # Con intercepto libre, desplazar x y el offset por constantes no cambia la pendiente.
    np.testing.assert_allclose(_coefficients(x + 2, y, w, offset + .7), beta, atol=1e-10)
    z = x @ beta + offset
    bias = brentq(lambda b: np.dot(w, expit(z + b) - y), -30, 30)
    variance = np.average((x[:, 0] - np.average(x[:, 0], weights=w)) ** 2, weights=w)
    assert np.dot(w * x[:, 0], expit(z + bias) - y) + variance * beta[0] == pytest.approx(0, abs=1e-9)


def test_decay_and_home_rate_enter_the_fit():
    # Una regular completa 15 años más antigua pesa exactamente la mitad.
    games = pd.DataFrame({
        "season": np.repeat([2000, 2015, 2016], 4), "season_complete": True, "season_type": "regular",
        "home_win": [0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 0, 0], "srs": [-2., -1., 1., 2.] * 3,
        "home_rate": [.45, .55, .6, .75] * 3, "neutral": False,
    })
    variant = Variant(("srs",), decay=True, offset=True)
    fitted = predict(games, variant).fits[2016].weights[INDEX["srs"]]
    history = games.iloc[:8]
    expected = _coefficients(history[["srs"]].to_numpy(), history.home_win.to_numpy(),
                             np.repeat([.5, 1.], 4), logit(history.home_rate.to_numpy()))
    assert fitted == pytest.approx(expected[0], abs=1e-10)
    for alternative in (replace(variant, decay=False), replace(variant, offset=False)):
        assert predict(games, alternative).fits[2016].weights[INDEX["srs"]] != pytest.approx(fitted)


def _cut(original=False):
    day = np.datetime64("2018-05-26")
    teams = ("A", "B", "C")
    base = Matchup(2018, day, None, teams, np.zeros((3, len(FEATURES))), np.full(3, day - 2), 0.6, False)
    weights = np.zeros(len(COLUMNS))
    weights[INDEX["zigzag"]] = .4
    weights[INDEX["star_bpm"]] = .1
    fit = Fit(weights, .75, .1, .2, True, original)
    values = np.zeros((1, 3, len(EXTRA)))
    values[0, 0, EXTRA.index("star_bpm")] = 2.
    season = ExtraSeason(np.array([day]), values, np.array([[1, 0, -1]]), np.array([[-1., 1., 0.]]))
    ctx = GameContext(pd.DataFrame(), {2018: season}, {(2018, day): {"A": [1., 5., 3., 0.]}})
    history = SimpleNamespace(at=lambda year, date: PlayoffCut(base, base))
    return HistoryV5(history, ctx, SimpleNamespace(fits={2018: fit})).at(2018, day)


def test_history_calibration_previous_and_list_are_distinct():
    cut = _cut()
    state = cut.current
    assert state.rebound == pytest.approx(.75 * .4)
    assert state.simulated_rebound == 0
    assert state.logits()[0, 1] == pytest.approx(.75 * (.4 + .2) + logit(.6) + .2)
    assert state.logits("regular")[0, 1] == pytest.approx(.75 * .2 + logit(.6) + .1)
    np.testing.assert_array_equal(cut.expected.previous, 0)
    np.testing.assert_array_equal(cut.expected.extra[0, -len(PLAYER):], [1., 5., 3., 0.])
    assert cut.expected.logits()[0, 1] == pytest.approx(.75 * .3 + logit(.6) + .2)
    assert state.extra[0, EXTRA.index("star_bpm")] == 2.


@pytest.mark.parametrize("original", [True, False])
@pytest.mark.parametrize("freeze,legacy", [(True, False), (False, True), (False, False)])
def test_previous_result_never_carries_over_to_game_seven(freeze, legacy, original):
    cut = _cut(original)
    f = forecast(cut, "A", "B", 1, 3, 2, freeze_rest=freeze, legacy=legacy)
    assert f.probabilities[5] == pytest.approx(1 - cut.current.probability("B", "A"))
    baseline = cut.current.without_previous() if freeze or legacy else cut.expected
    assert f.probabilities[6] == pytest.approx(baseline.probability("A", "B"))
    assert f.rebound == pytest.approx(.3 if original else 0)
    assert f.closed_form == pytest.approx(
        f.probabilities[5] + (1 - f.probabilities[5]) * expit(logit(f.probabilities[6]) + f.rebound)
    )


def test_legacy_bracket_and_1954_group_clear_previous_result():
    cut = _cut()
    day = cut.current.date
    tie = Series(0, tuple(Game(day + j, str(j), "A", "B", "A") for j in range(4)))
    series = forecast(cut, "A", "B", 0, legacy=True)
    simulated = simulate(cut, [tie], np.arange(3), legacy=True)
    assert simulated.p_champion.iloc[0] == pytest.approx(series.closed_form, abs=.015)
    state = replace(cut.current, base=replace(cut.current.base, season=1954))
    with_previous, without = (
        _round_robin(set("ABC"), [], s, np.arange(3), np.random.default_rng(SEED))
        for s in (state, state.without_previous())
    )
    np.testing.assert_array_equal(with_previous, without)


def test_exact_lengths_and_zero_simulated_rebound():
    np.testing.assert_allclose(lengths([.5] * 7), [.125, .25, .3125, .3125])
    assert lengths([.5] * 7, rebound=.35)[0] < .125
    assert lengths([.5] * 7, rebound=.35).sum() == pytest.approx(1.)


def test_rebound_enters_only_after_the_first_simulated_result():
    # 1–0 al corte. Si se pierde J2, el equipo recibe el rebote en J3.
    p = [0.6, 0.4, 0.3]
    rebound = 0.6
    expected = p[1] + (1 - p[1]) * expit(logit(p[2]) + rebound)
    assert exact(p, wins=1, rebound=rebound) == pytest.approx(expected)
    reverse = exact(1 - np.array(p), losses=1, rebound=rebound)
    assert reverse == pytest.approx(1 - expected)
    mc = draw_series(p, np.random.default_rng(SEED), wins=1, rebound=rebound)
    assert mc.mean() == pytest.approx(expected, abs=0.01)


@pytest.fixture(scope="module")
def histories(gold):
    history = PlayoffHistory.load(gold)
    context = GameContext.load(gold, history.matchups.evaluation.games)
    return HistoryV5(history, context, predict(context.games))


@pytest.mark.data
@pytest.mark.slow
def test_v5_contract_and_parity_at_every_game(histories):
    games = histories.context.games
    predictions = histories.prediction.predictions(games)
    assert set(predictions.model_version) == {MODEL_VERSION_V5, NO_HISTORY}
    assert predictions.query("season == 1947").p_home_win.eq(0.5).all()
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions)
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS_V5.validate(histories.history.matchups.evaluation.predictions())
    played = games.loc[games.season.gt(1947)]
    replay = [
        histories.at(g.season, g.game_date).current.probability(g.home_team_abbr, g.away_team_abbr, g.season_type)
        for g in played.itertuples()
    ]
    np.testing.assert_allclose(replay, predictions.loc[played.index, "p_home_win"], atol=1e-9, rtol=0)
    bubble = histories.at(2020, "2020-09-01").current
    np.testing.assert_allclose(bubble.logits(), -bubble.logits().T, atol=1e-12)


@pytest.mark.data
@pytest.mark.slow
def test_v5_playoff_objectives_and_cutoffs(histories, gold):
    games = histories.context.games
    played = games.season_complete & games.season_type.eq("playoffs") & games.season.gt(1947)
    actual = games.loc[played, "home_win"]
    new = histories.prediction.probability[played]
    old = games.loc[played, MODELS[0]]
    assert ((new - actual) ** 2).mean() < ((old - actual) ** 2).mean()
    draws = load_draws(gold)
    west = next(s for s in draws[2018] if any(g.game_id == "0041700316" for g in s.games))
    for game in west.games:
        series = series_at(histories, 2018, west, game.game_id)
        prob = series.probabilities[series.wins + series.losses]
        local = prob if game.home == series.home else 1 - prob
        assert local == pytest.approx(histories.prediction.probability[games.game_id.eq(game.game_id)].item())
    champions = dict(gold.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete").fetchall())
    original = predict(games, V5)
    with pytest.raises(ValueError):
        original.predictions(games)
    models = {"v4": histories.history, "v5": HistoryV5(histories.history, histories.context, original), "v5.1": histories}
    series, titles = _playoffs(games, draws, champions, models)
    assert len(series) == 903 and len(titles) == 79
    counts = duration_table(series)
    assert counts.loc["Real", [4, 5, 6, 7]].tolist() == [72, 112, 131, 87]
    assert counts.loc["v5.1", "χ²"] < counts.loc["v5", "χ²"]
    assert counts.loc["v5.1", 4] == pytest.approx(68.83, abs=.05)
    assert counts.loc["v5.1", 7] == pytest.approx(104.28, abs=.05)
    assert titles.season.between(1948, 2026).all()
    assert titles.query("era == 3")["Log-loss v4"].mean() == pytest.approx(1.67259, abs=0.001)
    assert titles.query("era == 3")["Log-loss v5"].mean() == pytest.approx(1.58880, abs=0.001)
    assert titles.query("era == 3")["Log-loss v5.1"].mean() < titles.query("era == 3")["Log-loss v4"].mean()
    assert series.query("era == 3")["Brier v5.1"].mean() < series.query("era == 3")["Brier v4"].mean()


@pytest.mark.data
def test_stars_and_replacements_use_the_same_cut(histories, gold):
    draws = load_draws(gold)
    cases, lists = sample_lists(gold, draws)
    table = sensitivity(cases, lists, {"v5.1": histories})
    assert len(table) == 2 * len(cases)
    for (year, team, _), tie in cases.items():
        rows = table.loc[year, team]
        base = series_at(histories, year, tie)
        p = base.closed_form if base.home == team else 1 - base.closed_form
        np.testing.assert_allclose(rows["Con jugador"], p, atol=5e-5)
        star, eighth = rows["Δ pp v5.1"]
        assert star < eighth < 0
    assert table.loc[2023, "DEN"].iloc[0]["Δ pp v5.1"] == pytest.approx(-20.35, abs=.05)
