"""Validación por temporada y cortes estrictos en la fecha del partido."""

import duckdb
import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml.game_model import BASELINE, FEATURES, KEYS, MODELS, block_predictions, evaluate, game_features
from src.ml.schemas import GAME_PREDICTIONS, MODEL_VERSION, NO_HISTORY


@pytest.fixture
def schedule():
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE dim_season AS
            SELECT year::BIGINT AS season, 3 AS era, year <> 2002 AS season_complete
            FROM range(1999, 2003) AS seasons(year);
            CREATE TABLE fact_game AS
            SELECT season, season || '-' || n AS game_id,
                   make_date(season, 1, least(n, 5)::INT) AS game_date,
                   IF(n < 4, 'regular', 'playoffs') AS season_type,
                   1::BIGINT AS home_franchise_id, 2::BIGINT AS away_franchise_id,
                   'A' AS home_team_abbr, 'B' AS away_team_abbr,
                   n % 2 = 1 AS home_win, IF(home_win, 110, 95) AS home_pts, 100 AS away_pts
            FROM dim_season CROSS JOIN range(1, 7) AS games(n);
            CREATE TABLE fact_team_game AS
            SELECT game_id, season, season_type, game_date, is_home,
                   IF(is_home, home_franchise_id, away_franchise_id) AS franchise_id,
                   is_home = home_win AS win, IF(is_home, home_pts, away_pts) AS pts,
                   IF(is_home, away_pts, home_pts) AS opp_pts,
                   40 AS fg, 85 AS fga, 20 AS fta, 10 AS orb, 44 AS trb, 20 AS ast,
                   8 AS stl, 3 AS blk, 12 AS tov, 10 AS fg3, 25 AS fg3a, 34 AS drb, 15 AS pf,
                   15 AS ft, []::VARCHAR[] AS filled_from_players
            FROM fact_game CROSS JOIN (VALUES (true), (false)) AS sides(is_home);
            CREATE TABLE fact_player_game AS
            SELECT season, season_type, game_id, franchise_id, franchise_id * 100 + player AS nba_person_id,
                   IF(player = 1, 30, 8) AS pts, 4 AS trb, 3 AS ast, 1 AS stl, 0 AS blk,
                   10 AS fga, 5 AS fg, 2 AS fta, 2 AS ft, 1 AS tov
            FROM fact_team_game CROSS JOIN range(1, 4) AS players(player)
            WHERE NOT (game_id = '2000-3' AND franchise_id = 1 AND player = 1);
            CREATE TABLE fact_player_game_absence AS
            SELECT '2000-3' AS game_id, 1 AS franchise_id, category, 'inactive' AS status,
                   IF(category = 'injury_illness', 101, 2000 + row_number() OVER ()) AS nba_person_id
            FROM (VALUES ('injury_illness'), ('personal'), ('suspension'), ('not_with_team'),
                         ('coach_decision'), ('unknown'), ('rest')) AS categories(category)
        """)
        yield db


def test_strictly_previous_games_and_absences(schedule):
    before = game_features(schedule)
    year = before.set_index("game_id")
    assert year.at["2000-3", "absences"] == 0
    assert year.at["2000-4", "absences"] == 4
    assert year.at["2000-5", "absences"] == 0
    assert year.at["2000-4", "margin"] == pytest.approx(30 / 13)
    assert year.at["2000-4", "po_margin"] == 0
    assert year.at["2000-5", "po_margin"] == pytest.approx(-10 / 11)
    assert year.at["2000-5", "margin"] == year.at["2000-4", "margin"]
    assert year.at["2000-5", "po_margin"] == year.at["2000-6", "po_margin"]

    schedule.execute("""
        UPDATE fact_game SET home_win = NOT home_win, home_pts = away_pts, away_pts = home_pts
        WHERE game_date >= DATE '2000-01-04';
        UPDATE fact_team_game SET win = NOT win, pts = opp_pts, opp_pts = pts, fg = 20
        WHERE game_date >= DATE '2000-01-04';
        UPDATE fact_player_game SET pts = pts + 50 WHERE game_id >= '2000-4' AND franchise_id = 1;
        INSERT INTO fact_player_game_absence VALUES ('2000-4', 2, 'injury_illness', 'inactive', 999)
    """)
    after = game_features(schedule)
    cutoff = before.game_date <= pd.Timestamp("2000-01-04")
    inputs = [*FEATURES, "home_rate"]
    pd.testing.assert_frame_equal(before.loc[cutoff, inputs], after.loc[cutoff, inputs])
    pd.testing.assert_frame_equal(
        evaluate(before).games.loc[cutoff, [BASELINE, *MODELS]], evaluate(after).games.loc[cutoff, [BASELINE, *MODELS]]
    )
    assert after.set_index("game_id").at["2000-5", "absences"] == -1


def test_season_checked_fills_are_equivalent_to_missing_even_in_playoffs(schedule):
    schedule.execute("""
        UPDATE fact_team_game SET fga = NULL, fta = NULL, orb = NULL, trb = NULL,
               ast = NULL, stl = NULL, blk = NULL WHERE game_id = '2000-1' AND is_home
    """)
    original = game_features(schedule)
    schedule.execute("""
        UPDATE fact_team_game SET fga = 98, fta = 30, orb = 15, trb = 50, ast = 27, stl = 12, blk = 8,
               filled_from_players = ['fga','fta','orb','trb','ast','stl','blk']
        WHERE game_id = '2000-1' AND is_home
    """)
    filled = game_features(schedule)
    pd.testing.assert_frame_equal(original, filled)
    pd.testing.assert_frame_equal(evaluate(original).games[MODELS], evaluate(filled).games[MODELS])
    # Los mismos números, si proceden de la fuente, sí deben llegar a las ventanas.
    schedule.execute("UPDATE fact_team_game SET filled_from_players = [] WHERE game_id = '2000-1'")
    source = game_features(schedule)
    for game_id in ["2000-2", "2000-4"]:
        row = source.loc[source.game_id.eq(game_id)].iloc[0]
        assert row.shooting < 0 and row.rebounds > 0 and row.assists > 0 and row.stops > 0
        assert row.off_rtg != filled.loc[filled.game_id.eq(game_id), "off_rtg"].item()


def test_made_shots_and_unmarked_stats_survive_partial_fill(schedule):
    schedule.execute("""
        UPDATE fact_team_game SET fg = 44, fg3 = 12, ft = 10, ast = 28, trb = 50,
               filled_from_players = ['fg','fg3','ft','trb']
        WHERE game_id = '2000-1' AND is_home
    """)
    games = game_features(schedule).set_index("game_id")
    assert games.at["2000-2", "shooting"] == pytest.approx(4 / 85)
    assert games.at["2000-2", "threes"] == 2
    assert games.at["2000-2", "assists"] == 8
    assert games.at["2000-2", "rebounds"] == 0


@pytest.mark.parametrize("stat", ["fga", "fta", "orb"])
def test_single_season_checked_component_invalidates_paired_possessions(schedule, stat):
    schedule.execute(
        "UPDATE fact_team_game SET filled_from_players = [?] WHERE game_id = '2000-1' AND is_home", [stat]
    )
    games = game_features(schedule).set_index("game_id")
    assert games.at["2000-2", "off_rtg"] == games.at["2000-2", "def_rtg"] == 0
    assert games.at["2000-3", "off_rtg"] == pytest.approx(-500 / (85 + 0.44 * 20 - 10 + 12))


def test_absent_star_weighs_more_than_reserve_and_returns_to_rotation(schedule):
    star = game_features(schedule).set_index("game_id")
    assert star.at["2000-3", "missing_impact"] == 0
    assert star.at["2000-4", "missing_impact"] > 0
    assert star.at["2000-4", "rotation"] < 0
    assert star.at["2000-5", "missing_impact"] == 0
    schedule.execute("""
        UPDATE fact_player_game_absence SET nba_person_id = 102 WHERE category = 'injury_illness';
        UPDATE fact_player_game SET nba_person_id = 101, pts = 30
        WHERE game_id = '2000-3' AND nba_person_id = 102
    """)
    bench = game_features(schedule).set_index("game_id")
    assert bench.at["2000-4", "absences"] == star.at["2000-4", "absences"]
    assert 0 < bench.at["2000-4", "missing_impact"] < star.at["2000-4", "missing_impact"]
    assert bench.at["2000-4", "rotation"] > star.at["2000-4", "rotation"]
    schedule.execute("UPDATE fact_player_game_absence SET category = 'coach_decision'")
    technical = game_features(schedule).set_index("game_id")
    assert technical.at["2000-4", "missing_impact"] == 0
    assert technical.at["2000-4", "rotation"] > bench.at["2000-4", "rotation"]


def test_prior_ratings_use_paired_possessions_and_freeze_at_playoffs(schedule):
    schedule.execute("UPDATE fact_team_game SET orb = NULL WHERE game_id = '2000-2' AND is_home")
    games = game_features(schedule).set_index("game_id")
    possessions = 85 + 0.44 * 20 - 10 + 12
    assert games.at["2000-1", "off_rtg"] == 0
    assert games.at["2000-3", "off_rtg"] == pytest.approx(100 * 10 / possessions)
    assert games.at["2000-3", "def_rtg"] == pytest.approx(-100 * 10 / possessions)
    assert games.at["2000-2", "srs"] == pytest.approx(20 / 12)
    for column in ["off_rtg", "def_rtg", "srs", "recent_margin"]:
        assert games.at["2000-4", column] == games.at["2000-6", column]


def test_recent_margin_excludes_games_outside_window_and_same_day():
    from src.ml.game_context import schedule_strength

    games = pd.DataFrame({
        "season": 2016, "season_type": "regular", "game_date": [*range(12), 11],
        "home_franchise_id": 1, "away_franchise_id": 2,
        "home_pts": [150] + [105] * 10 + [120, 110], "away_pts": 100,
    })
    features = schedule_strength(games)
    assert features.recent_margin.iloc[-2:].tolist() == [10, 10]
    assert features.srs.iloc[-2] == features.srs.iloc[-1]


def test_falling_home_rate_lowers_next_season_forecast(schedule):
    def forecast():
        games = game_features(schedule)
        # Aislar la localía con rivales idénticos y la misma temporada de prueba.
        games.loc[:, list(FEATURES)] = 0
        return evaluate(games).games.query("season == 2002 and season_type == 'regular'")

    before = forecast()
    schedule.execute("""
        UPDATE fact_game SET home_win = NOT home_win
        WHERE season IN (2000, 2001) AND season_type = 'regular'
    """)
    after = forecast()
    assert (after[MODELS].mean() < before[MODELS].mean()).all()
    assert after[BASELINE].eq(7 / 18).all()  # 3 + 2 + 2 victorias en los 18 partidos previos


def test_neutral_venue_with_equal_teams(schedule):
    schedule.execute("""
        UPDATE dim_season SET season = 2020 WHERE season = 2001;
        UPDATE fact_game SET season = 2020, game_date = DATE '2020-07-28' + day(game_date)::INT
        WHERE season = 2001;
        UPDATE fact_team_game SET season = 2020, game_date = DATE '2020-07-28' + day(game_date)::INT
        WHERE season = 2001;
        UPDATE fact_player_game SET season = 2020 WHERE season = 2001
    """)
    games = game_features(schedule)
    bubble = games.season.eq(2020)
    assert games.loc[bubble, "neutral"].tolist() == [False, True, True, True, True, True]
    games.loc[:, list(FEATURES)] = 0
    results = evaluate(games).games
    assert (results.loc[bubble & ~games.neutral, MODELS] > 0.5).all().all()
    np.testing.assert_allclose(results.loc[games.neutral, MODELS], 0.5, atol=1e-10)


def test_daily_rate_excludes_same_day_and_postseason(schedule):
    schedule.execute("UPDATE fact_game SET game_date = DATE '2000-01-02' WHERE game_id = '2000-3'")
    rates = game_features(schedule).set_index("game_id").home_rate
    assert rates["2000-2"] == rates["2000-3"]
    assert rates["2000-4"] == rates["2000-6"]
    schedule.execute("UPDATE fact_game SET home_win = FALSE WHERE season = 2000 AND game_date >= DATE '2000-01-02'")
    changed = game_features(schedule).set_index("game_id").home_rate
    assert changed["2000-3"] == rates["2000-3"]
    assert changed["2000-4"] < rates["2000-4"]


def test_future_season_and_incomplete_labels_never_train_or_score(schedule):
    # Una temporada incompleta intermedia delata su uso incluso en el último ajuste.
    schedule.execute("UPDATE dim_season SET season_complete = season <> 2000")
    games = game_features(schedule)
    baseline = evaluate(games)
    games.loc[games.season.eq(2000), "home_win"] = True
    altered = evaluate(games)
    pd.testing.assert_frame_equal(baseline.predictions(), altered.predictions())
    pd.testing.assert_frame_equal(baseline.metrics(), altered.metrics())
    assert baseline.scored.season.unique().tolist() == [2001, 2002]
    assert baseline.metrics().Partidos.to_dict() == {("E3", name): 12 for name in [BASELINE, *MODELS]}
    assert baseline.predictions().query("season == 1999").p_home_win.eq(0.5).all()
    assert baseline.games.loc[games.season == 2000, MODELS].notna().all().all()
    assert games.loc[games.season == 2001, "prior"].eq(0).all()
    schedule.execute("UPDATE fact_game SET home_win = FALSE WHERE season = 2000")
    rebuilt = game_features(schedule)
    assert rebuilt.loc[rebuilt.season.eq(2001), "home_rate"].equals(games.loc[games.season.eq(2001), "home_rate"])
    games.loc[games.season.eq(2001), "home_win"] = False
    pd.testing.assert_frame_equal(
        baseline.games.loc[games.season == 2001, MODELS],
        evaluate(games).games.loc[games.season == 2001, MODELS],
    )


def test_prediction_contract(schedule):
    predictions = evaluate(game_features(schedule)).predictions()
    assert list(predictions) == KEYS + ["p_home_win", "model_version"]
    first = predictions.season.eq(1999)
    assert predictions.loc[first, "model_version"].eq(NO_HISTORY).all()
    assert predictions.loc[~first, "model_version"].eq(MODEL_VERSION).all()
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(p_home_win=0.6))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(model_version="game-logit-v1"))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(p_home_win=1.1))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(pd.concat([predictions, predictions]))


def test_block_comparison_keeps_v2_independent_of_new_inputs(schedule):
    games = game_features(schedule)
    baseline = evaluate(games)
    variants = block_predictions(baseline)
    assert variants.index.equals(baseline.scored.index)
    assert variants.notna().all().all()
    games["rotation"] = 0.0
    changed = block_predictions(evaluate(games))
    pd.testing.assert_series_equal(variants["v2"], changed["v2"])
    np.testing.assert_allclose(changed["Rotación disponible"], changed["v2"])


@pytest.mark.data
def test_historical_fills_available_by_match_date(gold):
    from src.ml.game_context import TEAM_GAMES_AS_OF

    # Gold identifica cada celda recuperada. Solo los anotados se verifican en el partido.
    counts = gold.execute(f"""
        WITH filled AS (
            SELECT game_id, franchise_id, unnest(filled_from_players) AS stat
            FROM fact_team_game
        ), usable AS (
            UNPIVOT ({TEAM_GAMES_AS_OF})
            ON fg, fg3, ft, fga, fg3a, fta, orb, drb, trb, ast, stl, blk, pf
            INTO NAME stat VALUE amount
        )
        SELECT stat, count(*) AS recovered, count(amount) AS available
        FROM filled LEFT JOIN usable USING (game_id, franchise_id, stat)
        GROUP BY stat
    """).fetchall()
    assert {stat for stat, _, available in counts if available} == {"fg", "fg3", "ft"}
    assert all(available in (0, recovered) for _, recovered, available in counts)


@pytest.mark.data
@pytest.mark.slow
def test_gold_walk_forward_and_report(gold, tmp_path, monkeypatch):
    from src.ml import game_model, game_report

    path = tmp_path / "predictions.parquet"
    monkeypatch.setattr(game_model, "OUTPUT", path)
    result = game_model.run()
    predictions = GAME_PREDICTIONS.validate(pd.read_parquet(path))
    expected = gold.execute("""
        SELECT game_id, season, season_type, home_franchise_id, away_franchise_id, season_complete
        FROM fact_game JOIN dim_season USING (season) ORDER BY season, game_date, game_id
    """).df()
    pd.testing.assert_frame_equal(predictions[KEYS], expected[KEYS])
    first = expected.season.eq(1947)
    assert predictions.loc[first, "model_version"].eq(NO_HISTORY).all()
    assert predictions.loc[first, "p_home_win"].eq(0.5).all()
    assert predictions.loc[~first, "model_version"].eq(MODEL_VERSION).all()
    evaluation = expected.season_complete & (expected.season > expected.season.min())
    assert set(result.scored.game_id) == set(expected.loc[evaluation, "game_id"])
    assert np.isfinite(result.games[list(FEATURES)].to_numpy(dtype=float)).all()
    assert result.games.loc[result.games.era.lt(3), "absences"].eq(0).all()
    assert result.games.loc[result.games.era.eq(3), "absences"].ne(0).any()
    assert result.games.loc[result.games.era.lt(3), ["rotation", "missing_impact"]].eq(0).all().all()
    west = result.games.set_index("game_id")
    # La baja de Chris Paul en el sexto encuentro se conoce en el séptimo.
    assert west.at["0041700316", "missing_impact"] == 0
    assert west.at["0041700317", "missing_impact"] > 0
    assert result.scored[MODELS].apply(lambda col: col.between(0, 1).all()).all()
    bubble = result.games.loc[result.games.neutral]
    assert bubble.season_type.value_counts().to_dict() == {"regular": 88, "play_in": 1, "playoffs": 83}
    assert bubble.home_rate.eq(0.5).all()
    annual = game_report.annual_calibration(result)
    assert annual.index.max() == result.importance_season
    recent = annual.loc[list(range(2021, 2027))]
    assert recent[MODELS].sub(recent.Real, axis=0).abs().max().max() < 0.02
    metrics = game_report.metrics_table(result)
    reference = metrics.xs(BASELINE, level="Modelo")
    assert reference.index.tolist() == ["E0", "E1", "E2", "E3"]
    assert reference.Partidos.sum() == evaluation.sum()
    np.testing.assert_allclose(reference.Brier, [0.223, 0.224, 0.231, 0.244], atol=0.0005)
    assert result.metrics().loc[("E3", MODELS[0]), "Brier"] <= 0.209142
    assert np.isfinite(metrics.to_numpy()).all()
    assert len(game_report.examples(result)) == 4
    assert result.importance_season == expected.loc[evaluation, "season"].max()
    assert np.isfinite(result.importance.to_numpy()).all()
