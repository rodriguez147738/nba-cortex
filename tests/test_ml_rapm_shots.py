"""T-57. Identificación del quinteto defensor y señales de tiro."""

from types import SimpleNamespace

import duckdb
import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from src.common import paths
from src.ml import rapm
from src.ml import rapm_defense_signals as signals
from src.ml import rapm_shots as shots


def test_shot_source_distance_and_substitution(tmp_path):
    fixed = "0021900821"
    normal = "0021900094"
    source = tmp_path / "source.parquet"
    official = tmp_path / "official.parquet"
    events = pd.DataFrame(
        {
            "gameId": [normal, normal, normal, normal, fixed, normal],
            "period": 1,
            "clock": "PT10M00.00S",
            "personId": [1, 6, 2, 7, 5, 0],
            "teamId": [10, 10, 10, 10, 10, None],
            "playerteamId": 10,
            "actionType": ["Made Shot"] * 5 + ["heave"],
            "xLegacy": [30, 0, 60, None, 20, None],
            "yLegacy": [40, 59, 0, 0, 0, None],
            "shotDistance": 0,
            "description": "shot",
            "shotResult": "Made",
        }
    )
    events.to_parquet(source)
    events.iloc[[0, 4]].assign(personId=4, xLegacy=10).to_parquet(official)
    games = pd.DataFrame({"game_id": [normal, fixed], "season": 2020, "season_type": "regular"})
    lineups = []
    for game in games.game_id:
        for i, home in enumerate([[1, 2, 3, 4, 5], [1, 6, 7, 8, 9]], 1):
            row = {
                "game_id": game,
                "season": 2020,
                "period": 1,
                "stint_number": i,
                "start_seconds": (i - 1) * 120,
                "end_seconds": i * 120,
                "home_franchise_id": 10,
                "away_franchise_id": 20,
            }
            for j, p in enumerate(home, 1):
                row[f"home_nba_person_{j}"] = p
                row[f"away_nba_person_{j}"] = j + 20
            lineups.append(row)
    with duckdb.connect() as con:
        con.register("fact_game", games)
        con.register("fact_lineup_stint", pd.DataFrame(lineups))
        con.execute("CREATE TABLE dim_season AS SELECT 2020 season,true season_complete")
        shots.prepare(con, source, official)
        result = shots.match(con, 2020).set_index("pid")
    assert set(result.index) == {0, 1, 2, 4, 6, 7} and len(result) == 6
    assert result.loc[4, "game_id"] == fixed and result.loc[4, "official"]
    assert result.loc[1, "distance_ft"] == 5 and result.loc[1, "is_rim"]
    assert result.loc[6, "is_rim"] and not result.loc[2, "is_rim"]
    assert pd.isna(result.loc[7, "distance_ft"]) and pd.isna(result.loc[7, "is_rim"])
    assert result.loc[1, "stint_number"] == 1 and result.loc[6, "stint_number"] == 2
    assert result.loc[0, "stint_number"] == 1 and result.loc[0, "is_home"]


def test_rim_sign_weighting_missing_and_alpha_for_past_only():
    weights = np.array([1.0, 3.0, 0.0, 2.0])
    z = signals.standardize(np.array([-3.0, 1.0, -10.0, np.nan]), weights)
    assert z[0] > 0 > z[1] and z[2] == z[3] == 0
    assert z[:2] @ weights[:2] == pytest.approx(0.0)
    assert (z[:2] ** 2) @ weights[:2] == pytest.approx(4.0)
    losses = {1997: np.array([3, 5, 8, 7, 10]), 1998: np.array([100, 0, 2, 2, 4]), 1999: np.array([50, 55, 0, 3, 4])}
    assert signals.prior_alpha(losses, 1997) == 1500
    assert signals.prior_alpha(losses, 1998) == 300
    assert signals.prior_alpha(losses, 1999) == 600


def test_expected_rate_excludes_entire_game_and_shrinks_toward_league():
    frame = pd.DataFrame(
        {"pid": [1, 1, 1, 2, 3], "game_id": ["a", "a", "b", "b", "a"], "made": [True, False, True, False, True]}
    )
    rate = signals.expected_threes(frame)
    assert rate[0] == rate[1] == pytest.approx(51 / 101)
    assert rate[4] == pytest.approx(0.5)
    frame.loc[:1, "made"] = False
    pd.testing.assert_series_equal(rate.iloc[:2], signals.expected_threes(frame).iloc[:2])


def test_three_correction_matches_refit_with_original_attack_fixed():
    # Dos defensores que se alternan con ambos signos de localía.
    x = np.array([[1, 1, 1, 0, -1, 0], [1, 1, 0, 1, 0, -1], [1, -1, 0, 1, -1, 0], [1, -1, 1, 0, 0, -1]], float)
    weights = np.array([10.0, 30.0, 20.0, 10.0])
    data = SimpleNamespace(x=sparse.csr_matrix(x), players=["a", "b"], weight=weights)
    points = np.array([9.0, 35.0, 21.0, 13.0])
    change = np.array([2.0, -1.0, 1.0, -2.0])
    penalty = np.diag([0, 0] + [signals.PURE] * 4)
    original = np.linalg.solve(x.T @ (weights[:, None] * x) + penalty, x.T @ (100 * points))
    fixed = x[:, 2:4] @ original[2:4]
    keep = x[:, [0, 1, 4, 5]]
    refit = np.linalg.solve(
        keep.T @ (weights[:, None] * keep) + penalty[:4, :4], keep.T @ (100 * (points + change) - weights * fixed)
    )
    expected = refit[2:] - original[4:]
    expected -= np.average(expected, weights=[30.0, 40.0])
    actual = signals.defensive_delta(data, change)
    np.testing.assert_allclose(actual, expected, atol=1e-12)
    assert actual[0] < 0 < actual[1]


