"""Validación por temporada y cortes estrictos en la fecha del partido."""

import duckdb
import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml.game_context import rotation_snapshots, schedule_strength
from src.ml.game_model import BASELINE, FEATURES, KEYS, MODELS, block_predictions, evaluate, game_features
from src.ml.schemas import GAME_PREDICTIONS, MODEL_VERSION, NO_HISTORY


@pytest.fixture
def schedule():
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE dim_season AS
            SELECT year::BIGINT AS season, 3 AS era, year <> 2002 AS season_complete
            FROM (VALUES (1947), (2000), (2001), (2002)) AS seasons(year);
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
                   IF(is_home, away_pts, home_pts) AS opp_pts
            FROM fact_game CROSS JOIN (VALUES (true), (false)) AS sides(is_home);
            CREATE TABLE fact_player_game AS
            SELECT season, season_type, game_id, franchise_id, franchise_id * 100 + player AS nba_person_id,
                   IF(player = 1, 30, 8) AS pts, 4 AS trb, 3 AS ast, 1 AS stl, 0 AS blk,
                   10 AS fga, 5 AS fg, 2 AS fta, 2 AS ft, 1 AS tov
            FROM fact_team_game CROSS JOIN range(1, 4) AS players(player)
            WHERE NOT (game_id = '2000-3' AND franchise_id = 1 AND player = 1);
            CREATE TABLE fact_player_game_absence AS
            SELECT 2000 AS season, '2000-3' AS game_id, 1 AS franchise_id, category, 'inactive' AS status,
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
    assert year.at["2000-4", "balance"] == pytest.approx(1 / 13)
    assert year.at["2000-4", "po_margin"] == 0
    assert year.at["2000-5", "po_margin"] == pytest.approx(-10 / 11)
    assert year.at["2000-5", "balance"] == year.at["2000-4", "balance"]
    assert year.at["2000-5", "po_margin"] == year.at["2000-6", "po_margin"]

    schedule.execute("""
        UPDATE fact_game SET home_win = NOT home_win, home_pts = away_pts, away_pts = home_pts
        WHERE game_date >= DATE '2000-01-04';
        UPDATE fact_team_game SET win = NOT win, pts = opp_pts, opp_pts = pts
        WHERE game_date >= DATE '2000-01-04';
        UPDATE fact_player_game SET pts = pts + 50 WHERE game_id >= '2000-4' AND franchise_id = 1;
        INSERT INTO fact_player_game_absence VALUES (2000, '2000-4', 2, 'injury_illness', 'inactive', 999)
    """)
    after = game_features(schedule)
    cutoff = before.game_date <= pd.Timestamp("2000-01-04")
    inputs = [*FEATURES, "home_rate"]
    pd.testing.assert_frame_equal(before.loc[cutoff, inputs], after.loc[cutoff, inputs])
    pd.testing.assert_frame_equal(
        evaluate(before, compare=True).games.loc[cutoff, [BASELINE, *MODELS]],
        evaluate(after, compare=True).games.loc[cutoff, [BASELINE, *MODELS]]
    )
    assert after.set_index("game_id").at["2000-5", "absences"] == -1


@pytest.fixture
def roster(schedule):
    """Nueve por equipo. El 109 cambia de equipo por el 209 tras el primer partido de 2001."""
    schedule.execute("""
        DELETE FROM fact_player_game_absence;
        CREATE OR REPLACE TABLE fact_player_game AS
        WITH players AS (
            SELECT season, season_type, game_id,
                   CASE WHEN player = 9 AND game_id >= '2001-2' THEN 3 - franchise_id
                        ELSE franchise_id END AS franchise_id,
                   t.franchise_id * 100 + player AS nba_person_id, player
            FROM fact_team_game t CROSS JOIN range(1, 10) AS p(player)
        )
        SELECT season, season_type, game_id, franchise_id, nba_person_id,
               CASE WHEN nba_person_id <> 109 THEN player
                    WHEN game_id = '2000-1' THEN 20
                    WHEN game_id = '2000-2' THEN 30
                    WHEN game_id = '2000-3' THEN 40
                    WHEN game_id = '2001-1' THEN 50
                    WHEN game_id = '2001-2' THEN 60
                    ELSE 100 END AS pts,
               0 AS trb, 0 AS ast, 0 AS stl, 0 AS blk, 0 AS fga, 0 AS fg, 0 AS fta, 0 AS ft, 0 AS tov
        FROM players
    """)
    return schedule


