"""T-22. Contribución absoluta, estabilidad y contraste con la revisión de la PR #33."""

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml import series_data as source
from src.ml import series_importance as model
from src.ml import series_validation as validation
from src.ml.schemas import PLAYER_SERIES, SERIES, TITLE_RUNS


def sample():
    return pd.DataFrame(
        {
            "series_id": "s",
            "season": 2016,
            "player_id": list("abcd"),
            "nba_person_id": [1, 2, 3, 4],
            "team_abbr": ["H", "H", "V", "V"],
            "opponent": ["V", "V", "H", "H"],
            "position": ["SF", "C", "C", "SF"],
            "experience": 5,
            "missing_prior": False,
            "regular_minutes": [0.0, 40.0, 1000.0, 2200.0],
            "possessions": [400.0, 200.0, 300.0, 300.0],
            "rating": [120.0, 120.0, 108.0, 108.0],
            "base": 114.0,
            "off_corrected": [8.0, -2.0, 1.0, 0.0],
            "def_b": [1.0, 0.0, 1.0, -1.0],
            "off_rapm": 0.0,
            "def_rapm": 0.0,
            "regular_off": 1.0,
            "regular_def": 0.0,
            "series_off": 1.0,
            "series_def": 0.0,
        }
    )


def check_balance(f):
    group = f.assign(o=f.impact_off * f.possessions, d=f.impact_def * f.possessions).groupby(source.TEAM)
    ratings = group[["rating", "opponent", "base"]].first()
    sums = group[["o", "d", "possessions"]].sum()
    opp = pd.MultiIndex.from_arrays([ratings.index.get_level_values(0), ratings.opponent])
    expected = ratings.base + 5 * sums.o / sums.possessions - 5 * (sums.d / sums.possessions).reindex(opp).to_numpy()
    np.testing.assert_allclose(expected, ratings.rating, atol=1e-10, rtol=0)
    assert group[["adjustment_off", "adjustment_def"]].nunique().eq(1).all().all()


def test_maintained_elite_level_can_lead_and_changes_do_not_order():
    f = sample()
    result = model.score(model.changes(f))
    np.testing.assert_allclose(result.impact, result.prior + result.adjustment_off + result.adjustment_def)
    assert result.iloc[0].player_id == "a" and result.iloc[0].prior == 9
    assert result.change.eq(0).all()
    assert (result.contribution < 0).any()
    check_balance(result)
    # Cada equipo suma 600 posesiones. Los desplazamientos opuestos conservan la media de fase.
    for field in ("off_corrected", "regular_off"):
        f[field] += [1.0, 1.0, -1.0, -1.0]
    changed = model.score(model.changes(f))
    assert changed.iloc[0].vs_expected < 0
    assert not changed.prior.equals(result.prior)
    pd.testing.assert_frame_equal(
        changed[["player_id", "impact", "contribution", "series_rank"]],
        result[["player_id", "impact", "contribution", "series_rank"]],
    )


def test_first_two_seasons_half_defensive_difference_and_ties():
    frame = sample().assign(experience=[0, 1, 2, 3], regular_def=-2.0, series_def=-2.0)
    result = model.estimate(model.changes(frame))
    np.testing.assert_allclose(result.impact_def - result.adjustment_def, [-0.5, -1.0, 1.0, -1.0])
    assert result.low_reliability.tolist() == [True, True, False, False]
    assert result.impact_margin95.iloc[0] == pytest.approx(1.96 * np.sqrt(1.9**2 + 2153 / 100))
    assert result.impact_margin95.iloc[0] == result.impact_margin95.iloc[1]
    assert result.impact_margin95.iloc[2] > result.impact_margin95.iloc[3]
    assert (result.level_margin95 >= result.impact_margin95).all()
    check_balance(result)
    assert model.tied(10, 9, 3, 4)
    assert not model.tied(12, 6, 3, 4)
    assert not model.tied(5, 0, 3, 4)


