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
    select_alpha,
    split_stability,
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
    full, divided = fit(data, 2500)[0], fit(split, 2500)[0]
    # Al duplicar artificialmente dos ataques solo varía el divisor de sigma².
    sd = "rapm_posterior_sd"
    pd.testing.assert_frame_equal(full.drop(columns=sd), divided.drop(columns=sd), atol=1e-10)
    gram, _ = _cross_products(data.x, data.y, data.weight)
    penalized = gram + 2500 * np.diag([0, 0] + [1] * (len(gram) - 2))
    df = np.trace(np.linalg.solve(penalized, gram))
    np.testing.assert_allclose(divided[sd] / full[sd], np.sqrt((len(data.y) - df) / (len(split.y) - df)))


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
    np.testing.assert_allclose(frame.estimator_variability, expected, atol=1e-7)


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


def test_cv_excludes_all_rows_of_each_held_out_game(monkeypatch):
    from src.ml import rapm

    data = Season.build(_synthetic(60)[0])
    # Etiqueta inequívoca del partido para auditar lo que recibe el ajuste.
    data.y = data.game.astype(float)
    training = []
    original = rapm._cross_products

    def record(x, y, weight):
        training.append(set(y))
        return original(x, y, weight)

    monkeypatch.setattr(rapm, "_cross_products", record)
    cross_validate(data, 2016)
    split = folds(data.game, 5, [SEED, 2016])
    assert len(training) == 15
    for i, seen in enumerate(training):
        assert seen == set(data.game[split != i % 5])
        assert seen.isdisjoint(data.game[split == i % 5])


def test_cv_margin_is_home_minus_away():
    # Cinco partidos, uno por grupo. El modelo base predice la media de
    # los otros cuatro márgenes, con tres tramos iguales en cada partido.
    rows = _synthetic(15)[0]
    rows["home_pts"] = 106 + rows.game_id
    rows["away_pts"] = 100
    margins = 3 * (6 + np.arange(5))
    expected = (margins.sum() - margins) / 4
    cv = cross_validate(Season.build(rows), 2016)
    assert cv.loc[cv.model.eq("base"), "margin_sse"].item() == pytest.approx(np.sum((margins - expected) ** 2))


def test_split_halves_are_disjoint_and_complete(monkeypatch):
    from src.ml import rapm

    data = Season.build(_synthetic(60)[0])
    data.y = data.game.astype(float)
    seen = []
    original = rapm._cross_products

    def record(x, y, weight):
        seen.append(set(y))
        return original(x, y, weight)

    monkeypatch.setattr(rapm, "_cross_products", record)
    half_samples(data, 2016, 2500, repeats=3)
    assert len(seen) == 6
    for a, b in zip(seen[::2], seen[1::2], strict=True):
        assert a.isdisjoint(b)
        assert a | b == set(data.game)


def test_posterior_sd_includes_centering_and_joint_covariance():
    # Comparación independiente contra la matriz de covarianza densa.
    rows = _synthetic(60)[0]
    rows["home_poss"] = 70 + rows.index
    data = Season.build(rows)
    alpha = 2500
    frame = fit(data, alpha)[0]
    x = data.x.toarray()
    gram = x.T @ (data.weight[:, None] * x)
    inv = np.linalg.inv(gram + alpha * np.diag([0, 0] + [1] * (len(gram) - 2)))
    residual = data.y - x @ inv @ x.T @ (data.weight * data.y)
    sigma2 = np.sum(data.weight * residual**2) / (len(x) - np.trace(gram @ inv))
    n = len(frame)
    projection = np.zeros((2 * n, 2 * n))
    for section, w in [(slice(n), frame.off_poss), (slice(n, None), frame.def_poss)]:
        projection[section, section] = np.eye(n) - w.to_numpy() / w.sum()
    cov = sigma2 * projection @ inv[2:, 2:] @ projection.T
    separate = np.diag(cov)[:n] + np.diag(cov)[n:]
    variance = separate + 2 * np.diag(cov[:n, n:])
    assert not np.allclose(separate, variance)
    np.testing.assert_allclose(frame.rapm_posterior_sd, np.sqrt(variance), atol=1e-10)


