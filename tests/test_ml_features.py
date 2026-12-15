"""Cortes temporales, disponibilidad histórica e índices de temporada regular."""
import duckdb
import numpy as np
import pandas as pd
import pytest

from src.common import paths
from src.ml.features import _prior_strength, player_defense, player_impact, team_strength


@pytest.fixture
def synthetic_gold(tmp_path, monkeypatch):
    database = tmp_path / "synthetic.duckdb"
    monkeypatch.setattr(paths, "GOLD_DB", database)
    with duckdb.connect(str(database)) as db:
        db.execute("CREATE TABLE dim_season AS SELECT 2000 AS season, 3 AS era")
    return database


def test_strict_cutoff_and_separate_season_types(synthetic_gold):
    with duckdb.connect(str(synthetic_gold)) as db:
        db.execute(
            """CREATE TABLE fact_team_game AS
               SELECT 2000 AS season, season_type, game_date, game_id,
                      CASE WHEN home THEN 1 ELSE 2 END AS franchise_id,
                      CASE WHEN home THEN 2 ELSE 1 END AS opp_franchise_id,
                      CASE WHEN home THEN 'A' ELSE 'B' END AS team_abbr,
                      home = home_win AS win, IF(win, 100, 90) AS pts, IF(win, 90, 100) AS opp_pts,
                      80 AS fga, 20 AS fta, 10 AS orb, 12 AS tov, 48 AS game_minutes,
                      15 AS fg3a, 30 AS drb, 40 AS trb, 20 AS ast, 5 AS stl, 3 AS blk, 12 AS pf,
                      []::VARCHAR[] AS filled_from_players
               FROM (VALUES (1, 'regular', DATE '2000-01-01', true),
                            (2, 'playoffs', DATE '2000-01-02', false),
                            (3, 'regular', DATE '2000-01-03', false),
                            (4, 'regular', DATE '2000-01-04', false))
                    AS schedule(game_id, season_type, game_date, home_win)
               CROSS JOIN (VALUES (true), (false)) AS sides(home)"""
        )
    assert team_strength(2000, "2000-01-01").empty
    before = team_strength(2000, "2000-01-03")
    assert before.win_pct_z.tolist() == [1, -1]
    np.testing.assert_allclose(before.srs_z, [1, -1])
    np.testing.assert_allclose(before.def_rtg_z, [-1, 1])
    with duckdb.connect(str(synthetic_gold)) as db:
        db.execute("UPDATE fact_team_game SET win = NOT win, pts = opp_pts, opp_pts = pts WHERE game_id >= 3")
    pd.testing.assert_frame_equal(before, team_strength(2000, "2000-01-03"))
    # El rebote ofensivo de un solo lado necesita la temporada completa.
    # Ambos ratings pierden el partido, pero el resultado y el SRS siguen disponibles.
    with duckdb.connect(str(synthetic_gold)) as db:
        db.execute("UPDATE fact_team_game SET filled_from_players = ['orb'] WHERE game_id = 1 AND franchise_id = 1")
    masked = team_strength(2000, "2000-01-03")
    assert masked[["off_rtg_z", "def_rtg_z", "pace_z"]].isna().all().all()
    pd.testing.assert_frame_equal(masked[["win_pct_z", "srs_z"]], before[["win_pct_z", "srs_z"]])


def test_srs_accounts_for_schedule_and_ratings_use_paired_boxes():
    # A gana a B por 10, B gana a C por 4. Solo el primer partido tiene posesiones.
    games = pd.DataFrame({
        "season": 2000, "era": 3, "game_id": [1, 1, 2, 2],
        "franchise_id": [1, 2, 2, 3], "team_abbr": ["A", "B", "B", "C"],
        "opp_franchise_id": [2, 1, 3, 2], "win": [True, False, True, False],
        "pts": [100, 90, 84, 80], "opp_pts": [90, 100, 80, 84],
        "game_minutes": 48, "fga": [90, 110, 75, np.nan], "fta": 0, "orb": 10, "tov": 10,
    })
    teams = _prior_strength(games)
    np.testing.assert_allclose(teams.srs, [8, -2, -6])
    np.testing.assert_allclose(teams.off_rtg, [100, 90, np.nan])
    np.testing.assert_allclose(teams.pace, [100, 100, np.nan])


