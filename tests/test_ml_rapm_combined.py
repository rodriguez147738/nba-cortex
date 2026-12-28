"""T-56. Identidad, corte temporal, penalización y rankings del RAPM combinado."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pandera.errors import SchemaError
from threadpoolctl import threadpool_limits

from src.ml import rapm
from src.ml import rapm_combined as model
from src.ml import rapm_combined_report as report
from src.ml import rapm_informed as informed
from src.ml.schemas import COMBINED, COMBINED_METRICS, COMBINED_VERSION


def test_prior_preserves_roles_and_does_not_redistribute_missing_weights():
    current = pd.DataFrame({"obpm": [8.0, 2.0], "dbpm": [-2.0, 1.0]}, index=["a", "b"])
    past = pd.DataFrame({"obpm": [6.0, 4.0], "dbpm": [2.0, -3.0]}, index=["c", "a"])
    previous = pd.DataFrame({"off_rapm": [2.0], "def_rapm": [4.0]}, index=["a"])
    actual = model.combined_prior(["b", "a", "c"], current, past, previous)
    # b es novato, a tiene historial completo, c solo tiene el box del año anterior.
    np.testing.assert_array_equal(actual, [[0.5, 5.5, 0.75], [0.375, -0.75, 0.25]])


def test_within_error_removes_team_game_means_and_weights_by_possessions():
    d = SimpleNamespace(
        game=np.array([0, 0, 1, 1, 0, 0, 1, 1]),
        side=np.repeat([1.0, -1.0], 4),
        weight=np.array([1.0, 3.0, 1.0, 1.0, 2.0, 2.0, 2.0, 2.0]),
        y=np.array([0.0, 4.0, 5.0, 5.0, 9.0, 9.0, 1.0, 3.0]),
    )
    # Medias por equipo y partido de 3, 5, 9 y 2, respectivamente.
    assert model.within_error(d, np.zeros(8)) == pytest.approx(16.0)
    assert model.within_error(d, np.repeat([3.0, 5.0, 9.0, 2.0], 2)) == pytest.approx(16.0)


def test_rankings_filter_before_ranking_and_handle_transfers_and_ties():
    sample = pd.DataFrame(
        {
            "season": [2001, 2002, 2002, 2001],
            "player_id": ["a", "a", "b", "b"],
            "rapm": [12.0, 10.0, 10.0, 8.0],
            "off_poss": [45, 46, 45, 70],
            "def_poss": [44, 44, 46, 70],
            "team_poss": 100.0,
            "rapm_posterior_sd": 1.0,
            "player_name": ["A", "A", "B", "B"],
            "main_team_abbr": "DEN",
            "off_rapm": 5.0,
            "def_rapm": [7.0, 5.0, 5.0, 3.0],
            "mp": 100.0,
        }
    )
    sample["ranking_eligible"] = model.ranking_eligible(sample.off_poss, sample.def_poss, sample.team_poss)
    assert sample.ranking_eligible.tolist() == [False, True, True, True]
    ordered = report.ranked(sample)
    assert ordered.extended_rank.tolist() == [1, 2, 2, 4]
    assert pd.isna(ordered.eligible_rank.iloc[0])
    assert ordered.eligible_rank.iloc[1:].tolist() == [1, 1, 3]
    np.testing.assert_allclose(ordered.share.iloc[:3], [0.445, 0.45, 0.455])
    np.testing.assert_allclose(ordered.margin, 1.96)
    assert report.ranking(ordered, unique=True)["Total"].tolist() == [10.0, 10.0]
    assert report.ranking(ordered, eligible=False, unique=True)["Total"].tolist() == [12.0, 10.0]
    sample.loc[0, ["off_poss", "def_poss"]] = [20, 19]
    sample.loc[1, ["off_poss", "def_poss", "ranking_eligible"]] = [20, 20, False]
    ordered = report.ranked(sample)
    assert pd.isna(ordered.extended_rank.iloc[0]) and pd.isna(ordered.year_rank.iloc[0])
    assert report.ranking(ordered, eligible=False)["Total"].tolist() == [10.0, 10.0, 8.0]
    assert report.additional_seasons(ordered)["Total"].tolist() == [10.0]
    assert report.annual_leaders(ordered, 2001, 2002).loc[2001, ("20 %", "Jugador")] == "B"


@pytest.mark.data
def test_playoffs_1998_match_independent_transfer_errors(gold, monkeypatch):
    """Réplica de Claude con el ajuste congelado al cierre de la regular de 1998."""
    monkeypatch.setattr(rapm, "YEARS", range(1997, 1999))
    with threadpool_limits(1, user_api="blas"):
        _, scores = model.measure(gold)
    expected = {
        "pure": [46121651.151942104, 44296245.96425073, 11514.292411847473],
        "blend": [46103755.56861456, 44277178.70902366, 11312.54032836182],
        "closing": [46099072.37112185, 44279341.89460142, 11354.895155487198],
        "previous": [46099783.25725191, 44234441.77807295, 11985.380494475288],
        "combined": [46106415.4884878, 44255634.393412486, 11632.756155641368],
    }
    assert scores.season.eq(1998).all() and scores.target.eq("playoffs").all()
    errors = scores.set_index("model", verify_integrity=True)[["sse", "within_sse", "margin_sse"]]
    assert set(errors.index) == set(expected)
    np.testing.assert_allclose(errors.loc[list(expected)], list(expected.values()), rtol=1e-9)


@pytest.mark.data
def test_roll_forward_uses_only_previous_pure_and_preserves_1997_without_rapm(gold, monkeypatch):
    monkeypatch.setattr(rapm, "YEARS", range(1997, 2000))
    with threadpool_limits(1, user_api="blas"):
        players, scores = model.measure(gold)
        year = rapm.Season.build(rapm.read_season(gold, 1998))
        previous = rapm.fit(year, 2500)[0].set_index("player_id")
    checked = players.assign(model_version=COMBINED_VERSION)[list(COMBINED.columns)]
    COMBINED.validate(checked)
    COMBINED_METRICS.validate(scores.assign(model_version=COMBINED_VERSION))
    assert checked.alpha.eq(7000).all()
    assert not checked.loc[checked.season.eq(1997), "has_previous_rapm"].any()
    assert set(zip(scores.season, scores.target, strict=True)) == {
        (1998, "playoffs"),
        (1998, "next_regular"),
        (1999, "playoffs"),
    }
    for year in (1997, 1999):
        part = checked.loc[checked.season.eq(year)].set_index("player_id")
        bpm = informed.box(gold, year).reindex(part.index)
        last = informed.box(gold, year - 1).reindex(part.index)
        for side, stat, default, old_default in [("off", "obpm", -1.5, -2.0), ("def", "dbpm", -0.5, -0.5)]:
            historical = 0.0 if year == 1997 else previous[side + "_rapm"].reindex(part.index).fillna(0.0)
            expected = 0.5 * bpm[stat].fillna(default) + 0.25 * last[stat].fillna(old_default) + 0.25 * historical
            np.testing.assert_allclose(part[side + "_prior"], expected, atol=1e-10)
    bad = checked.copy()
    bad.loc[0, "ranking_eligible"] = not bad.loc[0, "ranking_eligible"]
    with pytest.raises(SchemaError):
        COMBINED.validate(bad)


@pytest.mark.data
def test_combined_2023_matches_independent_reference_and_defensive_sign(gold):
    with threadpool_limits(1, user_api="blas"):
        prior_data = rapm.Season.build(rapm.read_season(gold, 2022))
        pure = rapm.fit(prior_data, 2500)[0].set_index("player_id")
        data = rapm.Season.build(rapm.read_season(gold, 2023))
        fit = model.fit(data, 2023, informed.box(gold, 2023), informed.box(gold, 2022), pure)
    row = fit.players.loc["jokicni01"]
    assert row.off_prior + row.def_prior == pytest.approx(11.4305666, abs=1e-6)
    assert row.off_rapm == pytest.approx(8.398588, abs=1e-6)
    assert row.def_rapm == pytest.approx(3.794724, abs=1e-6)
    assert row.rapm_posterior_sd == pytest.approx(1.7249184, abs=1e-6)
    assert row.ranking_eligible
    assert row.off_poss == 4809 and row.def_poss == 4766
