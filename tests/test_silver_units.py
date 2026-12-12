"""Tests unitarios de las transformaciones Silver con datos sintéticos (no necesitan data/)."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pytest

from src.common.bronze import sql_path
from src.silver.games import PLAYED_SQL, clean_box_zeros, clean_impossible, resolve_game_minutes, validate_starters
from src.silver.player_seasons import _per100_rename
from src.silver.players import match_players
from src.silver.playoffs import series_from_games, stage_from_game_id
from src.silver.team_seasons import _possessions

BOX = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]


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


def test_clean_impossible_nulls_unrecorded_attempts_and_rebound_split():
    ok = {"fg": 40, "fga": 85, "fg3": 10, "fg3a": 30, "ft": 15, "fta": 20, "orb": 10, "drb": 30, "trb": 40,
          "ast": 20, "stl": 5, "blk": 4, "tov": 12, "pf": 20}
    df = pd.DataFrame([
        ok,
        {**ok, "fg3": 21, "fg3a": 0},          # UTA 1984: 21 triples de 0 intentos
        {**ok, "orb": 0, "drb": 0},            # rebotes antes de 1974: 0 + 0 con total conocido
        {**ok, "fg3": 41, "fg3a": 50},         # más triples que canastas
    ])
    out = clean_impossible(df)
    assert out.loc[0, BOX].notna().all()
    assert out.loc[1, "fg3"] == 21 and pd.isna(out.loc[1, "fg3a"])
    assert out.loc[2, "trb"] == 40 and pd.isna(out.loc[2, "orb"]) and pd.isna(out.loc[2, "drb"])
    assert pd.isna(out.loc[3, "fg3"]) and pd.isna(out.loc[3, "fg3a"]) and out.loc[3, "fg"] == 40


def test_game_minutes_regulation_overtime_and_fallback():
    df = pd.DataFrame({
        "game_id": ["A", "A", "B", "B", "C", "C", "D", "D"],
        "team_minutes": [240, 240, 247, 240, 300, None, 265, 265],   # B: 49,4 min (error); C: 60 (error)
        "player_minutes": [None, None, None, None, 240.2, 239.9, None, None],
    })
    out = resolve_game_minutes(df).tolist()
    assert out[:2] == [48, 48]          # normal
    assert out[2:4] == [48, 48]         # el valor imposible se descarta y manda el otro equipo
    assert out[4:6] == [48, 48]         # respaldo: minutos sumados de los jugadores
    assert out[6:8] == [53, 53]         # una prórroga


def test_starters_only_kept_when_exactly_five():
    df = pd.DataFrame({
        "game_id": ["G"] * 13,
        "franchise_id": [1] * 6 + [2] * 7,
        "starter": [True] * 5 + [False] + [True] * 7,               # equipo 2: 7 "titulares"
    })
    out = validate_starters(df)
    assert out[:6].tolist() == [True] * 5 + [False]
    assert out[6:].isna().all()


def test_played_filter_keeps_zero_minute_steals():
    con = duckdb.connect()
    stats = ["minutes", "pts", "fga", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]
    rows = pd.DataFrame([
        {**dict.fromkeys(stats, 0), "name": "dnp"},
        {**dict.fromkeys(stats, 0), "stl": 1, "name": "robo"},
        {**dict.fromkeys(stats, 0), "blk": 1, "name": "tapón"},
        {**dict.fromkeys(stats, 0), "minutes": 0.4, "name": "segundos"},
    ])
    con.register("p", rows)
    kept = {r[0] for r in con.execute(f"SELECT name FROM p WHERE {PLAYED_SQL}").fetchall()}
    assert kept == {"robo", "tapón", "segundos"}


def test_per100_rename_keeps_ratings_separate():
    assert _per100_rename("x3p_per_100_poss") == "fg3_per100"
    assert _per100_rename("fg3_per_poss") == "fg3_per100"


def test_round_robin_games_form_their_own_series():
    """1954: SYR y BOS se cruzan en la liguilla y en la final de conferencia; no deben fusionarse."""
    games = pd.DataFrame([
        {**_game(1954, 1, 1, 2, True), "stage": "round_robin"},
        {**_game(1954, 2, 2, 1, False), "stage": "round_robin"},
        {**_game(1954, 3, 3, 4, True), "stage": "round_robin"},
        {**_game(1954, 10, 1, 2, True), "stage": "knockout"},
        {**_game(1954, 11, 2, 1, False), "stage": "knockout"},
        {**_game(1954, 20, 1, 3, True), "stage": "knockout"},
    ])
    s = series_from_games(games)
    assert (s["stage"] == "round_robin").sum() == 2
    knockout = s[s["stage"] == "knockout"].set_index("round_name")
    assert knockout.loc["Conference Finals", "series_result"] == "2-0"
    assert knockout.loc["Finals", "round_num"] == 3 and (s["depth_from_finals"] == 0).sum() == 1
    assert stage_from_game_id("0045300911") == "round_robin" and stage_from_game_id("0045300321") == "knockout"


def test_sql_path_escapes_quotes():
    assert sql_path(Path("C:/O'Neal/data.csv")) == "'C:/O''Neal/data.csv'"
    assert duckdb.connect().execute(f"SELECT {sql_path(Path('C:/O' + chr(39) + 'Neal'))}").fetchone()[0] == "C:/O'Neal"


def test_possessions_formula_symmetric():
    row = {"fga": 88, "fta": 22, "orb": 10, "fg": 40, "tov": 14, "drb": 34,
           "opp_fga": 85, "opp_fta": 20, "opp_orb": 9, "opp_fg": 38, "opp_tov": 13, "opp_drb": 33}
    poss = _possessions(pd.DataFrame([row])).item()
    assert 90 < poss < 105
    swapped = {**{k.replace("opp_", "TMP_"): v for k, v in row.items() if k.startswith("opp_")},
               **{f"opp_{k}": v for k, v in row.items() if not k.startswith("opp_")}}
    swapped = {k.replace("TMP_", ""): v for k, v in swapped.items()}
    assert _possessions(pd.DataFrame([swapped])).item() == pytest.approx(poss)
