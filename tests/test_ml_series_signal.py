"""T-61. Posesiones, contexto de los traspasados y señal de regular."""

import numpy as np
import pandas as pd
import pytest

from src.ml import series_history as history
from src.ml import series_signal as signal
from src.ml.series_history_validation import masked_possessions, paired_changes, roster_changes


def test_playoff_box_is_all_or_nothing_for_both_sides_of_the_whole_series():
    games = pd.DataFrame(
        {
            "season": [1985] * 4 + [1973] * 2 + [1974] * 2,
            "series_id": list("aaaabbcc"),
            "game_id": [1, 1, 2, 2, 3, 3, 4, 4],
            "pace": [90.0, 110.0] * 4,
            "duration": [48, 48, 53, 53, 48, 48, 48, 48],
            "fga": [80.0, 90.0, 90.0, 110.0, 80.0, 90.0, 80.0, 90.0],
            "fta": 25.0,
            "orb": 12.0,
            "tov": 16.0,
        }
    )
    np.testing.assert_allclose(history.playoff_possessions(games, 0.9), [90, 90, 103.5, 103.5, 97, 97, 90, 90])
    for name in ("fga", "fta", "orb", "tov"):
        bad = games.copy()
        bad.loc[2, name] = np.nan
        np.testing.assert_allclose(
            history.playoff_possessions(bad, 0.9), [97, 97, 97 * 53 / 48, 97 * 53 / 48, 97, 97, 90, 90]
        )


def test_transferred_context_uses_club_minutes_without_total():
    reg = pd.DataFrame({"season": [1970], "player_id": ["p"], "mp_per_g": [30.0]})
    teams = pd.DataFrame({"season": 1970, "team_abbr": ["A", "B"], "team_attack": [-3, 5], "team_defense": [2, -2]})
    for total in ["TOT", "2TM"]:
        minutes = pd.DataFrame(
            {"season": 1970, "team_abbr": ["A", "B", total], "player_id": "p", "mp": [300, 100, 400]}
        )
        row = history.add_context(reg, teams, minutes).iloc[0]
        np.testing.assert_allclose(row[history.CONTEXT].astype(float), [-1, 1, 6, -6, 6])


def test_mask_recomputes_league_base_without_counting_a_team_twice():
    coverage = pd.DataFrame({"season": 1974, "series_id": ["a", "b"], "box_complete": [False, True]})
    pace = pd.DataFrame({"season": 2005, "series_id": ["x", "x", "y"], "team_abbr": "A", "points": 100, "own_poss": 90})
    mixed = masked_possessions(pace, pace.assign(own_poss=110), coverage, 1974, 1983)
    assert mixed.own_poss.tolist() == [90, 90, 110]
    np.testing.assert_allclose(mixed.base, 100)


def test_regular_games_use_available_attempts_then_pace_with_nullable_fields():
    teams, _ = _games()
    t = teams.query("season_type=='regular' and season==1974").copy()
    t["tov"] = pd.Series(pd.NA, index=t.index, dtype="Int64")
    t["fga"] = pd.array([80, 80, 120, 120, pd.NA, 100], dtype="Int64")
    ratings = t.pts.to_numpy() * 100 / [80, 80, 120, 120, 100, 100]
    np.testing.assert_allclose(signal.regular_games(t).target, ratings - ratings.mean())


def test_missing_minutes_respect_known_times_game_limits_and_feasible_season_totals():
    rows = pd.DataFrame(
        {
            "season": 1975,
            "team_abbr": "A",
            "game_id": ["1"] * 6 + ["2"] * 6,
            "player_id": list("abcdef") * 2,
            "g": 2,
            "mp": [101, 101, 101, 101, 70, 31] * 2,
            "duration": [48] * 6 + [53] * 6,
            "minutes": [48] * 4 + [np.nan, np.nan] + [53] * 4 + [22, np.nan],
        }
    )
    x = signal.allocate_minutes(rows)
    np.testing.assert_allclose(x.groupby("game_id").minutes.sum(), [240, 265])
    np.testing.assert_allclose(x.groupby("player_id").minutes.sum(), rows.mp.iloc[:6], atol=1e-6)
    assert x.minutes.between(0, x.duration).all() and x.minutes.iloc[10] == 22
    # Un tiempo extra registrado hace que los conocidos superen la duración.
    rows.loc[4, "minutes"] = 48
    rows.loc[len(rows)] = [1975, "A", "1", "extra", 1, 10, 48, 10]
    rows.loc[5, "mp"] = 1
    rows.loc[10, "minutes"] = 53
    x = signal.allocate_minutes(rows)
    assert x.minutes.between(0, x.duration).all()
    np.testing.assert_allclose(x.groupby("game_id").minutes.sum(), [240, 265])