def test_rotation_top_eight_and_trade(roster):
    values = rotation_snapshots(roster).set_index(["game_id", "franchise_id"]).rotation
    seven = sum(range(2, 9))
    assert values["2001-1", 1] == pytest.approx(seven + (10 * 30 + 50) / 11)
    assert values["2001-1", 2] == seven + 9
    assert values["2001-2", 1] == seven + 9
    assert values["2001-2", 2] == pytest.approx(seven + (10 * 30 + 50 + 60) / 12)
    # La lista del traspaso afecta por primera vez al partido siguiente.
    rotations = game_features(roster).set_index("game_id").rotation
    assert rotations["2001-2"] == pytest.approx(350 / 11 - 9)
    assert rotations["2001-3"] == pytest.approx(9 - 410 / 12)


def test_later_regular_and_playoff_production_cannot_leak(roster):
    def rotations():
        return game_features(roster).set_index("game_id").rotation

    before = rotations()
    roster.execute("UPDATE fact_player_game SET pts = 999 WHERE nba_person_id = 109 AND game_id = '2001-3'")
    after = rotations()
    pd.testing.assert_series_equal(before.loc[:"2001-3"], after.loc[:"2001-3"])
    assert before["2001-4"] != after["2001-4"]
    roster.execute("UPDATE fact_player_game SET pts = 1234 WHERE season_type = 'playoffs' AND nba_person_id = 109")
    pd.testing.assert_series_equal(after, rotations())


def test_rotation_requires_immediately_preceding_complete_regular(roster):
    roster.execute("""
        DELETE FROM fact_player_game WHERE game_id = '2001-1' AND nba_person_id = 109;
        INSERT INTO fact_player_game_absence VALUES (2001, '2001-1', 1, 'other', 'inactive', 109)
    """)

    def difference():
        return game_features(roster).set_index("game_id").at["2001-2", "rotation"]

    assert difference() == 30 - 9  # Aún no ha jugado en 2001. «other» cuenta como disponible.
    roster.execute("UPDATE fact_player_game_absence SET category = 'injury_illness'")
    assert difference() == 1 - 9
    roster.execute("""
        UPDATE fact_player_game_absence SET category = 'other';
        UPDATE dim_season SET season_complete = false WHERE season = 2000
    """)
    # Sin arrastre, los valores de los otros jugadores son sus puntos divididos por 11.
    assert difference() == pytest.approx((1 - 9) / 11)
    roster.execute("""
        UPDATE dim_season SET season_complete = true WHERE season = 2000;
        DELETE FROM fact_player_game WHERE season = 2000 AND nba_person_id = 109
    """)
    assert difference() == 1 - 9  # No se rescata una temporada más antigua.


def test_recent_margin_excludes_games_outside_window_and_same_day():
    days = pd.date_range("2016-01-01", periods=12)
    games = pd.DataFrame({
        "season": 2016, "season_type": "regular", "game_date": [*days, days[-1] + pd.Timedelta(hours=8)],
        "home_franchise_id": 1, "away_franchise_id": 2,
        "home_pts": [150] + [105] * 10 + [120, 110], "away_pts": 100,
    })
    features = schedule_strength(games)
    assert features.recent_margin.iloc[-2:].tolist() == [10, 10]
    # Con dos equipos, la diferencia SRS es 2 × margen acumulado / (10 + 2 × partidos).
    previous = games.loc[games.game_date < days[-1]]
    srs = 2 * (previous.home_pts - previous.away_pts).sum() / (10 + 2 * len(previous))
    np.testing.assert_allclose(features.srs.iloc[-2:], srs)
    games.loc[11:, "season_type"] = ["play_in", "playoffs"]
    postseason = schedule_strength(games)
    assert postseason.recent_margin.iloc[-2:].eq(0).all()
    np.testing.assert_allclose(postseason.srs.iloc[-2:], srs)