def test_transfer_compares_same_team_and_preserves_shrinkage():
    # El margen es el único predictor, con pendiente uno en los dos lados.
    regular = pd.DataFrame({"season": 2001, "player_id": list("abc"), "net": [-6.0, 0.0, 6.0]}).assign(
        mp=1800, pos="C", experience=2, **dict.fromkeys(source.STATS, 0.0)
    )
    regular["obpm"] = regular["dbpm"] = regular.net
    participants = pd.DataFrame({"season": 2001, "player_id": "a", "team_abbr": ["X", "Y"], "regular_net": [6.0, -6.0]})
    models, ref = model.box_inputs(regular, participants)
    series = model.box_value(models[2001], np.zeros((2, 11)), participants.regular_net)
    np.testing.assert_allclose(ref[["regular_off", "regular_def"]], 0.9 * series + 0.1 * model.FALLBACK)
    assert ref.iloc[0].regular_off == pytest.approx(5.3)


def test_opponent_strength_before_centering_uses_opposite_side_and_playing_time():
    f = sample().assign(off_corrected=[3.0, 0.0, 0.0, 0.0], def_b=[0.0, 0.0, 1.0, 3.0])
    adjusted = model.changes(f, adjust_rival=True)
    np.testing.assert_allclose(adjusted.raw_off, [1.66, 1.66, 0, 0])
    np.testing.assert_allclose(adjusted.raw_def, [0, 0, 0.41, 0.41])
    np.testing.assert_allclose(adjusted.change_off, [0.83, 0.83, -0.83, -0.83])
    np.testing.assert_allclose(adjusted.change_def, [-0.205, -0.205, 0.205, 0.205])


def test_temporal_box_coefficients_minimum_minutes_and_clipping():
    rng = np.random.default_rng(42)
    frame = pd.DataFrame(rng.normal(size=(90, 14)), columns=[*source.STATS, "net", "obpm", "dbpm"])
    frame["mp"] = rng.integers(500, 2500, len(frame))
    frame["season"] = np.repeat(np.arange(1997, 2006), 10)
    frame.loc[0, "mp"] = 499
    beta = model.box_coefficients(frame, 2003)
    np.testing.assert_array_equal(model.box_coefficients(frame, 1997), model.box_coefficients(frame, 2002))
    frame.loc[(frame.season >= 2003) | (frame.mp < 500), "obpm"] = 1e6
    np.testing.assert_array_equal(beta, model.box_coefficients(frame, 2003))
    assert not np.allclose(beta, model.box_coefficients(frame, 2004))
    limits = np.zeros((13, 2))
    limits[-1] = 100
    np.testing.assert_array_equal(model.box_value(limits, np.zeros((2, 11)), [-1, 1]), [[-15, -10], [20, 12]])


def test_missing_prior_and_regular_defaults_and_position():
    f = sample()[["player_id", "season", "possessions", "team_abbr", "opponent", "series_id"]].assign(
        **dict.fromkeys(source.STATS, 0.0), series_net=0.0, playoff_pos="C-F", previous_seasons=2
    )
    regular = pd.DataFrame(
        columns=[*model.KEY, "team_abbr", "regular_minutes", "pos", "regular_off", "regular_def", "experience"]
    )
    prior = pd.DataFrame(columns=[*model.KEY, "off_corrected", "off_rapm", "def_rapm", "def_b", "def_a"])
    result = model.components(f, ({2016: np.zeros((13, 2))}, regular), prior)
    assert result.missing_prior.all() and result.position.eq("C").all()
    assert result.regular_minutes.eq(0).all()
    for col in ("off_corrected", "regular_off", "off_rapm"):
        assert result[col].eq(-1).all()
    for col in ("def_b", "regular_def", "def_rapm"):
        assert result[col].eq(-0.5).all()


def test_both_invalid_flags_and_points_without_possessions_are_kept():
    data = pd.DataFrame(
        {
            "game_id": ["g1", "g1", "g2"],
            "home_team_abbr": "H",
            "away_team_abbr": "A",
            "home_pts": [2, 1, 4],
            "away_pts": [1, 0, 0],
            "home_poss": [1, 0, 2],
            "away_poss": [1, 0, 2],
            "game_validated": [True, False, False],
            "possessions_validated": [True, False, True],
        }
    )
    for side in ("home", "away"):
        for i in range(1, 6):
            data[f"{side}_player_{i}"] = f"{side}{i}"
    teams, players = source.on_court(data)
    assert teams.points.sum() == 8 and teams.own_poss.sum() == 6
    home = players[players.player_id == "home3"]
    assert home.points.sum() == 7 and home.opponent_points.sum() == 1
    assert home.own_poss.sum() == 3


