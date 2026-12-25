"""Recuperación, agrupación por partido y controles de datos de T-39."""

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError
from threadpoolctl import threadpool_limits

from src.ml.rapm import (
    AWAY,
    HOME,
    SEED,
    Season,
    _center,
    _coefficients,
    _cross_products,
    _exposure,
    _validated,
    cross_validate,
    fit,
    folds,
    half_samples,
    read_season,
    reliability,
    select_alpha,
)
from src.ml.schemas import RAPM, RAPM_VALIDATION


def _synthetic(n=240):
    rng = np.random.default_rng(SEED)
    off = np.arange(20) % 7 - 3
    defense = (np.arange(20) * 3) % 5 - 2
    orders = np.stack([rng.permutation(20)[:10] for _ in range(n)])
    home, away = orders[:, :5], orders[:, 5:]
    names = np.array([f"p{i:02}" for i in range(20)])
    rows = pd.DataFrame(names[orders], columns=HOME + AWAY)
    rows["game_id"] = np.arange(n) // 3
    rows["season"] = 2016
    rows["game_date"] = pd.Timestamp("2016-01-01")
    rows["home_franchise_id"] = 1
    rows["away_franchise_id"] = 2
    rows["home_poss"] = rows["away_poss"] = 100
    rows["home_pts"] = 105 + off[home].sum(axis=1) - defense[away].sum(axis=1)
    rows["away_pts"] = 101 + off[away].sum(axis=1) - defense[home].sum(axis=1)
    return rows, off, defense


def test_known_impacts_defense_sign_and_unpenalized_home_advantage():
    rows, off, defense = _synthetic()
    data = Season.build(rows)
    frame, _, _ = fit(data, 0.001)
    for truth, role in [(off, "off"), (defense, "def")]:
        expected = truth - np.average(truth, weights=frame[role + "_poss"])
        np.testing.assert_allclose(frame[role + "_rapm"], expected, atol=1e-5)
    assert frame.player_id.is_unique
    np.testing.assert_allclose(frame.rapm, frame.off_rapm + frame.def_rapm)
    rows["home_pts"], rows["away_pts"] = 105, 101
    fixed = Season.build(rows)
    beta = _coefficients(_cross_products(fixed.x, fixed.y, fixed.weight), 1.0e7)
    np.testing.assert_allclose(beta[:2], [103, 2], atol=1e-10)
    np.testing.assert_allclose(beta[2:], 0, atol=1e-10)


def test_zero_possessions_by_side_and_zero_seconds_with_points():
    rows, _, _ = _synthetic(6)
    rows["duration_seconds"] = 0
    rows.loc[0, ["home_poss", "home_pts"]] = [0, 3]
    rows.loc[1, ["away_poss", "away_pts"]] = [0, 0]
    rows.loc[2, ["away_poss", "away_pts"]] = [2, 1]
    d = Season.build(rows)
    assert (d.excluded, d.scoring_excluded, d.lost_points) == (2, 1, 3)
    assert len(d.y) == 10 and d.weight.sum() == 902
    assert d.y[d.weight == 2].item() == 50
    assert d.margin[0] == (rows.home_pts - rows.away_pts).iloc[:3].sum()
    assert d.side[d.game == 0].tolist() == [1, 1, -1, -1]
    rows.loc[0, "away_player_1"] = None
    with pytest.raises(ValueError, match="ID nulo"):
        Season.build(rows)


def test_weighted_fit_equivalent_to_splitting_a_stint_and_neutral_bubble():
    rows, _, _ = _synthetic(30)
    rows.loc[0, "season"] = 2020
    rows.loc[0, "game_date"] = pd.Timestamp("2020-07-30")
    data = Season.build(rows)
    assert data.x[0, 1] == data.x[len(rows), 1] == 0
    # Dos filas de media exposición deben aportar el mismo peso que la original.
    first = rows.iloc[:1].copy().astype({c: float for c in ("home_pts", "away_pts", "home_poss", "away_poss")})
    first[["home_pts", "away_pts", "home_poss", "away_poss"]] /= 2
    split = Season.build(pd.concat([first, first, rows.iloc[1:]], ignore_index=True))
    pd.testing.assert_frame_equal(fit(data, 2500)[0], fit(split, 2500)[0], atol=1e-10)


def test_standard_error_matches_game_weight_perturbations():
    rows, _, _ = _synthetic(24)
    data = Season.build(rows)
    frame, _, _ = fit(data, 800)
    derivatives = []
    eps = 1e-5
    for g in np.unique(data.game):
        total = []
        for sign in (-1, 1):
            w = data.weight * (1 + sign * eps * (data.game == g))
            beta = _coefficients(_cross_products(data.x, data.y, w), 800)
            parts, _ = _center(beta, _exposure(data.x, w))
            total.append(parts.sum(axis=0))
        derivatives.append((total[1] - total[0]) / (2 * eps))
    expected = np.std(derivatives, axis=0, ddof=1) * np.sqrt(len(derivatives))
    np.testing.assert_allclose(frame.rapm_se, expected, atol=1e-7)