def test_delta_by_phase_uses_only_previous_out_of_sample_games(schedule):
    games = game_features(schedule)
    games[list(FEATURES)] = 0.0
    games["home_rate"] = 0.5
    games["home_win"] = np.tile([True, False, False, True, True, False], 4)
    games.loc[games.game_id.eq("2001-3"), "season_type"] = "play_in"
    before = evaluate(games).games.set_index("game_id")
    assert before.loc[before.season.eq(2000), "delta"].eq(0).all()
    assert before.at["2001-4", "delta"] == pytest.approx(np.log(2))
    assert before.at["2001-1", "delta"] == pytest.approx(-np.log(2))
    assert before.at["2001-3", "delta"] == before.at["2001-1", "delta"]
    assert before.at["2002-1", "delta"] == pytest.approx(np.log(2 / 3))
    games.loc[games.season.ge(2001), "home_win"] = True
    after = evaluate(games).games.set_index("game_id")
    pd.testing.assert_series_equal(before.delta.loc[:"2001-6"], after.delta.loc[:"2001-6"])
    assert before.at["2002-1", "delta"] != after.at["2002-1", "delta"]


def test_delta_skips_bubble_and_seasons_outside_window(schedule):
    template = game_features(schedule).query("season == 2000").copy()
    template[list(FEATURES)] = 0.0
    template["home_rate"] = 0.5
    games = pd.concat([template.assign(season=y) for y in range(1999, 2022)], ignore_index=True)
    games.loc[games.season.eq(2020), "neutral"] = True
    before = evaluate(games).games
    assert before.loc[before.neutral, "delta"].eq(0).all()
    games.loc[games.season.isin([2000, 2020]), "home_win"] = False
    after = evaluate(games).games
    assert not before.delta[before.season.eq(2019)].equals(after.delta[after.season.eq(2019)])
    pd.testing.assert_series_equal(before.delta[before.season.eq(2021)], after.delta[after.season.eq(2021)])


def test_falling_home_rate_lowers_next_season_forecast(schedule):
    def forecast():
        games = game_features(schedule)
        # Aislar la localía con rivales idénticos y la misma temporada de prueba.
        games.loc[:, list(FEATURES)] = 0
        return evaluate(games, compare=True).games.query("season == 2002 and season_type == 'regular'")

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
    results = evaluate(games, compare=True).games
    assert (results.loc[bubble & ~games.neutral, MODELS] > 0.5).all().all()
    np.testing.assert_allclose(results.loc[games.neutral, MODELS], 0.5, atol=1e-10)


def test_daily_rate_excludes_same_day_and_postseason(schedule):
    schedule.execute("""
        ALTER TABLE fact_game ALTER game_date TYPE TIMESTAMP;
        UPDATE fact_game SET game_date = TIMESTAMP '2000-01-02 18:00' WHERE game_id = '2000-3'
    """)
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
    baseline = evaluate(games, compare=True)
    games.loc[games.season.eq(2000), "home_win"] = True
    altered = evaluate(games, compare=True)
    pd.testing.assert_frame_equal(baseline.predictions(), altered.predictions())
    pd.testing.assert_frame_equal(baseline.metrics(), altered.metrics())
    assert baseline.scored.season.unique().tolist() == [2001, 2002]
    assert baseline.metrics().Partidos.to_dict() == {("E3", name): 12 for name in [BASELINE, *MODELS]}
    assert baseline.predictions().query("season == 1947").p_home_win.eq(0.5).all()
    assert baseline.games.loc[games.season == 2000, MODELS].notna().all().all()
    assert games.loc[games.season == 2001, "prior"].eq(0).all()
    schedule.execute("UPDATE fact_game SET home_win = FALSE WHERE season = 2000")
    rebuilt = game_features(schedule)
    assert rebuilt.loc[rebuilt.season.eq(2001), "home_rate"].equals(games.loc[games.season.eq(2001), "home_rate"])
    games.loc[games.season.eq(2001), "home_win"] = False
    pd.testing.assert_frame_equal(
        baseline.games.loc[games.season == 2001, MODELS],
        evaluate(games, compare=True).games.loc[games.season == 2001, MODELS],
    )


