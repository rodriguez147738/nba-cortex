"""Validación por temporada y cortes estrictos en la fecha del partido."""

import duckdb
import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml.game_model import FEATURES, KEYS, MODELS, evaluate, game_features
from src.ml.schemas import GAME_PREDICTIONS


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
                   40 AS fg, 85 AS fga, 44 AS trb, 20 AS ast, 8 AS stl, 3 AS blk, 12 AS tov, 10 AS fg3
            FROM fact_game CROSS JOIN (VALUES (true), (false)) AS sides(is_home);
            CREATE TABLE fact_player_game_absence AS
            SELECT '2000-3' AS game_id, 1 AS franchise_id, category, 'inactive' AS status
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
        INSERT INTO fact_player_game_absence VALUES ('2000-4', 2, 'injury_illness', 'inactive')
    """)
    after = game_features(schedule)
    cutoff = before.game_date <= pd.Timestamp("2000-01-04")
    pd.testing.assert_frame_equal(before.loc[cutoff, list(FEATURES)], after.loc[cutoff, list(FEATURES)])
    pd.testing.assert_frame_equal(
        evaluate(before).games.loc[cutoff, MODELS], evaluate(after).games.loc[cutoff, MODELS]
    )
    assert after.set_index("game_id").at["2000-5", "absences"] == -1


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
    assert baseline.metrics().Partidos.sum() == 12
    assert baseline.predictions().query("season == 1999").p_home_win.eq(0.5).all()
    assert baseline.games.loc[games.season == 2000, MODELS].notna().all().all()
    assert games.loc[games.season == 2001, "prior"].eq(0).all()
    games.loc[games.season.eq(2001), "home_win"] = False
    pd.testing.assert_frame_equal(
        baseline.games.loc[games.season == 2001, MODELS],
        evaluate(games).games.loc[games.season == 2001, MODELS],
    )


def test_prediction_contract(schedule):
    predictions = evaluate(game_features(schedule)).predictions()
    assert list(predictions) == KEYS + ["p_home_win", "model_version"]
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(predictions.assign(p_home_win=1.1))
    with pytest.raises(SchemaError):
        GAME_PREDICTIONS.validate(pd.concat([predictions, predictions]))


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
    assert predictions.model_version.eq(game_model.MODEL_VERSION).all()
    evaluation = expected.season_complete & (expected.season > expected.season.min())
    assert set(result.scored.game_id) == set(expected.loc[evaluation, "game_id"])
    assert np.isfinite(result.games[list(FEATURES)].to_numpy(dtype=float)).all()
    assert result.games.loc[result.games.era.lt(3), "absences"].eq(0).all()
    assert result.games.loc[result.games.era.eq(3), "absences"].ne(0).any()
    assert result.scored[MODELS].apply(lambda col: col.between(0, 1).all()).all()
    metrics = game_report.metrics_table(result)
    assert metrics.index.tolist() == ["E0", "E1", "E2", "E3"]
    assert metrics.Partidos.sum() == evaluation.sum()
    assert np.isfinite(metrics.to_numpy()).all()
    assert len(game_report.examples(result)) == 4
    assert result.importance_season == expected.loc[evaluation, "season"].max()
    assert np.isfinite(result.importance.to_numpy()).all()