def test_ranking_filter_scales_with_team_possessions_and_combines_transfers():
    for games in (50, 100):
        rows = _synthetic(games)[0]
        rows["game_id"] = np.arange(games)
        # El traspasado alcanza el 60 % entre dos equipos.
        rows[HOME[0]] = "bench_home"
        rows[AWAY[0]] = "bench_away"
        rows[HOME[1]] = "bench_other"
        rows.loc[rows.index < games * 0.3, HOME[0]] = "traded"
        rows.loc[(rows.index >= games * 0.3) & (rows.index < games * 0.6), AWAY[0]] = "traded"
        rows.loc[rows.index < games * 0.5, HOME[1]] = "other"
        rows.loc[rows.index < games * 58 // 100, HOME[2]] = "below_cutoff"
        # El visitante queda una posesión por debajo en ataque y justo en el corte de media.
        rows.loc[rows.index >= games * 0.4, AWAY[1]] = "asymmetric"
        rows.loc[games - 1, ["home_poss", "away_poss"]] = [101, 99]
        frame = fit(Season.build(rows), 2500)[0].set_index("player_id")
        assert frame.team_poss.eq(games * 100).all()
        assert frame.at["traded", "off_poss"] == games * 60
        assert frame.at["traded", "ranking_eligible"]
        assert not frame.at["other", "ranking_eligible"]
        assert frame.at["below_cutoff", "off_poss"] == frame.at["below_cutoff", "def_poss"] == games * 58
        assert not frame.at["below_cutoff", "ranking_eligible"]
        assert frame.at["asymmetric", "off_poss"] == games * 60 - 1
        assert frame.at["asymmetric", "def_poss"] == games * 60 + 1
        assert frame.at["asymmetric", "ranking_eligible"]


def test_split_stability_is_descriptive_without_a_cutoff():
    left = np.arange(6, dtype=float)
    halves = np.stack([left, left[::-1]])[None, :, :]
    table = split_stability(halves, np.full(6, 2500))
    assert table.correlation.item() == pytest.approx(-1)


def test_contract_rejects_bad_centering_and_inconsistent_flags():
    players, _, _ = fit(Season.build(_synthetic()[0]), 2500)
    players = players.assign(season=2016, season_type="regular")
    valid = _validated(players, RAPM)
    changes = [
        valid.assign(off_rapm=valid.off_rapm + 1, rapm=valid.rapm + 1),
        valid.assign(rapm=valid.rapm - 1),
        valid.assign(ranking_eligible=~valid.ranking_eligible),
        valid.assign(rapm_posterior_sd=-1.0),
        valid.assign(team_poss=-1.0),
        valid.assign(season=2027),
        valid.assign(season_type="playoffs"),
        valid.assign(alpha=np.arange(1, len(valid) + 1)),
        valid.assign(estimator_variability=-0.1),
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
            "estimator_variability": 1.0,
            "exposure": [4500, 4500, 4500, 4600, 4700, 100],
            "team_poss": 7000.0,
            "rapm_posterior_sd": 2.0,
        }
    )
    sample["ranking_eligible"] = sample.exposure.ge(0.6 * sample.team_poss)
    study = Study(sample, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    table = ranking(study, 1997)
    assert table.Jugador.tolist() == ["A", "B"]
    assert table["± 1,96 DT posterior"].eq(3.92).all()
    assert correlations(study).at[("Ranking", "RAPM año anterior"), "Pares"] == 2


@pytest.mark.data
def test_validated_regular_coverage_and_points_omitted(gold):
    # Independiente de los Parquet locales. Así también se ejecuta en una instalación limpia.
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
    assert players.estimator_variability.gt(0).all()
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


@pytest.mark.data
def test_report_uses_unique_regular_on_off_even_for_playoff_players(gold):
    from src.ml.rapm_report import regular_references

    refs = regular_references(gold)
    assert not refs.duplicated(["season", "player_id"]).any()
    distinct = gold.execute("""
        SELECT r.season, r.player_id, r.team_abbr, r.net_plus_minus_per_100_poss AS regular_value
        FROM fact_player_season_pbp r JOIN fact_player_playoff_on_off p USING (season, player_id, team_abbr)
        WHERE r.net_plus_minus_per_100_poss <> p.net_plus_minus_per_100_poss
    """).df()
    shared = refs.merge(distinct, on=["season", "player_id", "team_abbr"], validate="1:1")
    assert len(shared) > 0
    np.testing.assert_array_equal(shared.on_off, shared.regular_value)


@pytest.mark.data
def test_traded_player_reference_is_full_season_not_main_team(gold):
    from src.ml.rapm_report import regular_references

    refs = regular_references(gold)
    traded = gold.execute("""
        SELECT s.season, s.player_id, s.team_abbr, pbp.net_plus_minus_per_100_poss AS total
        FROM fact_player_season s JOIN fact_player_season_pbp pbp USING (season, player_id, team_abbr)
        WHERE s.season_type = 'regular' AND s.is_season_total AND s.n_teams > 1
          AND s.season BETWEEN 1997 AND 2026
    """).df()
    merged = traded.merge(refs, on=["season", "player_id", "team_abbr"], validate="1:1")
    assert len(merged) == len(traded) > 0
    np.testing.assert_array_equal(merged.on_off, merged.total)