def test_prediction_contract(schedule):
    predictions = evaluate(game_features(schedule)).predictions()
    assert list(predictions) == KEYS + ["p_home_win", "model_version"]
    first = predictions.season.eq(1947)
    assert predictions.loc[first, "model_version"].eq(NO_HISTORY).all()
    assert predictions.loc[~first, "model_version"].eq(MODEL_VERSION).all()
    for mask, wrong in [(first, MODEL_VERSION), (~first, NO_HISTORY)]:
        invalid = predictions.copy()
        invalid.loc[mask, ["model_version", "p_home_win"]] = [wrong, 0.5]
        with pytest.raises(SchemaError):
            GAME_PREDICTIONS.validate(invalid)
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(p_home_win=0.6))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(model_version="game-logit-v1"))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(p_home_win=1.1))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(pd.concat([predictions, predictions]))


def test_bootstrap_pairs_games_and_resamples_complete_seasons():
    from src.ml.game_report import brier_difference

    games = pd.DataFrame({"season": [2000, 2001, 2001, 2001], "home_win": False})
    prediction = pd.Series([1., 0., 0., 0.])
    reference = 1 - prediction
    result = brier_difference(games, prediction, reference)
    # La media pondera por partidos, los extremos repiten dos veces el mismo año.
    assert result == {"Δ Brier": -0.5, "IC95 inferior": -1, "IC95 superior": 1}
    assert set(brier_difference(games, prediction, prediction).values()) == {0}


def test_block_comparison_omits_rotation(schedule):
    games = game_features(schedule)
    baseline = evaluate(games)
    variants = block_predictions(baseline)
    assert variants.index.equals(baseline.scored.index)
    assert variants.notna().all().all()
    games["rotation"] = 0.0
    changed = block_predictions(evaluate(games))
    pd.testing.assert_series_equal(variants["Sin rotation"], changed["Sin rotation"])
    np.testing.assert_allclose(changed["v4"], changed["Sin rotation"])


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
    result = game_model.run(compare=True)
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
    assert result.games.loc[result.games.era.lt(3), "rotation"].eq(0).all()
    assert result.games.loc[result.games.era.eq(3), "rotation"].ne(0).any()
    assert result.games.loc[result.games.season_type.ne("regular"), "recent_margin"].eq(0).all()
    assert result.scored[MODELS].apply(lambda col: col.between(0, 1).all()).all()
    bubble = result.games.loc[result.games.neutral]
    assert bubble.season_type.value_counts().to_dict() == {"regular": 88, "play_in": 1, "playoffs": 83}
    assert bubble.home_rate.eq(0.5).all()
    annual = game_report.annual_calibration(result)
    assert annual.index.max() == result.importance_season
    assert bubble.delta.eq(0).all()
    e3 = result.scored.query("era == 3")
    for phase in ["regular", "playoffs"]:
        sample = e3.loc[e3.season_type.eq(phase)]
        error = sample[MODELS[0]] - sample.home_win
        assert abs(error.mean()) < 0.01
        if phase == "playoffs":
            assert (error ** 2).mean() <= 0.2132
    numbered = gold.execute("""
        SELECT game_id, series_game_number FROM fact_game
        WHERE season_type = 'playoffs' AND season >= 1997 AND series_game_number IS NOT NULL
    """).df().set_index("game_id")
    playoffs = e3.loc[e3.season_type.eq("playoffs")].copy()
    playoffs["number"] = game_report.series_numbers(playoffs)
    assert playoffs.set_index("game_id").loc[numbered.index, "number"].eq(numbered.series_game_number).all()
    assert game_report.playoff_numbers(result).Partidos.sum() == len(playoffs)
    metrics = game_report.metrics_table(result)
    reference = metrics.xs(BASELINE, level="Modelo")
    assert reference.index.tolist() == ["E0", "E1", "E2", "E3"]
    assert reference.Partidos.sum() == evaluation.sum()
    np.testing.assert_allclose(reference.Brier, [0.223, 0.224, 0.231, 0.244], atol=0.0005)
    assert result.metrics().loc[("E3", MODELS[0]), "Brier"] < 0.21
    assert np.isfinite(metrics.to_numpy()).all()
    assert len(game_report.examples(result)) == 4
    assert result.importance_season == expected.loc[evaluation, "season"].max()
    assert np.isfinite(result.importance.to_numpy()).all()