@pytest.mark.data
def test_team_game_shots_match_box_and_eight_official_games(gold):
    # La tabla temporal vive solo en la conexión de prueba.
    with gold.cursor() as con:
        shots.prepare(con, paths.EOIN / "PlayByPlay.parquet", paths.NBA_API_GAMES / "play_by_play.parquet")
        official = set()
        for year in rapm.YEARS:
            matched = shots.match(con, year)
            official.update(matched.loc[matched.official, "game_id"])
            assert matched.stint_number.notna().mean() > 0.99
            box = shots.counts(con, year, matched)
            assert not box.empty and box["diff"].notna().all()
            assert box["diff"].abs().max() <= 5
            if year == 2026:
                heaves = matched.pid.eq(0)
                assert heaves.any() and matched.loc[heaves, "distance_ft"].isna().all()
                covered = matched.game_id.isin(box.game_id)
                assert matched.loc[covered & heaves, "stint_number"].notna().all()
        assert official == set(shots.REPLACEMENTS) and len(official) == 8


@pytest.fixture(scope="module")
def league():
    """`h0` defiende el aro. `a0` lo ataca. El rival falla los triples por azar cuando defiende `h1`."""
    rng = np.random.default_rng(1)
    stints, shots = [], []
    for g in range(80):
        for n in range(1, 13):
            home = sorted(rng.choice([f"h{i}" for i in range(8)], 5, replace=False))
            away = sorted(rng.choice([f"a{i}" for i in range(8)], 5, replace=False))
            row = {"game_id": f"{g:03}", "stint_number": n, "season": 2010, "game_date": pd.Timestamp("2010-01-01")}
            row |= {"home_franchise_id": 1, "away_franchise_id": 2, "home_poss": 10, "away_poss": 8}
            row |= {"home_pts": 10, "away_pts": 8}
            row |= dict(zip(rapm.HOME, home, strict=True)) | dict(zip(rapm.AWAY, away, strict=True))
            stints.append(row)
            base = {"game_id": f"{g:03}", "stint_number": n, "pid": 1, "official": False}
            attempts = {True: 4, False: 1 if "h0" in home else 5 if "a0" in away else 3}
            for side, total in attempts.items():
                shots += [base | {"is_home": side, "distance_ft": 2.0, "is_three": False, "made": True}] * total
                hit = [True, False] if side or "h1" not in home else [False, False]
                shots += [base | {"is_home": side, "distance_ft": 25.0, "is_three": True, "made": m} for m in hit]
    shots = pd.DataFrame(shots)
    shots["is_rim"] = (shots.distance_ft < 6).astype("boolean")
    return pd.DataFrame(stints), shots


def test_rim_effect_is_credited_to_the_defender_and_per_100_possessions(league):
    stints, shots = league
    data, _, y, penalty, omitted = signals.rim_design(stints, shots)
    assert omitted == 0 and penalty[-1] == 0.02
    assert set(y[data.side > 0]) == {40.0} and set(y[data.side < 0]) == {12.5, 37.5, 62.5}
    result = signals.fit_rim(stints, shots, 2010, 300)[0].set_index("player_id")
    assert result.rim.idxmax() == "h0" and result.at["h0", "prevented"] > 10
    # `a0` provoca más tiros en ataque. No puede aparecer como mal defensor.
    assert abs(result.at["a0", "prevented"]) < 2


def test_stint_without_coordinates_is_removed_from_both_sides(league):
    stints, shots = league
    shots = shots.copy()
    first = shots.index[shots.is_home][0]
    shots.loc[first, "distance_ft"] = np.nan
    shots.loc[first, "is_rim"] = pd.NA
    data, _, y, _, omitted = signals.rim_design(stints, shots)
    assert omitted == 1 and len(y) == 2 * (len(stints) - 1)
    assert set(y[data.side > 0]) == {40.0}


def test_lucky_opponent_misses_lower_the_defensive_value(league):
    result = signals.triple_correction(*league, 2010).set_index("player_id").luck
    # El rival falla todos los triples con `h1` en pista: su defensa estaba inflada y debe bajar.
    assert result.idxmin() == "h1" and result["h1"] < -2
    # El acierto de los tiros de dos no puede influir.
    stints, shots = league
    changed = shots.assign(made=shots.made ^ (~shots.is_three & (shots.index % 3 == 0)))
    other = signals.triple_correction(stints, changed, 2010).set_index("player_id").luck
    pd.testing.assert_series_equal(result, other)


def test_far_threes_preserve_real_points_and_do_not_affect_estimated_rates(league):
    stints, shots = league
    shots = shots.copy()
    shots.loc[shots.is_three & shots.is_home, "distance_ft"] = 40.0
    reference = signals.triple_correction(stints, shots, 2010)
    changed = shots.copy()
    changed.loc[changed.distance_ft.ge(40), "made"] = True
    pd.testing.assert_frame_equal(reference, signals.triple_correction(stints, changed, 2010), check_exact=True)
    pd.testing.assert_frame_equal(reference, signals.triple_correction(stints, shots[shots.distance_ft.lt(40)], 2010))


def test_team_heaves_without_coordinates_do_not_remove_stint(league):
    stints, shots = league
    extra = shots.iloc[[0]].assign(pid=0, distance_ft=np.nan, is_rim=pd.NA, is_three=True, made=False)
    data, _, _, _, omitted = signals.rim_design(stints, pd.concat([shots, extra], ignore_index=True))
    assert omitted == 0 and len(data.y) == 2 * len(stints)