def test_comparison_uses_all_series_games_including_absences():
    players = pd.DataFrame({"series_id": ["a", "b"], "games": [4, 5], "contribution": [52, 70], "margin95": [12, 14]})
    players = players.assign(team_possessions=[400.0, 700.0], contribution_level_margin95=[16.0, 21.0])
    series = pd.DataFrame({"series_id": ["b", "a"], "games": [7, 4]})
    result = model.comparison_metrics(players, series)
    assert result.contribution_per_game.tolist() == [13, 10]
    assert result.margin95_per_game.tolist() == [3, 2]
    assert result.contribution_per100_team.tolist() == [13, 10]


def test_team_scale_is_invariant_to_pace():
    f = sample().assign(team_possessions=500.0)
    series = pd.DataFrame({"series_id": ["s"], "games": [5]})
    normal = model.comparison_metrics(model.estimate(model.changes(f)), series)
    fast = f.assign(possessions=2 * f.possessions, team_possessions=2 * f.team_possessions)
    doubled = model.comparison_metrics(model.estimate(model.changes(fast)), series)
    np.testing.assert_allclose(doubled.contribution_per100_team, normal.contribution_per100_team)
    np.testing.assert_allclose(doubled.contribution_per_game, 2 * normal.contribution_per_game)


def test_difficulty_depends_on_play_not_round_and_separates_pregame_context():
    teams = pd.DataFrame({"season": 2019, "team_abbr": ["H", "A", "B"], "srs": [0, 1, 2], "win_pct": [0.5, 0.6, 0.7]})
    series = pd.DataFrame(
        {
            "series_id": list("abcd"),
            "season": 2019,
            "winner_abbr": "H",
            "loser_abbr": "B",
            "first_home": "B",
            "round_num": [1, 2, 3, 4],
            "games": [7, 4, 4, 4],
            "games_with_box": [7, 4, 4, 4],
            "winner_wins": 4,
            "loser_wins": [3, 0, 0, 0],
            "close_games": [0, 2, 0, 0],
        }
    )
    result = model.series_table(series, teams)
    np.testing.assert_allclose(result.winner_pre_difficulty, 1)
    np.testing.assert_allclose(result.loser_pre_difficulty, 0)
    np.testing.assert_allclose(result.series_difficulty, [1.75, 1.375, 1.25, 1.25])
    assert result.title_weight.mean() == pytest.approx(1.0)
    assert result.title_weight.idxmax() == 0
    other = model.series_table(series.assign(winner_abbr="B", loser_abbr="H"), teams)
    np.testing.assert_allclose(other.loser_pre_difficulty, result.winner_pre_difficulty)
    best_of_five = result.iloc[[0]].assign(winner_wins=3, loser_wins=2, games=5)
    assert model.observed_difficulty(best_of_five).iloc[0] == pytest.approx(result.series_difficulty.iloc[0])
    neutral = model.series_table(series.assign(season=2020), teams.assign(season=2020))
    np.testing.assert_allclose(neutral.winner_pre_difficulty, 0.9)
    np.testing.assert_allclose(neutral.loser_pre_difficulty, 0.1)
    players = pd.DataFrame(
        {
            "series_id": ["a", "d"],
            "team_abbr": "H",
            "season": 2019,
            "player_id": ["x", "y"],
            "nba_person_id": [1, 2],
            "contribution": [70.0, 48.0],
            "team_possessions": [700.0, 400.0],
            "contribution_level_margin95": 15.0,
            "margin95": 10.0,
        }
    )
    runs = model.title_runs(model.comparison_metrics(players, result), result)
    assert runs.iloc[0].player_id == "x"
    np.testing.assert_allclose(runs.unweighted_per100_team, [2.5, 3.0])
    assert runs.iloc[0].weighted_importance == pytest.approx(10 * 1.75 / (1.75 + 1.375 + 2 * 1.25))


def test_known_impact_simulation_reports_coverage():
    values = validation.coverage()
    assert 0.93 < values["contribution"] < 0.97
    assert 0.93 < values["level"] < 0.97


