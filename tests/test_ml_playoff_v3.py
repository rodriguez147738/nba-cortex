"""Disponibilidad y simulador de E3, incluidos los cortes que distinguen lesión y descanso."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml.game_model_v5 import COLUMNS, INDEX, Fit
from src.ml.matchups import COLUMN
from src.ml.player_availability import Participation, panel
from src.ml.playoff_series import N_SIMS
from src.ml.playoff_sim_v3 import SeriesEngine, engine, home_court, load_candidate, odds, predictions, series_paths
from src.ml.rotation_impact import SIGNALS, allocate, fit_impact, impact, season_inputs
from src.ml.schemas import GAME_PREDICTIONS_V5, PLAYOFF_ODDS


def _roster():
    return pd.DataFrame({
        "team_abbr": "A", "game_id": "old", "day_played": pd.Timestamp("2020-05-01"),
        "season_type": "playoffs", "next_phase": "playoffs", "next_id": "next", "fourth_id": "later",
        "role_mp": [38., 36., 34., 32., 30., 26., 20., 16., 12., 10.],
        "usual": 24., "reason": "played", "attendance": .8, "streak": 0, "next_played": True,
        "fourth_played": True, "mp": 1000., "production": 300., "relative_pm": 1., "assists": 85.,
        "defensive": 50., "net": 1., "bpm": [9.] + [0.] * 9, "game_score": [25.] + [10.] * 9,
        "value": np.arange(20., 10., -1),
    })


def test_minutes_and_replacement_keep_the_history_of_the_missing_player():
    rows = _roster()
    p = np.ones(10)
    full = impact(rows, p)
    p[0] = 0
    minutes = allocate(np.zeros(10, dtype=int), rows.role_mp.to_numpy(), p)
    assert minutes.sum() == pytest.approx(240.)
    assert minutes[0] == 0 and minutes.max() <= 42 and minutes[-1] > 0
    reduced = impact(rows, p)
    assert reduced.bpm.item() == 0 < full.bpm.item()
    assert reduced.change_bpm.item() == pytest.approx(-4.5)
    assert reduced.lead.item() == 10
    assert allocate(np.zeros(10, dtype=int), rows.role_mp.to_numpy(), np.zeros(10)).sum() == 0


def test_future_appearances_are_only_labels_and_differentiate_returns():
    model = Participation()
    rows = _roster().assign(streak=1, reason="unlisted")
    before = season_inputs(rows, model)
    rows["next_played"] = False
    after = season_inputs(rows, model)
    for a, b in zip(before, after, strict=True):
        pd.testing.assert_frame_equal(a[list(SIGNALS)], b[list(SIGNALS)])
    model.observe(rows)
    next_game = model.estimate(rows, postseason=True)
    later = model.estimate(rows, postseason=True, horizon=4)
    assert np.all(next_game < later)
    rest = rows.assign(season_type="regular", reason="rest", next_played=True)
    model.observe(rest)
    assert np.all(model.estimate(rest, postseason=True) > next_game)
    assert np.all(model.estimate(rows.assign(reason="suspension"), postseason=True) > next_game)


def test_offset_fit_ignores_incomplete_and_target_seasons():
    rng = np.random.default_rng(42)
    games = pd.DataFrame({"season": np.repeat(np.arange(1997, 2003), 50), "home_win": rng.random(300) < .5})
    games["season_complete"] = games.season.ne(2000)
    x = pd.DataFrame(rng.normal(size=(300, len(SIGNALS))), columns=SIGNALS)
    offset = rng.normal(size=300)
    usable = pd.Series(True, index=games.index)
    original = fit_impact(games, x, offset, usable)
    assert min(original) == 2000
    mask = games.season.ge(2000)
    games.loc[mask, "home_win"] ^= True
    offset[mask] *= -1
    x.loc[mask] += 10
    changed = fit_impact(games, x, offset, usable)
    np.testing.assert_array_equal(changed[2001], original[2001])
    assert not np.allclose(changed[2002], original[2002])


def _state():
    values = np.zeros((3, len(COLUMN)))
    fit = Fit(np.zeros(len(COLUMNS)), 1., 0., 0., True)
    return SimpleNamespace(teams=("A", "B", "C"), date=np.datetime64("2018-05-01"), fit=fit, rebound=0.,
                           extra=np.zeros((3, 6)), base=SimpleNamespace(state=values, home_rate=.5))


def test_hypothetical_home_court_uses_only_previous_regular_meetings_then_srs():
    state = _state()
    state.base.state[:, COLUMN["srs"]] = [5., 1., 3.]
    games = pd.DataFrame({
        "home_team_abbr": ["B", "A", "C", "A", "A"], "away_team_abbr": ["A", "C", "B", "B", "B"],
        "home_win": True, "game_date": pd.to_datetime(["2018-04-01"]*3 + ["2018-04-22", "2018-05-01"]),
        "season_type": ["regular"]*3 + ["playoffs", "regular"],
    })
    priority = home_court(games, state)
    assert priority[1, 0] and not priority[0, 1]
    assert priority[0, 2] and priority[2, 1]
    assert home_court(games.iloc[:0], state)[0, 1]


def test_simulated_margin_and_rebound_only_change_following_games():
    state = _state()
    simulator = SeriesEngine(state, np.zeros(3), 12.)
    schedule = [True, False, True]
    def run(wins=0, losses=0):
        return simulator.draw(0, 1, schedule, [.55, .55, .55], np.random.default_rng(42), wins, losses)

    first = run()
    last = run(1, 1)
    assert first.won.mean() == pytest.approx(.57475, abs=.015)
    assert last.won.mean() == pytest.approx(.55, abs=.015)
    state.fit.weights[INDEX["po_margin"]] = 2.
    assert (run().played == 2).sum() > (first.played == 2).sum()
    state.fit.weights[INDEX["po_margin"]] = 0.
    state.fit.weights[INDEX["elo"]] = .05
    assert (run().played == 2).sum() > (first.played == 2).sum()
    state.rebound = 10.
    assert (run().played == 2).sum() < (first.played == 2).sum()
    np.testing.assert_array_equal(run(1, 1).won, last.won)
    assert len(last.won) == N_SIMS


def test_sql_omissions_transfers_and_changes_on_the_day_do_not_leak():
    import duckdb

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE dim_season AS SELECT 2019 season, true season_complete;
            CREATE TABLE dim_player AS SELECT 9 nba_person_id, 'nine' player_id;
            CREATE TABLE fact_player_season AS
                SELECT 2019 season, 'nine' player_id, 'A' team_abbr, 'regular' season_type,
                       80 g, 2500 mp, 6 bpm, true is_season_total;
            CREATE TABLE fact_player_season_pbp AS
                SELECT 2019 season, 'nine' player_id, 'A' team_abbr, 3 net_plus_minus_per_100_poss;
            CREATE TABLE fact_team_game AS
                SELECT 2020 season, 'regular' season_type, DATE '2020-03-01' + i game_date,
                       team_abbr, 'g' || i game_id, 90 pts, 88 opp_pts
                FROM range(4) r(n), (VALUES ('A'), ('B')) t(team_abbr), LATERAL (SELECT n::int i);
            CREATE TABLE fact_player_game AS
                SELECT season, season_type, game_id, team_abbr, 9 nba_person_id, 36 AS minutes, 5 plus_minus,
                       30 pts, 10 trb, 10 ast, 1 stl, 1 blk, 20 fga, 10 fg, 10 ft, 11 fta,
                       2 tov, 2 orb, 8 drb, 3 pf
                FROM fact_team_game WHERE (game_id, team_abbr) IN (('g0','A'), ('g2','B'));
            CREATE TABLE fact_player_game_absence AS
                SELECT 2020 season, 'g3' game_id, 'B' team_abbr, 9 nba_person_id, 'suspension' category;
        """)
        before = panel(con, 2020)
        assert before.reason.tolist() == ["played", "unlisted", "played", "suspension"]
        assert before.team_abbr.tolist() == ["A", "A", "B", "B"]
        con.execute("UPDATE fact_player_game SET team_abbr='A', pts=80 WHERE game_id='g2'")
        con.execute("DELETE FROM fact_player_game_absence")
        after = panel(con, 2020)
        assert not before.next_played.iloc[1] and after.next_played.iloc[1]
        for rows, changed in zip(season_inputs(before, Participation()), season_inputs(after, Participation()),
                                 strict=True):
            pd.testing.assert_frame_equal(rows.loc[[("A", "g1")], list(SIGNALS)],
                                          changed.loc[[("A", "g1")], list(SIGNALS)])


