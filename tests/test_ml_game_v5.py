"""Comparación temporal de v5, paridad de cruces y dependencia dentro de la serie."""

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError
from scipy.special import expit, logit

from src.ml.game_model import MODELS, SEED
from src.ml.game_model_v5 import COLUMNS, INDEX, predict
from src.ml.game_v5_features import PLAYER, GameContext, build_season
from src.ml.game_v5_report import _playoffs
from src.ml.matchups_v5 import HistoryV5
from src.ml.playoff_rosters import PlayoffHistory
from src.ml.playoff_series import draw_series, exact
from src.ml.playoff_sim import load_draws, series_at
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
    games = pd.DataFrame(rng.normal(size=(1200, len(COLUMNS))), columns=COLUMNS)
    games["season"] = np.repeat([2000, 2001, 2002, 2003], 300)
    games["season_complete"] = games.season.ne(2002)
    games["season_type"] = np.tile(["regular", "playoffs", "play_in"], 400)
    games["home_win"] = rng.random(len(games)) < expit(games.srs)
    games["neutral"] = False
    games["home_rate"] = 0.6
    base = predict(games)
    games.loc[games.season.ge(2002), "home_win"] ^= True
    games.loc[games.season.eq(2002), "srs"] += 500
    new = predict(games)
    assert np.isnan(base.probability[:300]).all()
    np.testing.assert_array_equal(base.probability[900:], new.probability[900:])
    fit = new.fits[2003]
    assert fit.slope == base.fits[2003].slope
    assert fit.phase_weights("regular")[INDEX["previous_series"]] == 0
    assert fit.phase_weights("playoffs")[INDEX["rest"]] == 0
    assert fit.phase_weights("playoffs")[INDEX["inactive"]] == 0
    assert fit.phase_weights("regular")[INDEX["zigzag"]] == 0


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
    series, titles = _playoffs(games, draws, champions, {"v4": histories.history, "v5": histories})
    assert len(series) == 903 and len(titles) == 79
    assert titles.season.between(1948, 2026).all()
    assert titles.query("era == 3")["Log-loss v4"].mean() == pytest.approx(1.67259, abs=0.001)
    assert titles.query("era == 3")["Log-loss v5"].mean() < titles.query("era == 3")["Log-loss v4"].mean()
    assert series.query("era == 3")["Brier v5"].mean() < series.query("era == 3")["Brier v4"].mean()
