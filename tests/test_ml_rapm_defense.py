"""T-57 y T-58. Separación del ajuste retrospectivo y la evaluación temporal."""

import hashlib
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError
from scipy import sparse
from threadpoolctl import threadpool_limits

from src.ml import rapm_defense as model
from src.ml import rapm_informed as informed
from src.ml.schemas import DEFENSE


def destination(value, scale=1):
    # Dos defensores que se alternan con exposiciones distintas en cada ataque.
    side = np.array([1, 1, -1, -1])
    defense = np.tile(np.eye(2), (2, 1))
    return SimpleNamespace(
        players=["a", "b"],
        x=sparse.csr_matrix(np.column_stack([np.ones(4), side, defense[[0, 1, 1, 0]], -defense])),
        weight=scale * np.array([1.0, 3.0, 2.0, 2.0]),
        y=np.array([0.0, 4.0 * value, 10.0, 10.0]),
        game=np.zeros(4, dtype=int),
        side=side,
        margin=np.array([1.0]),
    )


def synthetic(last=7, scale=1):
    for i, year in enumerate(range(1997, 2005)):
        players = pd.DataFrame(0.0, index=["a", "b"], columns=[*model.A, *model.OFF])
        players.loc["a", "rim"] = i + 1
        players.loc["b", "luck"] = (i + 1) ** 2
        players.loc["a", "ast_pct"] = i + 1
        players = players.assign(off_poss=[5, 3], def_poss=[3, 5], team_poss=8.0, ranking_eligible=True)
        yield model.Closing(year, players, np.zeros(2)), destination(last if year == 2004 else i, scale)


def test_each_transition_enters_memory_and_each_joint_fit_once():
    # Una exposición alta hace visible el error de tomar los primeros coeficientes de B como A.
    scale = 1000
    result = model.measure(synthetic(scale=scale), lambda _: destination(999))
    assert set(result.temporal) == {2002, 2003, 2004}
    # Para la transición i los residuos son (-3i, i, 0, 0). La exposición
    # centrada por defensor es 0,75 + 1. La penalización se suma una vez.
    x, y = [], []
    for i, year in enumerate(range(1997, 2005)):
        mem = 3 * scale * sum(range(i + 1)) / (5000 + 1.75 * scale * i)
        np.testing.assert_allclose(result.closings[year].players.memory, [mem, -mem])
        if i >= 5:
            for name, cols in [
                ("A", ["def_rapm", "blk_pct", "stl_pct", "drb_pct", "pf_per100", "history_change", "rim", "luck"]),
                ("B", [*model.A, "memory"]),
            ]:
                # Resolución independiente a partir de las filas ponderadas apiladas.
                design = np.vstack(x)[:, : len(cols)]
                lhs = np.vstack([design, np.sqrt(50000) * np.eye(len(cols))])
                rhs = np.r_[np.concatenate(y), np.zeros(len(cols))]
                beta = result.temporal[year][name]
                assert list(beta.index) == cols
                np.testing.assert_allclose(beta, np.linalg.lstsq(lhs, rhs, rcond=None)[0], atol=1e-12)
            assert not np.allclose(result.temporal[year]["A"], result.temporal[year]["B"].loc[model.A])
        weight = np.sqrt(scale * np.array([1, 3, 2, 2]))
        difference = np.array([0.0] * 6 + [-(i + 1), (i + 1) ** 2, -2 * mem])
        x.append(np.outer(weight * [0.75, -0.25, 0.5, -0.5], difference))
        y.append(weight * np.array([-3.0, 1.0, 0.0, 0.0]) * (i + 1))