def test_matchups_cutoff_covers_both_teams_and_model(schedule):
    from src.ml.matchups import Matchups

    schedule.execute("""
        ALTER TABLE fact_team_game ADD COLUMN team_abbr VARCHAR;
        UPDATE fact_team_game SET team_abbr = IF(is_home, 'A', 'B')
    """)
    before = Matchups.load(schedule)
    schedule.execute("""
        UPDATE fact_game SET home_win = NOT home_win, home_pts = away_pts, away_pts = home_pts
        WHERE game_date >= DATE '2001-01-03';
        UPDATE fact_team_game SET win = NOT win, pts = opp_pts, opp_pts = pts
        WHERE game_date >= DATE '2001-01-03';
        UPDATE fact_player_game SET pts = pts + 200 WHERE game_id >= '2001-3' AND franchise_id = 1;
        INSERT INTO fact_player_game_absence VALUES (2001, '2001-3', 2, 'injury_illness', 'inactive', 999)
    """)
    after = Matchups.load(schedule)
    for day in ("2001-01-01", "2001-01-03 23:59"):
        old, new = (m.at(2001, day) for m in (before, after))
        np.testing.assert_equal(old.state, new.state)
        np.testing.assert_equal(old.fit.model[0].scale_, new.fit.model[0].scale_)
        np.testing.assert_equal(old.fit.model[1].coef_, new.fit.model[1].coef_)
        assert old.fit.regular_delta == new.fit.regular_delta
        assert old.fit.playoff_delta == new.fit.playoff_delta
        for phase in ("regular", "play_in", "playoffs"):
            assert old.probability("B", "A", phase) == new.probability("B", "A", phase)
    assert before.at(2001, "2001-01-04").probability("A", "B") != after.at(2001, "2001-01-04").probability("A", "B")


def test_expected_rotation_rest_injury_trade_and_cutoff(roster):
    from src.ml.matchups import COLUMN
    from src.ml.playoff_rosters import PlayoffHistory, expected_rosters
    from src.ml.playoff_series import forecast

    # 109 pasó desde A a B. No aparece en la última lista antes de los playoffs.
    roster.execute("""
        ALTER TABLE fact_team_game ADD COLUMN team_abbr VARCHAR;
        UPDATE fact_team_game SET team_abbr = IF(is_home, 'A', 'B');
        DELETE FROM fact_player_game WHERE game_id = '2001-3' AND nba_person_id = 109
    """)
    history = PlayoffHistory.load(roster)
    day = np.datetime64("2001-01-04")
    cut = history.at(2001, day)
    rotation = COLUMN["rotation"]
    assert cut.current.state[1, rotation] == 36
    assert cut.expected.state[0, rotation] == 44  # El antiguo equipo ya no suma al traspasado.
    assert cut.expected.state[1, rotation] == pytest.approx(35 + 410 / 12)
    result = forecast(cut, "A", "B", 1)
    assert result.probabilities[0] == pytest.approx(cut.current.probability("A", "B"), abs=1e-12)
    np.testing.assert_allclose(result.probabilities[1], 1 / (1 + np.exp(-cut.expected.logits(rest=False)[0, 1])))

    # Una baja que se registra en el propio J1 no puede aparecer antes de ese partido.
    roster.execute("""
        DELETE FROM fact_player_game WHERE game_id = '2001-4' AND nba_person_id = 109;
        INSERT INTO fact_player_game_absence VALUES (2001, '2001-4', 2, 'injury_illness', 'inactive', 109)
    """)
    changed = expected_rosters(roster)
    assert changed[2001, day] == history.rosters[2001, day]
    assert changed[2001, day + 1]["B"] == (36, 1)
    roster.execute("""
        INSERT INTO fact_player_game_absence VALUES (2001, '2001-3', 2, 'injury_illness', 'inactive', 109)
    """)
    assert expected_rosters(roster)[2001, day]["B"] == (36, 1)