def test_traded_player_and_era_specific_inputs(synthetic_gold):
    with duckdb.connect(str(synthetic_gold)) as db:
        db.execute(
            """CREATE TABLE fact_player_season AS
               SELECT 2000 AS season, 'regular' AS season_type, player_id, team_abbr, g,
                      player_id <> 'c' OR team_abbr = 'TOT' AS is_season_total, 900 AS mp,
                      1 AS dbpm, 1 AS dws, 1 AS stl_per100, 1 AS blk_per100, 1 AS drb_pct,
                      1 AS per, 1 AS ts_pct, 1 AS ws, 1 AS ws_per_48, 1 AS bpm, 1 AS vorp,
                      g AS pts, g AS trb, g AS ast, 1 AS usg_pct, 1 AS pts_per100,
                      1 AS trb_per100, 1 AS ast_per100, 1 AS fg3_per100
               FROM (VALUES ('a', 'A', 40), ('b', 'B', 40), ('c', 'TOT', 40),
                            ('c', 'A', 30), ('c', 'B', 10)) AS stints(player_id, team_abbr, g)"""
        )
        db.execute(
            """CREATE TABLE fact_team_season AS
               SELECT 2000 AS season, 'regular' AS season_type, team_abbr, def_rtg
               FROM (VALUES ('A', 100), ('B', 120)) AS teams(team_abbr, def_rtg)"""
        )
        db.execute(
            """CREATE TABLE fact_player_season_pbp AS
               SELECT season, player_id, team_abbr, IF(team_abbr = 'TOT', 10, 0) AS net_plus_minus_per_100_poss
               FROM fact_player_season"""
        )
    defense = player_defense(2000)
    assert defense.team_abbr.tolist() == ["A", "B", "TOT"]
    a, b, traded = defense.defense
    assert a > b
    assert traded == pytest.approx((3 * a + b) / 4)
    assert player_impact(2000).nlargest(1, "impact").player_id.item() == "c"
    with duckdb.connect(str(synthetic_gold)) as db:
        db.execute("UPDATE dim_season SET era = 2")
    assert player_impact(2000).impact.eq(0).all()  # el on/off solo existe en E3


@pytest.mark.data
def test_srs_at_end_of_2016_regular_season(gold):
    cutoff = gold.execute(
        """SELECT max(game_date)::DATE + 1 FROM fact_game
           WHERE season = ? AND season_type = 'regular'""",
        [2016],
    ).fetchone()[0]
    reference = gold.execute(
        "SELECT franchise_id, srs FROM obt_team_season WHERE season = ?", [2016]
    ).df()
    teams = team_strength(2016, as_of=cutoff).merge(reference, on="franchise_id", validate="one_to_one")
    assert len(teams) == len(reference) == 30
    assert teams[["srs_z", "srs"]].notna().all().all()
    assert teams.srs_z.corr(teams.srs) == pytest.approx(1, abs=1e-5)


@pytest.mark.data
@pytest.mark.parametrize("season", [1947, 1974, 1980, 1997, 2023])
def test_features_by_era(gold, season):
    era = gold.execute("SELECT era FROM dim_season WHERE season = ?", [season]).fetchone()[0]
    teams = team_strength(season)
    assert teams.franchise_id.is_unique
    assert teams.era.eq(era).all()
    for column in teams.filter(regex="_z$"):
        if season == 1947 and column in {"off_rtg_z", "def_rtg_z", "pace_z"}:
            assert teams[column].isna().all()
        else:
            assert teams[column].mean() == pytest.approx(0)
            assert teams[column].std(ddof=0) == pytest.approx(1)

    impact = player_impact(season)
    defense = player_defense(season)
    expected = gold.execute(
        """SELECT player_id, team_abbr FROM fact_player_season
           WHERE season = ? AND season_type = 'regular' AND is_season_total ORDER BY player_id""",
        [season],
    ).df()
    assert defense.empty == (era == 0)
    for players, score in [(impact, "impact"), (defense, "defense")]:
        if score == "defense" and era == 0:
            continue
        pd.testing.assert_frame_equal(players[["player_id", "team_abbr"]], expected)
        assert players.player_id.is_unique
        assert players.era.eq(era).all()
        assert np.isfinite(players[score]).all()
        assert players[score].mean() == pytest.approx(0)
        assert players[score].std(ddof=0) == pytest.approx(1)
