"""T-57. Separación del ajuste retrospectivo y la evaluación temporal."""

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


def destination(value):
    # Dos defensores que se alternan con exposiciones distintas en cada ataque.
    side = np.array([1, 1, -1, -1])
    defense = np.tile(np.eye(2), (2, 1))
    return SimpleNamespace(
        players=["a", "b"],
        x=sparse.csr_matrix(np.column_stack([np.ones(4), side, np.zeros_like(defense), -defense])),
        weight=np.array([1.0, 3.0, 2.0, 2.0]),
        y=np.array([0.0, 4.0 * value, 10.0, 10.0]),
        game=np.zeros(4, dtype=int),
        side=side,
        margin=np.array([1.0]),
    )


def synthetic(last=7):
    for i, year in enumerate(range(1997, 2005)):
        players = pd.DataFrame(0.0, index=["a", "b"], columns=[*model.A, "off_rapm"])
        players.loc["a", "rim"] = i + 1
        players.loc["b", "luck"] = (i + 1) ** 2
        players = players.assign(off_poss=[5, 3], def_poss=[3, 5], team_poss=8.0, ranking_eligible=True)
        yield model.Closing(year, players, np.zeros(2)), destination(last if year == 2004 else i)


def test_each_transition_enters_memory_and_each_joint_fit_once():
    result = model.measure(synthetic(), lambda _: destination(999))
    assert set(result.temporal) == {2002, 2003, 2004}
    # Para la transición i los residuos son (-3i, i, 0, 0). La exposición
    # centrada por defensor es 0,75 + 1. La penalización se suma una vez.
    x, y = [], []
    for i, year in enumerate(range(1997, 2005)):
        mem = 3 * sum(range(i + 1)) / (5000 + 1.75 * i)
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
        weight = np.sqrt([1, 3, 2, 2])
        difference = np.array([0.0] * 6 + [-(i + 1), (i + 1) ** 2, -2 * mem])
        x.append(np.outer(weight * [0.75, -0.25, 0.5, -0.5], difference))
        y.append(weight * np.array([-3.0, 1.0, 0.0, 0.0]) * (i + 1))


def test_changing_future_regular_only_affects_past_via_published_coefficients():
    original, changed = [model.measure(synthetic(n), lambda _: destination(5)) for n in (7, 90)]
    for year in range(1997, 2004):
        pd.testing.assert_frame_equal(original.closings[year].players, changed.closings[year].players, check_exact=True)
        if year >= 2002:
            for name in ("A", "B"):
                pd.testing.assert_series_equal(
                    original.temporal[year][name], changed.temporal[year][name], check_exact=True
                )

    def before(scores):
        destination_year = scores.season + scores.target.eq("next_regular").astype(int)
        return scores[destination_year < 2004]

    pd.testing.assert_frame_equal(before(original.scores), before(changed.scores), check_exact=True)
    first, second = model.publication(original), model.publication(changed)
    for name in ("A", "B"):
        assert not np.allclose(original.published[name], changed.published[name])
        col = f"def_{name.lower()}"
        assert first.loc[0, col] != second.loc[0, col]
        assert (first.loc[first.season < 2002, col] != 0).all()
        np.testing.assert_allclose((first[col] * first.def_poss).groupby(first.season).sum(), 0, atol=1e-10)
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
    assert scores.season.min() == 2002 and len(scores) == 3 * (24 + 25)
    summary = model.compare(scores).set_index(["target", "model"])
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