def test_grouped_cv_and_joint_penalty():
    rows, _, _ = _synthetic(60)
    data = Season.build(rows)
    split = folds(data.game, 5, SEED)
    assert set(split) == set(range(5))
    for game in np.unique(data.game):
        assert np.unique(split[data.game == game]).size == 1
    np.testing.assert_array_equal(split, folds(data.game, 5, SEED))
    cv = cross_validate(data, 2016)
    assert set(cv.model) == {"base", "teams", "rapm"}
    assert cv.poss.eq(data.weight.sum()).all()
    assert cv.games.eq(20).all()
    assert cv.loc[cv.model.eq("rapm"), "sse"].min() < cv.loc[cv.model.eq("base"), "sse"].item()
    scores = pd.DataFrame(
        {"season": [1997, 1997, 1998, 1998], "alpha": [1, 2, 1, 2], "model": "rapm", "sse": [2, 3, 100, 80]}
    )
    assert select_alpha(scores, "rapm") == 2


def test_reliability_uses_complete_season_exposure_and_requires_stable_higher_bands():
    sample = np.arange(12, dtype=float)
    other = sample.copy()
    other[4:8] = other[4:8][::-1]
    halves = np.stack([sample, other])[None, :, :]
    table, cutoff = reliability(halves, np.repeat([2000, 3500, 4500], 4))
    assert cutoff == 4000
    np.testing.assert_allclose(table.correlation, [1, -1, 1])


def test_contract_rejects_bad_centering_and_inconsistent_flags():
    players, _, _ = fit(Season.build(_synthetic()[0]), 2500)
    players = players.assign(
        season=2016, season_type="regular", min_poss=4000, reliable=(players.off_poss + players.def_poss) >= 8000
    )
    valid = _validated(players, RAPM)
    changes = [
        valid.assign(off_rapm=valid.off_rapm + 1, rapm=valid.rapm + 1),
        valid.assign(rapm=valid.rapm - 1),
        valid.assign(reliable=~valid.reliable),
        valid.assign(season=2027),
        valid.assign(season_type="playoffs"),
        valid.assign(alpha=np.arange(1, len(valid) + 1)),
        valid.assign(rapm_se=-0.1),
    ]
    for invalid in changes:
        with pytest.raises(SchemaError):
            RAPM.validate(invalid)


def test_reports_filter_rankings_and_pair_only_adjacent_seasons():
    from src.ml.rapm_report import Study, correlations, ranking

    sample = pd.DataFrame(
        {
            "season": [1997, 1998, 2000, 1997, 1998, 1997],
            "player_id": list("aaabbc"),
            "player_name": list("AAABBC"),
            "team_abbr": "CHI",
            "rapm": [2.0, 3.0, 1.0, -1.0, -1.0, 8.0],
            "bpm": np.arange(6),
            "on_off": np.arange(6),
            "off_rapm": 0.0,
            "def_rapm": 0.0,
            "rapm_se": 1.0,
            "exposure": [4500, 4500, 4500, 4600, 4700, 100],
            "min_poss": 4000,
        }
    )
    sample["reliable"] = sample.exposure.ge(sample.min_poss)
    study = Study(sample, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    table = ranking(study, 1997)
    assert table.Jugador.tolist() == ["A", "B"]
    assert table["± 1,96 EE"].eq(1.96).all()
    assert correlations(study).at[(4000, "RAPM año anterior"), "Pares"] == 2


@pytest.mark.data
def test_validated_regular_coverage_and_points_omitted(gold):
    # Independiente de los Parquet locales. Así también se ejecuta en una instalación limpia.
    assert gold.execute("SELECT count(*) FROM fact_lineup_stint").fetchone()[0] == 1_146_162
    totals = np.zeros(5, dtype=int)
    for year in range(1997, 2027):
        rows = read_season(gold, year)
        assert rows.season_type.eq("regular").all() and rows.season.eq(year).all()
        assert rows.game_validated.all() and rows.possessions_validated.all()
        assert rows[HOME + AWAY].notna().all().all()
        d = Season.build(rows)
        totals += [len(rows), len(d.margin), d.excluded, d.scoring_excluded, d.lost_points]
        assert np.isfinite(d.y).all()
        assert np.isclose(d.weight @ d.y / 100 + d.lost_points, rows.home_pts.sum() + rows.away_pts.sum())
    assert totals.tolist() == [1_052_121, 35_379, 181_950, 4661, 5474]
    assert read_season(gold, 2027).empty


@pytest.mark.data
def test_fit_real_season_and_traded_players(gold):
    with threadpool_limits(limits=1, user_api="blas"):
        rows = read_season(gold, 2016)
        d = Season.build(rows)
        cv = cross_validate(d, 2016)
        metrics = _validated(
            cv.assign(
                excluded=d.excluded,
                scoring_excluded=d.scoring_excluded,
                lost_points=d.lost_points,
                raw_mean=np.nan,
                spread=np.nan,
            ),
            RAPM_VALIDATION,
        )
        assert (
            metrics.query("model == 'rapm' and alpha == 2500").sse.item() < metrics.query("model == 'base'").sse.item()
        )
        players, _, _ = fit(d, 2500)
        halves = half_samples(d, 2016, 2500, repeats=2)
        assert halves.shape == (2, 2, len(players))
        assert not np.allclose(halves[0], halves[1], equal_nan=True)
    assert players.off_poss.sum() == players.def_poss.sum() == 5 * d.weight.sum()
    for role in ("off", "def"):
        assert abs(np.average(players[role + "_rapm"], weights=players[role + "_poss"])) < 1e-10
    assert players.rapm_se.gt(0).all()
    ids = (
        gold.execute(
            """
        SELECT player_id FROM obt_player_season WHERE season = ? AND n_teams > 1
    """,
            [2016],
        )
        .df()
        .player_id
    )
    traded = players.loc[players.player_id.isin(ids)]
    assert len(traded) > 10 and traded.player_id.is_unique
