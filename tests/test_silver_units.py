"""Tests unitarios de las transformaciones Silver con datos sintéticos (no necesitan data/)."""
from __future__ import annotations

import pandas as pd
import pytest

from src.silver.games import clean_box_zeros
from src.silver.players import match_players
from src.silver.playoffs import series_from_games
from src.silver.team_seasons import _possessions


def _game(season, day, home, away, home_win):
    abbr = {1: "AAA", 2: "BBB", 3: "CCC", 4: "DDD"}
    return {"season": season, "game_date": pd.Timestamp(f"{season}-05-{day:02d}"), "home_franchise_id": home,
            "away_franchise_id": away, "home_team_abbr": abbr[home], "away_team_abbr": abbr[away], "home_win": home_win}


def test_series_rounds_and_champion():
    # Semifinales: 1 gana a 2 (2-1), 3 gana a 4 (2-0). Final: 3 gana a 1 (2-1).
    games = pd.DataFrame([
        _game(2000, 1, 1, 2, True), _game(2000, 2, 2, 1, True), _game(2000, 3, 1, 2, True),
        _game(2000, 1, 3, 4, True), _game(2000, 2, 4, 3, False),
        _game(2000, 10, 1, 3, False), _game(2000, 11, 3, 1, False), _game(2000, 12, 3, 1, True),
    ])
    s = series_from_games(games).set_index("winner_abbr")
    assert s.loc["CCC"].query("loser_abbr == 'AAA'")["round_name"].item() == "Finals"
    assert s.loc["CCC"].query("loser_abbr == 'AAA'")["series_result"].item() == "2-1"
    assert s.loc["AAA", "round_num"] == 1 and s.loc["AAA", "round_name"] == "Conference Finals"
    assert (s["depth_from_finals"] == 0).sum() == 1


def test_series_with_bye_team():
    # 4 tiene bye: juega solo la Final contra el ganador de 1-2.
    games = pd.DataFrame([
        _game(1950, 1, 1, 2, True), _game(1950, 2, 1, 2, True),
        _game(1950, 10, 4, 1, True), _game(1950, 11, 4, 1, True),
    ])
    s = series_from_games(games)
    final = s[s["depth_from_finals"] == 0].iloc[0]
    assert (final["winner_abbr"], final["loser_abbr"]) == ("DDD", "AAA")
    assert s["round_num"].max() == 2


def test_match_players_is_one_to_one_and_ordered():
    bb = pd.DataFrame({
        "player_id": ["jamesle01", "smithjo01", "smithjo02", "doncilu01"],
        "norm": ["lebron james", "john smith", "john smith", "luka doncic"],
        "birth_date": pd.to_datetime(["1984-12-30", "1950-01-01", "1960-01-01", None]),
        "from_season": [2004, 1972, 1982, 2019],
    })
    nba = pd.DataFrame({
        "nba_person_id": [2544, 10, 11, 1629029],
        "norm": ["lebron james", "john smith", "john smith", "luka doncic"],
        "birth_date": pd.to_datetime(["1984-12-30", "1950-01-01", "1960-01-01", None]),
        "from_season": [2004, 1972, 1982, 2019],
    })
    x = match_players(bb, nba).set_index("player_id")
    assert x.loc["jamesle01", "nba_person_id"] == 2544
    assert x.loc["smithjo01", "nba_person_id"] == 10 and x.loc["smithjo02", "nba_person_id"] == 11
    assert x.loc["doncilu01", "match_method"] == "name+debut"
    assert x["nba_person_id"].is_unique


def test_clean_box_zeros_marks_impossible_values_as_missing():
    cols = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]
    df = pd.DataFrame([
        dict.fromkeys(cols, 0),                                   # box score ausente
        {**dict.fromkeys(cols, 10), "tov": 0},                     # pérdidas no registradas
        {**dict.fromkeys(cols, 10), "orb": 0, "drb": 0},           # rebotes no registrados
        dict.fromkeys(cols, 10),                                   # completo
    ])
    out = clean_box_zeros(df)
    assert out.loc[0, cols].isna().all()
    assert pd.isna(out.loc[1, "tov"]) and out.loc[1, "fga"] == 10
    assert pd.isna(out.loc[2, "orb"]) and pd.isna(out.loc[2, "drb"])
    assert out.loc[3, cols].notna().all()


def test_possessions_formula_symmetric():
    row = {"fga": 88, "fta": 22, "orb": 10, "fg": 40, "tov": 14, "drb": 34,
           "opp_fga": 85, "opp_fta": 20, "opp_orb": 9, "opp_fg": 38, "opp_tov": 13, "opp_drb": 33}
    poss = _possessions(pd.DataFrame([row])).item()
    assert 90 < poss < 105
    swapped = {**{k.replace("opp_", "TMP_"): v for k, v in row.items() if k.startswith("opp_")},
               **{f"opp_{k}": v for k, v in row.items() if not k.startswith("opp_")}}
    swapped = {k.replace("TMP_", ""): v for k, v in swapped.items()}
    assert _possessions(pd.DataFrame([swapped])).item() == pytest.approx(poss)