def _games():
    teams, players = [], []
    for season in range(1971, 1976):
        for kind in ("regular", "playoffs"):
            for n in range(3):
                for club, other in (("A", "B"), ("B", "A")):
                    game = {
                        "season": season,
                        "season_type": kind,
                        "team_abbr": club,
                        "game_id": f"{season}{kind}{n}",
                        "duration": 48.0,
                    }
                    teams.append(
                        dict(
                            **game,
                            opp_team_abbr=other,
                            is_home=(club == "A") == bool(n % 2),
                            pts=100 + (n * 10 if club == "A" else 0),
                            pace=100.0,
                            fga=90.0,
                            fta=0.0,
                            orb=5.0,
                            tov=15.0,
                        )
                    )
                    for i, mp in enumerate([48] * 4 + [12 * n, 48 - 12 * n]):
                        players.append(dict(**game, player_id=f"{club}{i}", minutes=float(mp)))
    return pd.DataFrame(teams), pd.DataFrame(players)


def test_signal_excludes_playoffs_future_and_older_games_and_uses_both_sides():
    teams, players = _games()
    p = players[history.KEY].drop_duplicates().assign(prior_off=0.0, prior_def=0.0)

    def estimate():
        return signal.signals(teams, players, p, (1974, 1974)).set_index("player_id")

    x = estimate()
    assert x.loc["A4", "game_attack"] > 0 and x.loc["B4", "game_defense"] < 0
    assert x.loc["A4", "game_attack"] == pytest.approx(-x.loc["B4", "game_defense"])
    for frame, col in [(teams, "pts"), (players, "minutes")]:
        excluded = ~frame.season.between(1972, 1974) | frame.season_type.eq("playoffs")
        frame.loc[excluded, col] = 0
    p.loc[p.season.eq(1975), "prior_off"] = 100
    pd.testing.assert_frame_equal(x, estimate(), check_exact=True)
    teams.loc[(teams.season == 1972) & (teams.team_abbr == "A"), "pts"] = 100
    assert estimate().loc["A4", "game_attack"] < x.loc["A4", "game_attack"]


def test_ridge_decay_matches_dense_reference_and_does_not_penalize_home_or_constant():
    teams, players = _games()
    t = signal.regular_games(teams.query("season_type=='regular' and 1972 <= season <= 1974")).reset_index(drop=True)
    p = players[players.game_id.isin(t.game_id)].assign(prior_off=0.0, prior_def=0.0)
    p.loc[p.player_id.eq("A4"), "prior_off"] = 1
    p.loc[p.player_id.eq("B5"), "prior_def"] = 2
    roster = p.pivot(index="game_id", columns="player_id", values="minutes").loc[t.game_id].to_numpy() / 48
    own = (
        np.array([col.startswith("A") for col in sorted(p.player_id.unique())])
        == t.team_abbr.eq("A").to_numpy()[:, None]
    )
    x = np.column_stack([roster * own, -roster * (~own), t.is_home.astype(int), np.ones(len(t))])
    y = t.target.to_numpy() - x[:, 4] - 2 * x[:, 23]
    w = np.sqrt(t.season.map({1972: 0.49, 1973: 0.7, 1974: 1.0})).to_numpy()
    a = np.vstack([w[:, None] * x, np.sqrt(40) * np.eye(24, 26)])
    expected = np.linalg.lstsq(a, np.r_[w * y, np.zeros(24)], rcond=None)[0]
    result = signal.signals(teams, players, p.drop_duplicates(history.KEY), (1974, 1974))
    np.testing.assert_allclose(result[history.SIGNAL].to_numpy().T.ravel(), expected[:24], atol=1e-10)


def test_roster_contrast_uses_old_priors_for_both_rotations():
    teams = pd.DataFrame(
        {
            "season": [1970] * 4 + [1971] * 4,
            "team_abbr": list("ABCD") * 2,
            "team_attack": [0] * 4 + [1, -1, 0, 0],
            "team_defense": 0,
        }
    )
    minutes = teams[["season", "team_abbr"]].assign(mp=100, player_id=list("abcd") + list("bacd"))
    priors = minutes[history.KEY].assign(prior_off=[1, 3, 2, 2, 99, -99, 5, 0], prior_def=0)
    x = roster_changes(teams, minutes, priors, 1970, 1970)
    np.testing.assert_allclose(x.prior_off, [10, -10, 0, 0], atol=1e-10)


def test_paired_validation_aligns_rows_and_bootstraps_seasons():
    ref = pd.DataFrame(
        {
            "season": [2000, 2001],
            "series_id": ["s", "t"],
            "player_id": "p",
            "possessions": 250,
            "series_rank": 1,
            "impact": 0,
        }
    )
    old = ref.assign(impact=2)
    new = ref.iloc[::-1].assign(impact=1)
    assert paired_changes(ref, old, new)["mse_change_pct"] == [-75] * 3
    with pytest.raises(ValueError):
        paired_changes(ref, old, new.iloc[:1])