def test_offense_uses_all_seven_attacking_features_and_uncorrected_v1_residual():
    cols = ["off_rapm", "history_off_change", "usg_pct", "ast_pct", "orb_pct", "tov_pct", "ts_pct"]
    rng = np.random.default_rng(42)
    inputs = list(synthetic(scale=1000))
    baseline = model.measure(inputs, lambda _: destination(1))
    for closing, _ in inputs:
        closing.players[cols] = rng.normal(size=(2, 7))
    result = model.measure(inputs, lambda _: destination(1))
    x, y = [], []
    for i, (origin, _) in enumerate(inputs[:-1], 1):
        # Atacan a, b, b, a. Las dos últimas filas intercambian atacante y defensor.
        data = inputs[i][1]
        design = origin.players.loc[["a", "b", "b", "a"], cols].to_numpy()
        residual = data.y - design[:, 0]
        for pair in (slice(0, 2), slice(2, 4)):
            w = data.weight[pair]
            design[pair] -= np.average(design[pair], weights=w, axis=0)
            residual[pair] -= np.average(residual[pair], weights=w)
        x.append(np.sqrt(data.weight[:, None]) * design)
        y.append(np.sqrt(data.weight) * residual)
        if i >= 5:
            lhs = np.vstack([*x, np.sqrt(50000) * np.eye(7)])
            rhs = np.r_[np.concatenate(y), np.zeros(7)]
            expected = np.linalg.lstsq(lhs, rhs, rcond=None)[0]
            actual = result.temporal[1997 + i]["off"]
            assert list(actual.index) == cols
            np.testing.assert_allclose(actual, expected, atol=1e-12)
    # Variar solo las nuevas variables ofensivas no puede afectar a las defensas.
    for closing, _ in inputs:
        closing.players["off_rapm"] = 0.0
    changed = model.measure(inputs, lambda _: destination(1))
    for year in baseline.temporal:
        for name in ("A", "B"):
            pd.testing.assert_series_equal(
                baseline.temporal[year][name], changed.temporal[year][name], check_exact=True
            )
    for name in ("def_a", "def_b"):
        pd.testing.assert_series_equal(
            model.publication(baseline)[name], model.publication(changed)[name], check_exact=True
        )


def test_missing_attacker_falls_back_to_minus_one_and_zero_correction():
    origin, _ = next(synthetic())
    origin.players = origin.players.loc[["a"]].assign(memory=0.0, off_rapm=2.0)
    data = destination(1)
    residual, attack, _ = model.evaluate(origin, data, None, "next_regular", [])
    np.testing.assert_array_equal(attack[:, 0], [2, 0, 0, 2])
    assert not attack[[1, 2]].any()
    # El defensor b también falta, por lo que su −0,5 aporta +0,5 al ataque rival.
    np.testing.assert_allclose(residual, model.within(data, data.y - np.array([2.0, -0.5, -1.0, 2.5])))


def test_offensive_rates_use_minutes_and_possession_weights():
    raw = pd.DataFrame({"mp": [200.0, 600.0, 400.0, 100.0], "usg_pct": [0.1, 0.3, 0.2, np.nan]})
    weights = np.array([2.0, 3.0, 5.0, 1.0])
    # La media de los tres jugadores observados es 0,21. El cuarto recibe esa media.
    expected = np.array([-0.11 / 2, 0.09 * 0.75, -0.01 * 2 / 3, 0.0])
    expected -= expected @ weights / weights.sum()
    expected /= np.sqrt((expected**2) @ weights / weights.sum())
    actual = model.standardize(raw, ["usg_pct"], weights)
    np.testing.assert_allclose(actual.usg_pct, expected)