@pytest.fixture(scope="module")
def candidate(gold):
    return load_candidate(gold)


@pytest.mark.data
@pytest.mark.slow
def test_every_postseason_game_matches_the_cut_and_bubble_is_neutral(candidate):
    h, _, _ = candidate
    games = h.reference.context.games
    frame = predictions(h)
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS_V5.validate(frame)
    po = games.loc[games.season_complete & games.season.ge(1997) & games.season_type.eq("playoffs")]
    assert len(po) == 2440
    for (year, day), group in po.groupby(["season", "game_date"]):
        state = h.at(year, day).current
        if year == 2020:
            np.testing.assert_allclose(state.logits(), -state.logits().T, atol=1e-12)
        for g in group.itertuples():
            p = state.probability(g.home_team_abbr, g.away_team_abbr)
            assert p == pytest.approx(frame.at[g.Index, "p_home_win"], abs=1e-9)
    repeat = po.loc[h.flags.loc[po.index, "repeat"]]
    assert len(repeat) > 150
    assert ((frame.loc[repeat.index, "p_home_win"] - repeat.home_win)**2).mean() < (
        (h.reference.prediction.probability[repeat.index] - repeat.home_win)**2).mean()


@pytest.mark.data
def test_missing_records_and_rests_at_playoff_cutoffs(gold, candidate):
    h, _, _ = candidate
    rows = panel(gold, 2025)
    assert not rows.duplicated(["game_id", "team_abbr", "nba_person_id"]).any()
    def before(game, player):
        record = rows.loc[rows.next_id.eq(game) & rows.player_id.eq(player)]
        return h.models[2025].estimate(record, postseason=True).item()
    assert before("0042400111", "brownja02") > .5
    assert before("0042400111", "holidjr01") > .5
    tatum = rows.loc[rows.player_id.eq("tatumja01") & rows.day_played.eq("2025-05-14")]
    assert tatum.reason.item() == "unlisted"
    assert h.models[2025].estimate(tatum, postseason=True).item() < .5


@pytest.mark.data
@pytest.mark.slow
def test_2018_start_and_from_game_agree_with_the_isolated_series(candidate):
    history, draws, scales = candidate
    table = odds(history, {2018: draws[2018]}, scales)
    with pytest.raises(SchemaError):
        PLAYOFF_ODDS.validate(table)
    start = table.loc[table["mode"].eq("start")]
    assert len(start) == 16 and start.p_champion.sum() == pytest.approx(1.)
    west = next(t for t in draws[2018] if t.games[-1].game_id == "0041700317")
    games = history.reference.context.games.query("season == 2018")
    for game in west.games[5:]:
        cut = history.at(2018, game.day)
        result = series_paths(cut, west, engine(games, cut.current, scales[2018]))
        frame = table.loc[table.from_game_id.eq(game.game_id)].set_index("team_abbr")
        assert frame.at[west.first.home, "p_finals"] == pytest.approx(result.won.mean(), abs=.025)
        assert frame.p_champion.sum() == pytest.approx(1.)
