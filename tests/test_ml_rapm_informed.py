"""T-51. La información de cierre solo se contrasta con muestras posteriores."""

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError

from src.ml import rapm
from src.ml import rapm_informed as informed
from src.ml.schemas import INFORMED_METRICS, INFORMED_VERSION


def test_prior_follows_player_not_order_and_uses_role_specific_defaults():
    bpm = pd.DataFrame({"obpm": [4.0], "dbpm": [-1.0]}, index=["known"])
    previous = pd.DataFrame({"off_rapm": [1.0], "def_rapm": [3.0]}, index=["known"])
    ids = ["rookie", "known"]
    np.testing.assert_array_equal(informed.prior(ids, bpm, previous), [[-1.0, 2.5], [-0.25, 1.0]])
    np.testing.assert_array_equal(informed.prior(ids, bpm), [[-0.75, 2.0], [-0.25, -0.5]])


def test_informed_ridge_matches_augmented_least_squares_without_penalizing_home():
    rng = np.random.default_rng(42)
    x = rng.normal(size=(100, 8))
    x[:, 0] = 1
    y = rng.normal(size=100)
    w = rng.uniform(1, 10, 100)
    mean = rng.normal(size=(2, 3))
    stats = (x.T @ (x * w[:, None]), x.T @ (y * w))
    beta, _ = informed.solve(stats, 4000, mean)
    design = np.vstack([np.sqrt(w)[:, None] * x, np.sqrt(4000) * np.eye(8)[2:]])
    target = np.r_[np.sqrt(w) * y, np.sqrt(4000) * mean.ravel()]
    np.testing.assert_allclose(beta, np.linalg.lstsq(design, target, rcond=None)[0], atol=1e-10)
    zero, _ = informed.solve(stats, 2500, np.zeros_like(mean))
    np.testing.assert_array_equal(zero, rapm._coefficients(stats, 2500))


def test_regular_validation_forbids_closing_information():
    row = {
        "season": 2016,
        "target": "regular_cv",
        "model": "closing",
        "sse": 1.0,
        "margin_sse": 2.0,
        "games": 1,
        "poss": 200.0,
        "model_version": INFORMED_VERSION,
    }
    with pytest.raises(SchemaError):
        INFORMED_METRICS.validate(pd.DataFrame([row]))


@pytest.mark.data
def test_regular_prior_and_out_of_sample_seasons(gold):
    from threadpoolctl import threadpool_limits

    with threadpool_limits(1, user_api="blas"):
        data = rapm.Season.build(rapm.read_season(gold, 2016))
        stats = rapm._cross_products(data.x, data.y, data.weight)
        bpm = informed.box(gold, 2016)
        mean = informed.prior(data.players, bpm)
        frame = informed.estimate(data, stats, 5000, mean)
        assert frame.index.is_unique and frame.rapm_posterior_sd.gt(0).all()
        assert abs(frame.off_poss @ frame.off_rapm) < 1e-6
        assert abs(frame.def_poss @ frame.def_rapm) < 1e-6
        source = informed.Source(2016, np.array([105.0, 1.0]), frame, bpm, frame, None)
        target = informed.playoffs(gold, 2016)
        assert len(target.margin) == 86
        first = source.transfer(target, "playoffs")
        target.y[:] += 1
        second = source.transfer(target, "playoffs")
        assert not first.sse.equals(second.sse)
        pd.testing.assert_series_equal(first.margin_sse, second.margin_sse)
        assert first.games.nunique() == first.poss.nunique() == 1