def test_changing_future_regular_only_affects_past_via_published_coefficients():
    original, changed = [model.measure(synthetic(n), lambda _: destination(5)) for n in (7, 90)]
    for year in range(1997, 2004):
        pd.testing.assert_frame_equal(original.closings[year].players, changed.closings[year].players, check_exact=True)
        if year >= 2002:
            for name in ("A", "B", "off"):
                pd.testing.assert_series_equal(
                    original.temporal[year][name], changed.temporal[year][name], check_exact=True
                )

    def before(scores):
        destination_year = scores.season + scores.target.eq("next_regular").astype(int)
        return scores[destination_year < 2004]

    pd.testing.assert_frame_equal(before(original.scores), before(changed.scores), check_exact=True)
    first, second = model.publication(original), model.publication(changed)
    for name in ("A", "B", "off"):
        assert not np.allclose(original.published[name], changed.published[name])
        col = "off_corrected" if name == "off" else f"def_{name.lower()}"
        assert first.loc[0, col] != second.loc[0, col]
        assert (first.loc[first.season < 2002, col] != 0).all()
        weights = first.off_poss if name == "off" else first.def_poss
        np.testing.assert_allclose((first[col] * weights).groupby(first.season).sum(), 0, atol=1e-10)
        bad = first.copy()
        bad.loc[0, col] += 1
        bad.loc[2, col] -= 1
        with pytest.raises(SchemaError):
            DEFENSE.validate(bad)


def test_temporal_comparison_uses_v1_and_pairs_seasons():
    rows = []
    for year in (2002, 2003):
        for name, value in [("v1", 100.0), ("A", 90.0), ("B", 80.0)]:
            rows.append(
                {
                    "season": year,
                    "model": name,
                    "target": "playoffs",
                    "games": 4,
                    "within_sse": value,
                    "margin_sse": value**2,
                }
            )
    result = model.compare(pd.DataFrame(rows)).set_index("model")
    for name, delta in [("A", -10.0), ("B", -20.0)]:
        np.testing.assert_allclose(result.loc[name, ["within_pct", "within_low", "within_high"]].astype(float), delta)
        assert result.loc[name, "rmse_delta"] == pytest.approx(delta / 2)


@pytest.mark.data
def test_all_seasons_centered_and_temporal_validation_against_independent_reference(gold):
    with gold.cursor() as con, threadpool_limits(1, user_api="blas"):
        result = model.measure(model.seasons(con), lambda year: informed.playoffs(con, year))
        published = model.publication(result)
    assert len(published) == 14568
    assert set(published.season) == set(range(1997, 2027))
    for name in ("def_a", "def_b"):
        weighted = (published[name] * published.def_poss).groupby(published.season).sum()
        np.testing.assert_allclose(weighted, 0.0, atol=1e-6)
        early = published[published.season < 2002]
        assert (early[name] - early.def_rapm).abs().groupby(early.season).max().gt(0.1).all()
    spread = published.loc[published.ranking_eligible].groupby("season").def_b.std()
    assert spread.between(1.54, 1.92).all()
    pairs = published.set_index(["season", "player_id"])
    for key, expected in [
        ((2026, "wembavi01"), [8.874, 8.933]),
        ((2021, "goberru01"), [6.005, 6.169]),
        ((2017, "greendr01"), [5.630, 6.110]),
        ((2002, "mutomdi01"), [5.397, 5.814]),
        ((2001, "robinda01"), [5.729, 5.808]),
        ((2005, "duncati01"), [5.205, 5.730]),
        ((2018, "holidjr01"), [2.115, 2.366]),
    ]:
        np.testing.assert_allclose(pairs.loc[key, ["def_a", "def_b"]].astype(float), expected, atol=0.0005, rtol=0)
    np.testing.assert_allclose(
        result.published["A"], [-0.1738, 0.4310, 0.1512, 0.0070, 0.1360, 1.8501, 0.3035, 0.3336], atol=0.00005
    )
    np.testing.assert_allclose(
        result.published["B"], [-0.3455, 0.4489, 0.1886, 0.0186, 0.1332, 1.5908, 0.2705, 0.3566, 0.3676], atol=0.00005
    )
    scores = result.scores
    assert scores.season.min() == 2002 and len(scores) == 6 * (24 + 25)
    summary = model.compare(scores).set_index(["target", "model"])
    check_offense(result, published, summary)
    for key, expected in [
        (("next_regular", "A"), -0.0207),
        (("next_regular", "B"), -0.0253),
        (("playoffs", "A"), -0.0104),
        (("playoffs", "B"), -0.0141),
    ]:
        assert summary.at[key, "within_pct"] == pytest.approx(expected, abs=0.00005)
    for name, expected in [("A", [0.032, -0.019, 0.082]), ("B", [0.044, -0.013, 0.101])]:
        actual = summary.loc[("playoffs", name), ["rmse_delta", "rmse_low", "rmse_high"]]
        np.testing.assert_allclose(actual, expected, atol=0.0005)