@pytest.mark.data
def test_full_series_reference_tables_and_diagnostics(gold):
    data = source.load(gold)
    assert len(data.games) == 2440 and data.games.series_id.nunique() == 450
    assert len(data.stints) == 76178
    assert data.stints.loc[~data.stints.game_validated | ~data.stints.possessions_validated, "game_id"].nunique() == 8
    games = source.game_inputs(data)
    assert games[0].points.sum() == data.stints.home_pts.sum() + data.stints.away_pts.sum()
    agg = source.aggregate(games, data.teams)
    box = model.box_inputs(data.regular, agg, legacy=True)
    frame = model.components(agg, box, data.prior, legacy=True)
    np.testing.assert_allclose(model.deviation_fit(frame), [3.02465913, 1782.35323082], atol=1e-6)
    prototype = model.score(frame, young=False)
    finals = data.series[data.series.round_num.eq(4)]
    rows = prototype[prototype.series_id.isin(finals.series_id)].set_index(model.KEY)
    for key, expected in [
        ((1997, "jordami01"), [452, 9.71, 8.56, 8.25, 0.92, -0.25, 10.38, 56.0]),
        ((2004, "onealsh01"), [381, 7.69, 4.17, 2.92, 0.19, 0.72, 8.60, 40.4]),
        ((2015, "jamesle01"), [528, 10.59, 6.48, 5.56, -0.19, 0.05, 10.45, 65.8]),
        ((2015, "curryst01"), [494, 10.03, 9.73, 4.90, -4.09, -0.05, 5.89, 39.0]),
        ((2016, "jamesle01"), [555.5, 10.83, 7.12, 11.21, 4.78, -0.33, 15.28, 96.0]),
        ((2023, "jokicni01"), [390, 14.18, 10.06, 9.76, 0.48, -0.17, 14.49, 64.3]),
        ((2026, "wembavi01"), [378.5, 13.29, 10.35, 6.18, -3.02, -0.21, 10.06, 45.6]),
    ]:
        r = rows.loc[key]
        actual = [
            r.possessions,
            r.prior,
            r.regular_off + r.regular_def,
            r.series_off + r.series_def,
            r.change,
            r.adjustment_off + r.adjustment_def,
            r.impact,
        ]
        np.testing.assert_allclose(actual, expected[:-1], atol=0.005, rtol=0)
        assert r.contribution == pytest.approx(expected[-1], abs=0.05)
    mvp = gold.execute("SELECT season,player_id FROM fact_finals_mvp WHERE season BETWEEN ? AND ?", source.YEARS).df()
    stints = data.stints.merge(data.games[["game_id", "series_id"]], on="game_id", validate="m:1")
    stats = validation.checks(prototype, data.series, mvp, stints)
    np.testing.assert_allclose(stats["within_pct_ci"], [-0.909, -1.019, -0.803], atol=0.0005)
    assert round(stats["slope"], 2) == 0.98 and round(stats["margin_error_sd"], 1) == 2.7
    assert stats["changed_adjustment"] == 27 and stats["changed_old_unadjusted"] == 60
    assert stats["mvp_top1"] == 25 and stats["mvp_top2"] == 27
    assert stats["stars_top1"] == 76 and stats["stars"] == 120
    held = validation.held_out_players(games, data.teams, box, data.prior, frame, legacy=True)
    np.testing.assert_allclose(validation.within_game(stints, held, by_game=True), [0.678, 0.563, 0.802], atol=0.0005)
    assert data.series.loc[data.series.season >= 1997, "close_games"].sum() == 653
    first_home = data.series.set_index("series_id").first_home
    assert first_home["2016-R4-CLE-GSW"] == "GSW"
    # En 2016 J1 y J7 se jugaron en la misma cancha. En 2015 J6 fue en Cleveland.
    assert first_home["2015-R4-GSW-CLE"] == "GSW"
    box = model.box_inputs(data.regular, agg)
    current = model.components(agg, box, data.prior)
    assert ((frame.regular_off - current.regular_off).abs() > 1e-9).sum() == 738
    np.testing.assert_allclose(model.deviation_fit(current), [2.80837, 1770.87997], atol=0.00001, rtol=0)
    held = validation.held_out_players(games, data.teams, box, data.prior, current)
    # Validar el cálculo vectorizado contra la eliminación física de un solo partido.
    sid = "2016-R4-CLE-GSW"
    game = data.games.loc[data.games.series_id.eq(sid) & data.games.game_number.eq(7), "game_id"].item()
    without = tuple(g[g.game_id != game] for g in games)
    reduced = model.components(source.aggregate(without, data.teams), box, data.prior)
    expected = reduced[reduced.series_id.eq(sid) & reduced.possessions.gt(0)].set_index("player_id")
    evaluated = held[held.game_id.eq(game)].set_index("player_id")
    for role in ("off", "def"):
        delta = evaluated[f"impact_{role}"] - evaluated[f"prior_{role}"]
        np.testing.assert_allclose(delta, expected[f"change_{role}"].reindex(delta.index, fill_value=0), atol=1e-10)
    np.testing.assert_allclose(validation.within_game(stints, held, by_game=True), [0.681, 0.565, 0.804], atol=0.0005)
    full = model.score(current)
    check_balance(full)
    tables = model.tables(full, data.series, data.teams)
    series = SERIES.validate(tables["series"])
    players = PLAYER_SERIES.validate(tables["player_series"])
    titles = TITLE_RUNS.validate(tables["title_runs"])
    james = players.set_index(["series_id", "player_id"]).loc[("2016-R4-CLE-GSW", "jamesle01")]
    assert james.plus_minus == 26
    assert james.on_off == pytest.approx(27.295, abs=0.0005)
    assert james.v1_contribution == pytest.approx(87.051, abs=0.0005)
    pm = gold.execute(
        """SELECT series_id,player_id,sum(plus_minus) AS box_pm
        FROM fact_player_game JOIN fact_game USING (game_id)
        WHERE fact_game.season_type='playoffs' AND fact_game.season BETWEEN ? AND ? GROUP BY ALL""",
        source.YEARS,
    ).df()
    paired = players.merge(pm, on=["series_id", "player_id"], how="left", validate="1:1")
    assert paired.plus_minus.eq(paired.box_pm).mean() == pytest.approx(0.998, abs=0.0005)
    assert (~players.loc[players.series_rank.eq(2), "tied_first"]).sum() == 81
    assert players.query("series_rank == 1 and v1_rank != 1").shape[0] == 67
    assert titles.set_index(model.KEY).at[(2016, "jamesle01"), "weighted_importance"] == pytest.approx(12.98, abs=0.005)
    refs = players[players.series_id.isin(finals.series_id)].set_index(model.KEY)
    for key, expected in [
        ((1997, "jordami01"), [1.15, 10.66, 57.23, 11.24, 3.46, 5.14]),
        ((2002, "onealsh01"), [6.45, 15.91, 55.79, 15.31, 3.37, 5.55]),
        ((2004, "onealsh01"), [0.72, 8.89, 41.49, 9.51, 3.44, 5.33]),
        ((2015, "jamesle01"), [0.59, 10.83, 67.75, 11.88, 3.65, 5.17]),
        ((2015, "curryst01"), [-4.15, 6.23, 40.67, 7.13, 3.40, 4.91]),
        ((2016, "jamesle01"), [5.34, 15.51, 97.26, 15.11, 3.39, 4.75]),
        ((2023, "jokicni01"), [0.75, 14.65, 64.95, 14.29, 3.39, 5.21]),
        ((2026, "wembavi01"), [-2.99, 10.41, 46.99, 10.03, 3.24, 4.98]),
    ]:
        r = refs.loc[key]
        np.testing.assert_allclose(
            [
                r.change,
                r.impact,
                r.contribution,
                r.contribution_per100_team,
                r.margin95_per100_team,
                r.level_margin95_per100_team,
            ],
            expected,
            atol=0.005,
            rtol=0,
        )
    assert len(players) == 10985 and not players.duplicated(["series_id", "nba_person_id"]).any()
    absent = players[players.games < players.series_games]
    assert len(absent) > 0
    expected_games = absent.series_id.map(data.games.groupby("series_id").size())
    np.testing.assert_allclose(absent.contribution_per_game, absent.contribution / expected_games)
    np.testing.assert_allclose(absent.impact, full.loc[absent.index, "impact"])
    assert len(series) == 450 and series.method.eq("rapm-box").all()
    assert series.title_weight.count() == 120 and titles.season.nunique() == 30
    assert titles.groupby("season")["rank"].min().eq(1).all()
    path = series.dropna(subset=["title_weight"])
    assert set(path.loc[path.groupby("season").title_weight.idxmax()].round_num) == {1, 2, 3, 4}
    assert players.loc[players.player_id.eq("wembavi01") & players.season.eq(2026), "experience"].eq(2).all()
    for field in ("prior", "change", "contribution", "impact_margin95", "level_margin95_per100_team"):
        bad = players.copy()
        bad.loc[0, field] += 1
        with pytest.raises(SchemaError):
            PLAYER_SERIES.validate(bad)