def test_expected_rotation_only_keeps_the_last_five_lists(schedule):
    from src.ml.playoff_rosters import expected_rosters

    schedule.execute("""
        ALTER TABLE fact_team_game ADD COLUMN team_abbr VARCHAR;
        UPDATE fact_team_game SET team_abbr = IF(is_home, 'A', 'B');
        INSERT INTO fact_game SELECT * REPLACE ('2001-7' AS game_id, DATE '2001-01-07' AS game_date)
        FROM fact_game WHERE game_id = '2001-6';
        INSERT INTO fact_player_game_absence VALUES
            (2001, '2001-1', 1, 'injury_illness', 'inactive', 901),
            (2001, '2001-2', 1, 'injury_illness', 'inactive', 902)
    """)
    rosters = expected_rosters(schedule)
    assert rosters[2001, np.datetime64("2001-01-04")]["A"][1] == 2
    assert rosters[2001, np.datetime64("2001-01-07")]["A"][1] == 1


def test_v5_player_signals_only_use_older_games_and_closed_player_totals(roster):
    from src.ml.game_model_v5 import predict
    from src.ml.game_v5_features import GameContext

    roster.execute("""
        ALTER TABLE fact_team_game ADD COLUMN team_abbr VARCHAR;
        UPDATE fact_team_game SET team_abbr = IF(is_home, 'A', 'B');
        ALTER TABLE fact_player_game ADD COLUMN pf INT DEFAULT 0;
        ALTER TABLE fact_player_game ADD COLUMN orb INT DEFAULT 0;
        ALTER TABLE fact_player_game ADD COLUMN drb INT DEFAULT 0;
        CREATE TABLE dim_player AS SELECT 109 AS nba_person_id, 'p109' AS player_id;
        CREATE TABLE fact_player_season AS
            SELECT season, 'p109' AS player_id, 'regular' AS season_type, 'TOT' AS team_abbr,
                   true AS is_season_total, 500 AS mp, 6 AS bpm FROM dim_season;
        CREATE TABLE fact_player_season_pbp AS
            SELECT season, 'p109' AS player_id, 'TOT' AS team_abbr, 5 AS net_plus_minus_per_100_poss
            FROM dim_season;
        CREATE TABLE obt_team_season AS
            SELECT season, season_complete, 1 AS franchise_id, 2 AS playoff_series_won FROM dim_season
    """)

    def inputs():
        return GameContext.load(roster, game_features(roster))

    before = inputs()
    played = before.games.set_index("game_id")
    assert played.loc["2001-2", "star_bpm"] == 3
    assert played.loc["2001-3", "star_bpm"] == -3  # Traspasado, conserva su historial de jugador.
    assert played.loc["2001-3", "on_off"] < 0
    assert played.loc["2001-4", "previous_series"] == 2
    roster.execute("""
        UPDATE fact_player_season SET bpm = 100 WHERE season >= 2001;
        UPDATE fact_player_season_pbp SET net_plus_minus_per_100_poss = 99 WHERE season >= 2001;
        UPDATE obt_team_season SET playoff_series_won = 4 WHERE season >= 2001;
        UPDATE fact_player_game SET pts = 1000 WHERE game_id >= '2001-3' AND nba_person_id = 109;
        UPDATE fact_game SET home_pts = 500 WHERE game_id >= '2001-3'
    """)
    after = inputs()
    # Una mutación que lea los triunfos de la misma campaña filtraría el cuadro.
    by_id = after.games.set_index("game_id")
    assert by_id.loc["2001-4", "previous_series"] == 2
    assert by_id.loc["2002-4", "previous_series"] == 4
    at = before.games.game_date.le(pd.Timestamp("2001-01-03"))
    p1, p2 = (predict(context.games).probability for context in (before, after))
    np.testing.assert_allclose(p1[at], p2[at], equal_nan=True)
    assert p1[~at][0] != p2[~at][0]
    assert before.expected[2001, np.datetime64("2001-01-04")] != after.expected[2001, np.datetime64("2001-01-04")]