def check_offense(result, published, summary):
    # Huellas de la publicación de T-57 (f62aec8), a seis decimales para tolerar
    # diferencias numéricas de BLAS. Incluyen a todos los jugadores, incluso los no elegibles.
    ordered = published.sort_values(["season", "player_id"])
    for col, expected in {
        "def_a": "fa21effa1b8e7deb05ea4e7302a5b4b499bfaa8a78f75f2fd7496f45a00f64d1",
        "def_b": "4782ab35636cfe263360ba289d3388a4e476cc95227c0ca39262666395f5ea81",
    }.items():
        values = np.rint(ordered[col].to_numpy() * 1e6).astype("<i8")
        assert hashlib.sha256(values.tobytes()).hexdigest() == expected

    weighted = (published.off_corrected * published.off_poss).groupby(published.season).sum()
    np.testing.assert_allclose(weighted, 0.0, atol=1e-6)
    spread = published.loc[published.ranking_eligible].groupby("season").off_corrected.std()
    np.testing.assert_allclose([spread.min(), spread.max()], [2.0645, 2.6151], atol=0.00005)
    np.testing.assert_allclose(
        result.published["off"], [-0.1808, 1.2966, 0.2723, 0.3820, -0.0436, -0.0703, 0.1339], atol=0.00005
    )
    pairs = published.set_index(["season", "player_id"])
    for key, expected in [
        ((2025, "jokicni01"), [9.313, 10.890, 15.216, 15.247]),
        ((2010, "jamesle01"), [8.620, 10.425, 13.870, 14.092]),
        ((2016, "curryst01"), [8.631, 10.116, 11.065, 11.244]),
        ((2017, "westbru01"), [7.070, 9.593, 10.816, 10.624]),
        ((2009, "paulch01"), [6.791, 8.203, 11.335, 10.968]),
        ((1997, "jordami01"), [6.400, 8.338, 10.021, 9.712]),
        ((2026, "wembavi01"), [4.508, 4.361, 13.235, 13.294]),
        ((2021, "goberru01"), [2.201, 1.649, 7.653, 7.817]),
    ]:
        row = pairs.loc[key]
        off = row.off_corrected
        np.testing.assert_allclose([row.off_rapm, off, off + row.def_a, off + row.def_b], expected, atol=0.0005, rtol=0)
    for name, regular, playoffs, margin in [
        ("off", [-0.0108, -0.0163, -0.0057], [-0.0108, -0.0241, 0.0010], [0.058, 0.024, 0.089]),
        ("off_A", [-0.0319, -0.0399, -0.0241], [-0.0219, -0.0405, -0.0021], [0.0767, 0.0275, 0.1256]),
        ("off_B", [-0.0364, -0.0450, -0.0283], [-0.0263, -0.0468, -0.0055], [0.092, 0.032, 0.153]),
    ]:
        for target, expected in [("next_regular", regular), ("playoffs", playoffs)]:
            actual = summary.loc[(target, name), ["within_pct", "within_low", "within_high"]]
            np.testing.assert_allclose(actual, expected, atol=0.00005)
        actual = summary.loc[("playoffs", name), ["rmse_delta", "rmse_low", "rmse_high"]]
        np.testing.assert_allclose(actual, margin, atol=0.00005 if name == "off_A" else 0.0005)
