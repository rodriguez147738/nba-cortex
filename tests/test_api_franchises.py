"""Tests unitarios de las franquicias de la API (T-60) sobre un Gold sintético: historia, premios y líderes de cada una."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from test_api import _season_row, errors, get, make_gold

from src.api.main import create_app

NEW, RIVAL, GONE = 1, 2, 3      # NEW jugó antes como OLD y luego no tuvo equipo en 2002


def _team(season, abbr, name, franchise, **kw):
    return {"season": season, "team_abbr": abbr, "team_name": name, "franchise_id": franchise, "season_complete": season < 2027,
            "made_playoffs": False, "played_play_in": False, **kw}


def _record(season, abbr, w, l, season_type="regular"):
    return {"season": season, "season_type": season_type, "team_abbr": abbr, "g": w + l, "w": w, "l": l, "win_pct": w / (w + l)}


def _series(season, round_num, name, depth, winner, loser, day, result="4-1"):
    (winner_abbr, winner_id), (loser_abbr, loser_id) = winner, loser
    return {"series_id": f"{season}-R{round_num}-{winner_abbr}-{loser_abbr}", "season": season, "stage": "knockout",
            "round_num": round_num, "round_name": name, "depth_from_finals": depth, "winner_abbr": winner_abbr,
            "loser_abbr": loser_abbr, "winner_franchise_id": winner_id, "loser_franchise_id": loser_id,
            "series_result": result, "start_date": dt.datetime(season, 5, day)}


def _row(player_id, season, team, g, pts, **kw):
    return _season_row(player_id, player_id, team, g, pts, season=season, **kw)


OLD, NOW, RIV = ("OLD", NEW), ("NEW", NEW), ("RIV", RIVAL)
DATA = {
    "dim_season": [{"season": s, "league": "NBA", "season_complete": s < 2027} for s in (2000, 2001, 2003, 2027)],
    "dim_player": [{"player_id": i, "player_name": n} for i, n in
                   {"ana01": "Ana", "bea01": "Bea", "caro01": "Caro", "dora01": "Dora"}.items()],
    "dim_franchise": [
        {"franchise_id": NEW, "current_abbr": "NEW", "current_name": "New Team", "first_season": 2000, "last_season": 2027, "active": True},
        {"franchise_id": RIVAL, "current_abbr": "RIV", "current_name": "A Rival", "first_season": 2000, "last_season": 2027, "active": True},
        {"franchise_id": GONE, "current_abbr": "GON", "current_name": "A Gone Team", "first_season": 2000, "last_season": 2000,
         "active": False},
    ],
    "dim_team_season": [
        _team(2000, "OLD", "Old Team", NEW, division="Eastern", division_rank=2, made_playoffs=True),
        _team(2001, "OLD", "Old Team", NEW, conference="East", conference_rank=1, made_playoffs=True),
        _team(2003, "NEW", "New Team", NEW, conference="East", conference_rank=9, played_play_in=True),
        _team(2027, "NEW", "New Team", NEW, conference="East", made_playoffs=None, played_play_in=None),
        _team(2000, "RIV", "A Rival", RIVAL, made_playoffs=True), _team(2001, "RIV", "A Rival", RIVAL, made_playoffs=True),
        _team(2000, "GON", "A Gone Team", GONE),        # sin balance
    ],
    "fact_team_season": [
        _record(2000, "OLD", 40, 42), _record(2001, "OLD", 60, 22), _record(2003, "NEW", 38, 44), _record(2027, "NEW", 2, 0),
        _record(2000, "OLD", 5, 9, "playoffs"), _record(2001, "OLD", 8, 1, "playoffs"),
        _record(2000, "RIV", 50, 32), _record(2000, "RIV", 9, 5, "playoffs"),
    ],
    "fact_playoff_series": [
        # en 2000, OLD ganó la final de conferencia y perdió la final; en 2001, campeón
        _series(2000, 1, "Conference Finals", 1, OLD, ("GON", GONE), 1),
        _series(2000, 2, "Finals", 0, RIV, OLD, 20, "4-3"),
        _series(2001, 1, "Conference Finals", 1, OLD, ("GON", GONE), 1),
        _series(2001, 1, "Conference Finals", 1, RIV, ("GON", GONE), 1),
        _series(2001, 2, "Finals", 0, OLD, RIV, 20, "4-0"),
    ],
    "fact_player_season": [
        _row("ana01", 2000, "OLD", 80, 1000, trb=500, stl=10), _row("ana01", 2003, "NEW", 70, 900, trb=400, stl=20),
        _row("ana01", 2001, "RIV", 80, 5000),                                       # con otro equipo: no cuenta
        # traspasada en 2001: de su temporada, solo lo que hizo con OLD
        _row("bea01", 2001, "TOT", 80, 1700, n_teams=2),
        _row("bea01", 2001, "RIV", 50, 1200, total=False, stint=1),
        _row("bea01", 2001, "OLD", 30, 500, total=False, stint=2),
        _row("caro01", 2000, "OLD", 82, 1900), _row("dora01", 2001, "RIV", 82, 2500),
        _row("ana01", 2000, "OLD", 14, 300, season_type="playoffs"), _row("bea01", 2001, "OLD", 9, 90, season_type="playoffs"),
    ],
    "fact_player_game": [
        {"game_id": f"{season}{i}", "season": season, "season_type": "regular", "player_id": player, "player_name": player,
         "team_abbr": team, "win": win, "minutes": 30.0, "pts": 12, "trb": trb, "ast": 2, "stl": 0, "blk": 0,
         "game_date": dt.datetime(season, 1, i + 1)}
        for i, (season, player, team, win, trb) in enumerate([
            (2000, "ana01", "OLD", True, 11), (2003, "ana01", "NEW", True, 4), (2001, "ana01", "RIV", True, 15),
            (2001, "bea01", "RIV", True, 12), (2001, "bea01", "OLD", False, 12)])
    ],
    "fact_award_vote": [
        {"season": 2000, "award": "mvp", "player_id": "caro01", "player_name": "Caro", "winner": True},
        {"season": 2001, "award": "dpoy", "player_id": "bea01", "player_name": "Bea", "winner": True},
        {"season": 2001, "award": "mvp", "player_id": "ana01", "player_name": "Ana", "winner": True},           # con RIV
        {"season": 2000, "award": "mvp", "player_id": "ana01", "player_name": "Ana", "winner": False},
    ],
    "fact_finals_mvp": [{"season": 2001, "player_id": "bea01", "player_name": "Bea", "team_abbr": "OLD"}],
    "fact_all_league": [
        {"season": 2001, "selection_type": "All-NBA", "player_id": "bea01", "player_name": "Bea", "team_number": 2},
        {"season": 2000, "selection_type": "All-NBA", "player_id": "caro01", "player_name": "Caro", "team_number": 1},
        {"season": 2000, "selection_type": "All-Defense", "player_id": "ana01", "player_name": "Ana", "team_number": 1},
    ],
    # Bea, elegida cuando jugaba en RIV; a la fuente se le escapan espacios en algún nombre
    "fact_all_star": [{"season": 2001, "player_id": "bea01", "player_name": "Bea", "team_abbr": "RIV"},
                      {"season": 2000, "player_id": "caro01", "player_name": "Caro ", "team_abbr": "OLD"}],
}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with TestClient(create_app(make_gold(tmp_path_factory.mktemp("franchises") / "gold.duckdb", DATA))) as c:
        yield c


def test_franchises_add_up_their_whole_history(client):
    rival, new, gone = get(client, "/franchises")       # por nombre, y las desaparecidas al final
    assert [f["team_abbr"] for f in (rival, new, gone)] == ["RIV", "NEW", "GON"]
    assert (new["championships"], new["conference_titles"], rival["championships"]) == ([2001], [2000, 2001], [2000])
    assert (new["w"], new["l"], new["playoff_w"], new["playoff_l"]) == (140, 108, 13, 10)
    assert new["win_pct"] == pytest.approx(140 / 248)
    assert (new["n_seasons"], new["n_playoffs"], new["active"]) == (4, 2, True)
    # un nombre que sigue tras un hueco es otro tramo: la franquicia no tuvo equipo en medio
    assert [(n["team_name"], n["first_season"], n["last_season"]) for n in new["names"]] == [
        ("Old Team", 2000, 2001), ("New Team", 2003, 2003), ("New Team", 2027, 2027)]
    assert (gone["active"], gone["w"], gone["win_pct"], gone["playoff_w"]) == (False, None, None, None)
    assert (gone["championships"], gone["conference_titles"], gone["n_playoffs"]) == ([], [], 0)


def test_franchise_is_the_same_with_any_of_its_abbreviations(client):
    assert get(client, "/franchises/old") == get(client, "/franchises/NEW")
    for path in ("", "/leaders/regular", "/leaders/regular/pts"):
        assert get(client, f"/franchises/XYZ{path}", 404) == {"detail": "No existe la franquicia XYZ"}
        errors(client, f"/franchises/TOOLONG{path}")


def test_franchise_seasons_tell_how_far_it_got(client):
    seasons = get(client, "/franchises/NEW")["seasons"]
    assert [(s["season"], s["team_abbr"], s["w"], s["l"], s["playoff_w"]) for s in seasons] == [
        (2027, "NEW", 2, 0, None), (2003, "NEW", 38, 44, None), (2001, "OLD", 60, 22, 8), (2000, "OLD", 40, 42, 5)]
    current, play_in, champion, finalist = seasons
    assert (current["season_complete"], current["last_series"]) == (False, None)
    assert (play_in["played_play_in"], play_in["last_series"], play_in["conference_rank"]) == (True, None, 9)
    # la última serie, no la primera
    assert [(s["last_series"]["round_name"], s["last_series"]["won"], s["last_series"]["opponent_abbr"],
             s["last_series"]["series_result"]) for s in (champion, finalist)] == [
        ("Finals", True, "RIV", "4-0"), ("Finals", False, "RIV", "4-3")]
    assert (finalist["conference"], finalist["division"], finalist["division_rank"]) == (None, "Eastern", 2)


def test_franchise_awards_are_those_won_while_playing_for_it(client):
    def awards(abbr):
        return [(a["season"], a["kind"], a["team_number"], a["player_name"], a["teams"])
                for a in get(client, f"/franchises/{abbr}")["awards"]]

    both = ["RIV", "OLD"]
    # el premio de una temporada con dos equipos es de los dos; el MVP de las Finales y el All-Star, de uno
    assert awards("NEW") == [
        (2001, "finals_mvp", None, "Bea", ["OLD"]), (2001, "dpoy", None, "Bea", both), (2001, "all_nba", 2, "Bea", both),
        (2000, "mvp", None, "Caro", ["OLD"]), (2000, "all_nba", 1, "Caro", ["OLD"]), (2000, "all_defense", 1, "Ana", ["OLD"]),
        (2000, "all_star", None, "Caro", ["OLD"])]
    assert awards("RIV") == [
        (2001, "mvp", None, "Ana", ["RIV"]), (2001, "dpoy", None, "Bea", both), (2001, "all_nba", 2, "Bea", both),
        (2001, "all_star", None, "Bea", ["RIV"])]
    assert awards("GON") == []


def test_franchise_leaders_only_count_what_they_did_with_it(client):
    def lines(url, *fields):
        return [tuple(i[f] for f in fields) for i in get(client, url)["items"]]

    # Ana suma con los dos nombres y no lo de RIV; de Bea, solo sus partidos con OLD
    assert lines("/franchises/NEW/leaders/regular/pts", "rank", "player_name", "value", "g") == [
        (1, "Ana", 1900, 150), (1, "Caro", 1900, 82), (3, "Bea", 500, 30)]
    assert lines("/franchises/NEW/leaders/regular/pts", "n_seasons", "first_season", "last_season")[0] == (2, 2000, 2003)
    assert lines("/franchises/RIV/leaders/regular/pts", "player_name", "value") == [("Ana", 5000), ("Dora", 2500), ("Bea", 1200)]
    assert lines("/franchises/NEW/leaders/playoffs/pts", "player_name", "value") == [("Ana", 300), ("Bea", 90)]
    # las que se cuentan en los box scores, también: Bea ganó con RIV y no con OLD
    assert lines("/franchises/NEW/leaders/regular/wins", "player_name", "value", "games_missing") == [("Ana", 2, 148)]
    assert lines("/franchises/RIV/leaders/regular/wins", "player_name", "value") == [("Ana", 1), ("Bea", 1)]
    second = get(client, "/franchises/NEW/leaders/regular/pts", limit=1, offset=2)
    assert ([i["player_name"] for i in second["items"]], second["total"], second["stat"]) == (["Bea"], 3, "pts")
    errors(client, "/franchises/NEW/leaders/play_in")
    errors(client, "/franchises/NEW/leaders/regular/plus_minus")


def test_franchise_leaders_summary_has_every_career_stat(client):
    summary = get(client, "/franchises/OLD/leaders/regular")
    stats = {s["stat"]: s for s in summary["stats"]}
    assert list(stats) == [s["stat"] for s in get(client, "/career-leaders/regular")["stats"]]
    assert [(i["player_name"], i["value"]) for i in stats["stl"]["items"]] == [("Ana", 30)]
    assert stats["pts"]["items"] == get(client, "/franchises/NEW/leaders/regular/pts")["items"]
    # `since` es de la liga, no de la franquicia
    assert stats["trb"]["since"] == 2000 and stats["blk"]["items"] == []
