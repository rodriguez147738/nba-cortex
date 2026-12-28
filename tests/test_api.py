"""Tests unitarios de la API (T-13) sobre un Gold sintético mínimo: no necesitan los datos reales."""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pytest
from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.schemas import GameSummary, Page
from src.common import paths

V1 = "/api/v1"
BOX = "fg BIGINT, fga BIGINT, fg3 BIGINT, fg3a BIGINT, ft BIGINT, fta BIGINT, orb BIGINT, drb BIGINT, trb BIGINT, " \
      "ast BIGINT, stl BIGINT, blk BIGINT, tov BIGINT, pf BIGINT"
SCHEMA = {
    "dim_season": "season BIGINT, league VARCHAR, era INTEGER, era_name VARCHAR, season_complete BOOLEAN, "
                  "n_teams BIGINT, champion_abbr VARCHAR, runner_up_abbr VARCHAR, finals_result VARCHAR, "
                  "has_three_point_line BOOLEAN",
    "dim_player": "player_id VARCHAR, player_name VARCHAR, nba_person_id BIGINT, position VARCHAR, height_in BIGINT, "
                  "weight_lb BIGINT, birth_date TIMESTAMP, country VARCHAR, colleges VARCHAR, from_season BIGINT, "
                  "to_season BIGINT, hall_of_fame BOOLEAN, draft_year BIGINT, draft_round BIGINT, draft_number BIGINT",
    "dim_team_season": "season BIGINT, team_abbr VARCHAR, team_name VARCHAR, franchise_id BIGINT, "
                       "season_complete BOOLEAN, conference VARCHAR, division VARCHAR, conference_rank BIGINT, "
                       "division_rank BIGINT, league_rank BIGINT, made_playoffs BOOLEAN, played_play_in BOOLEAN",
    "fact_game": "game_id VARCHAR, season BIGINT, season_type VARCHAR, game_date TIMESTAMP, home_franchise_id BIGINT, "
                 "home_team_abbr VARCHAR, away_franchise_id BIGINT, away_team_abbr VARCHAR, home_pts BIGINT, "
                 "away_pts BIGINT, game_label VARCHAR, series_game_number BIGINT, attendance BIGINT, series_id VARCHAR",
    "fact_team_game": f"game_id VARCHAR, franchise_id BIGINT, team_abbr VARCHAR, is_home BOOLEAN, win BOOLEAN, "
                      f"pts BIGINT, game_minutes DOUBLE, {BOX}, filled_from_players VARCHAR[]",
    "fact_player_game": f"game_id VARCHAR, season BIGINT, season_type VARCHAR, game_date TIMESTAMP, "
                        f"nba_person_id BIGINT, player_id VARCHAR, player_name VARCHAR, "
                        f"franchise_id BIGINT, team_abbr VARCHAR, is_home BOOLEAN, win BOOLEAN, starter BOOLEAN, minutes DOUBLE, "
                        f"pts BIGINT, {BOX}, plus_minus BIGINT",
    "fact_player_game_absence": "game_id VARCHAR, nba_person_id BIGINT, player_id VARCHAR, player_name VARCHAR, "
                                "franchise_id BIGINT, team_abbr VARCHAR, status VARCHAR, category VARCHAR, reason VARCHAR",
    "fact_player_season": "season BIGINT, season_type VARCHAR, player_id VARCHAR, player_name VARCHAR, "
                          "team_abbr VARCHAR, is_season_total BOOLEAN, n_teams BIGINT, stint BIGINT, age BIGINT, "
                          "pos VARCHAR, "
                          "g BIGINT, gs BIGINT, "
                          "mp DOUBLE, fg BIGINT, fga BIGINT, fg3 BIGINT, fg3a BIGINT, ft BIGINT, fta BIGINT, "
                          "orb BIGINT, drb BIGINT, trb BIGINT, ast BIGINT, stl BIGINT, blk BIGINT, tov BIGINT, "
                          "pf BIGINT, pts BIGINT, fg_pct DOUBLE, fg3_pct DOUBLE, "
                          "ft_pct DOUBLE, efg_pct DOUBLE, ts_pct DOUBLE, fg3a_rate DOUBLE, fta_rate DOUBLE, "
                          "orb_pct DOUBLE, drb_pct DOUBLE, trb_pct DOUBLE, ast_pct DOUBLE, stl_pct DOUBLE, "
                          "blk_pct DOUBLE, tov_pct DOUBLE, usg_pct DOUBLE, off_rtg DOUBLE, def_rtg DOUBLE, per DOUBLE, "
                          "ows DOUBLE, dws DOUBLE, ws DOUBLE, ws_per_48 DOUBLE, obpm DOUBLE, dbpm DOUBLE, bpm DOUBLE, "
                          "vorp DOUBLE",
    "fact_player_season_pbp": "season BIGINT, player_id VARCHAR, team_abbr VARCHAR, "
                              "on_court_plus_minus_per_100_poss DOUBLE, net_plus_minus_per_100_poss DOUBLE",
    "fact_player_playoff_on_off": "season BIGINT, player_id VARCHAR, team_abbr VARCHAR, on_minutes DOUBLE, "
                                  "on_pts BIGINT, on_opp_pts BIGINT, on_poss BIGINT, on_opp_poss BIGINT, "
                                  "off_minutes DOUBLE, off_pts BIGINT, off_opp_pts BIGINT, off_poss BIGINT, "
                                  "off_opp_poss BIGINT, on_court_plus_minus_per_100_poss DOUBLE, "
                                  "net_plus_minus_per_100_poss DOUBLE",
    "fact_team_season": "season BIGINT, season_type VARCHAR, team_abbr VARCHAR, g BIGINT, w BIGINT, l BIGINT, "
                        "win_pct DOUBLE, mov DOUBLE, srs DOUBLE, off_rtg DOUBLE, def_rtg DOUBLE, net_rtg DOUBLE, "
                        "pace DOUBLE",
    "fact_playoff_series": "series_id VARCHAR, season BIGINT, stage VARCHAR, round_num BIGINT, round_name VARCHAR, "
                           "depth_from_finals BIGINT, winner_abbr VARCHAR, loser_abbr VARCHAR, "
                           "winner_franchise_id BIGINT, "
                           "loser_franchise_id BIGINT, winner_wins BIGINT, loser_wins BIGINT, "
                           "series_result VARCHAR, games BIGINT, start_date TIMESTAMP, end_date TIMESTAMP",
    "fact_award_vote": "season BIGINT, award VARCHAR, player_id VARCHAR, player_name VARCHAR, first_place_votes DOUBLE, "
                       "points_won DOUBLE, award_share DOUBLE, winner BOOLEAN",
    "fact_finals_mvp": "season BIGINT, player_id VARCHAR, player_name VARCHAR, team_abbr VARCHAR",
    "fact_all_league": "season BIGINT, selection_type VARCHAR, player_id VARCHAR, player_name VARCHAR, "
                       "position VARCHAR, team_number BIGINT",
    "fact_all_star": "season BIGINT, player_id VARCHAR, player_name VARCHAR, all_star_team VARCHAR, replaced BOOLEAN",
    "fact_draft_pick": "season BIGINT, round BIGINT, overall_pick BIGINT, team_abbr VARCHAR, player_id VARCHAR, "
                       "player_name VARCHAR, college VARCHAR",
}
GSW, CLE, LAL, SAC = 1610612744, 1610612739, 1610612747, 1610612758
G7 = "0041500407"
PLAY_IN = "0051500101"


def _season_row(player_id, name, team, g, pts, total=True, season_type="regular", stint=None, **kw):
    """stint por defecto: 0 en la fila TOT y 1 en la de un solo equipo (los traspasados lo indican)."""
    return {"season": 2016, "season_type": season_type, "player_id": player_id, "player_name": name,
            "team_abbr": team, "is_season_total": total, "stint": (0 if team == "TOT" else 1) if stint is None else stint,
            "g": g, "gs": g, "mp": 30.0 * g, "pts": pts, **kw}


def _g7_player(nba_person_id, player_id, name, team, franchise_id, is_home, starter, minutes, pts):
    return {"game_id": G7, "season": 2016, "season_type": "playoffs", "game_date": dt.datetime(2016, 6, 19),
            "nba_person_id": nba_person_id, "player_id": player_id, "player_name": name, "franchise_id": franchise_id,
            "team_abbr": team, "is_home": is_home, "starter": starter, "minutes": minutes, "pts": pts}


DATA = {
    "dim_season": [
        {"season": 2016, "league": "NBA", "era": 3, "era_name": "E3", "season_complete": True, "n_teams": 30,
         "champion_abbr": "CLE", "runner_up_abbr": "GSW", "finals_result": "4-3", "has_three_point_line": True},
        {"season": 2027, "league": "NBA", "era": 3, "era_name": "E3", "season_complete": False, "n_teams": 30,
         "has_three_point_line": True},
        {"season": 1960, "league": "NBA", "era": 0, "era_name": "E0", "season_complete": True, "n_teams": 8,
         "has_three_point_line": False},
    ],
    "dim_player": [
        {"player_id": "curryst01", "player_name": "Stephen Curry", "nba_person_id": 201939, "from_season": 2010,
         "to_season": 2027, "birth_date": dt.datetime(1988, 3, 14), "draft_year": 2009, "draft_round": 1,
         "draft_number": 7},
        {"player_id": "doncilu01", "player_name": "Luka Dončić", "nba_person_id": 1629029, "from_season": 2019,
         "to_season": 2027},
        {"player_id": "duranke01", "player_name": "Kevin Durant", "nba_person_id": 201142, "from_season": 2008,
         "to_season": 2027},
        {"player_id": "smithax01", "player_name": "Axb Smith", "from_season": 1990, "to_season": 1991},
        # letras que NFKD no descompone, apóstrofos y puntos; draft -1 = no drafteado en Gold
        {"player_id": "pleisti01", "player_name": "Tibor Pleiß", "from_season": 2016, "to_season": 2016,
         "draft_year": 2010, "draft_round": 2, "draft_number": 31},
        {"player_id": "gudmupe01", "player_name": "Pétur Guðmundsson", "from_season": 1982, "to_season": 1989},
        {"player_id": "asikom01", "player_name": "Ömer Aşık", "from_season": 2011, "to_season": 2019},
        {"player_id": "onealsh01", "player_name": "Shaquille O'Neal", "from_season": 1993, "to_season": 2011},
        {"player_id": "smithjr01", "player_name": "J.R. Smith", "from_season": 2005, "to_season": 2020,
         "draft_year": -1, "draft_round": -1, "draft_number": -1},
        # centinelas mixtos de la NBA (no drafteados) y elecciones que solo tiene BBRef
        {"player_id": "mccontj01", "player_name": "T.J. McConnell", "from_season": 2016, "to_season": 2027,
         "draft_year": 2015, "draft_round": 0, "draft_number": -1},
        {"player_id": "norveza01", "player_name": "Zach Norvell", "from_season": 2020, "to_season": 2020,
         "draft_year": 2019, "draft_round": -22, "draft_number": -22},
        {"player_id": "higgske01", "player_name": "Kenny Higgs", "from_season": 1979, "to_season": 1983,
         "draft_year": -1, "draft_round": -1, "draft_number": -1},
        {"player_id": "sabonar01", "player_name": "Arvydas Sabonis", "from_season": 1996, "to_season": 2003},
        {"player_id": "oldpick01", "player_name": "Old Pick", "from_season": 1950, "to_season": 1952,
         "draft_year": 1949, "draft_round": 1, "draft_number": -1},
        {"player_id": "noyear01", "player_name": "No Year", "from_season": 1960, "to_season": 1962,
         "draft_year": -1, "draft_round": 2, "draft_number": 15},
        {"player_id": "latepick01", "player_name": "Late Pick", "from_season": 1950, "to_season": 1955,
         "draft_year": -1, "draft_round": -1, "draft_number": -1},
    ],
    "dim_team_season": [
        {"season": 2016, "team_abbr": "GSW", "team_name": "Golden State Warriors", "franchise_id": GSW,
         "season_complete": True, "conference": "West", "conference_rank": 1, "made_playoffs": True},
        # sin filas en fact_team_season: su balance sale nulo
        {"season": 2016, "team_abbr": "CLE", "team_name": "Cleveland Cavaliers", "franchise_id": CLE,
         "season_complete": True, "conference": "East", "made_playoffs": True},
    ],
    "fact_game": [
        {"game_id": G7, "season": 2016, "season_type": "playoffs", "game_date": dt.datetime(2016, 6, 19),
         "home_franchise_id": GSW, "home_team_abbr": "GSW", "away_franchise_id": CLE, "away_team_abbr": "CLE",
         "home_pts": 89, "away_pts": 93, "game_label": "NBA Finals", "series_game_number": 7,
         "series_id": "2016-R4-CLE-GSW"},
        *[{"game_id": f"002150040{i}", "season": 2016, "season_type": "regular", "game_date": dt.datetime(2015, 12, 25),
           "home_franchise_id": GSW, "home_team_abbr": "GSW", "away_franchise_id": CLE, "away_team_abbr": "CLE",
           "home_pts": 100 + i, "away_pts": 90} for i in range(3)],
        {"game_id": PLAY_IN, "season": 2016, "season_type": "play_in", "game_date": dt.datetime(2016, 4, 13),
         "home_franchise_id": LAL, "home_team_abbr": "LAL", "away_franchise_id": SAC, "away_team_abbr": "SAC",
         "home_pts": 110, "away_pts": 100, "game_label": "Play-In Tournament"},
    ],
    "fact_team_game": [
        {"game_id": G7, "franchise_id": GSW, "team_abbr": "GSW", "is_home": True, "win": False, "pts": 89,
         "filled_from_players": []},
        # sintético: en 2016 la fuente trae todos los totales
        {"game_id": G7, "franchise_id": CLE, "team_abbr": "CLE", "is_home": False, "win": True, "pts": 93,
         "filled_from_players": ["stl", "blk"]},
    ],
    "fact_player_game": [
        _g7_player(201939, "curryst01", "Stephen Curry", "GSW", GSW, True, True, 46.0, 17),
        _g7_player(2544, "jamesle01", "LeBron James", "CLE", CLE, False, True, 47.0, 27),
        _g7_player(1, None, "Sin Ficha", "CLE", CLE, False, False, 2.0, 0),
    ],
    "fact_player_game_absence": [
        {"game_id": G7, "nba_person_id": 2, "player_id": "bogutan01", "player_name": "Andrew Bogut",
         "franchise_id": GSW, "team_abbr": "GSW", "status": "inactive", "category": "injury_illness",
         "reason": "Knee"},
    ],
    "fact_player_season": [
        _season_row("curryst01", "Stephen Curry", "GSW", 79, 2375, per=31.5, ws=17.9, stl=169, def_rtg=103.0),
        _season_row("hardeja01", "James Harden", "HOU", 82, 2376, per=25.3, ws=13.3, stl=138, def_rtg=107.0),
        # traspasado: la fila TOT es la temporada completa; PHO y BRK, sus equipos reales en el orden de BBRef
        # (empezó en PHO aunque jugó más en BRK)
        _season_row("duranke01", "Kevin Durant", "TOT", 60, 1500, ws=8.0, stl=40, n_teams=2),
        _season_row("duranke01", "Kevin Durant", "BRK", 50, 1200, total=False, stint=2),
        _season_row("duranke01", "Kevin Durant", "PHO", 10, 300, total=False, stint=1),
        # pocos partidos: lidera en promedio pero no llega al mínimo (55 de 82)
        _season_row("lowgaga01", "Low Games", "GSW", 10, 400, per=40.0, ws=1.0, stl=5),
        _season_row("curryst01", "Stephen Curry", "GSW", 18, 450, season_type="playoffs", per=25.0),
        _season_row("shortpo01", "Short Playoffs", "CLE", 3, 120, season_type="playoffs"),
        # minutos de la basura: 6 partidos y 8 minutos; entra en los promedios, no en las tasas (mínimo 60 min)
        _season_row("garbage01", "Garbage Time", "OKC", 6, 6, season_type="playoffs", mp=8.0, per=42.2),
        # temporada en curso: 20 partidos jugados, todavía sin playoffs
        _season_row("curryst01", "Stephen Curry", "GSW", 20, 600, season=2027),
    ],
    "fact_player_season_pbp": [
        {"season": 2016, "player_id": "curryst01", "team_abbr": "GSW", "on_court_plus_minus_per_100_poss": 18.0,
         "net_plus_minus_per_100_poss": 22.6},
        {"season": 2016, "player_id": "hardeja01", "team_abbr": "HOU", "on_court_plus_minus_per_100_poss": 1.0,
         "net_plus_minus_per_100_poss": 4.0}],
    "fact_team_season": [
        {"season": 2016, "season_type": "regular", "team_abbr": "GSW", "g": 82, "w": 73, "l": 9, "win_pct": 0.89},
        {"season": 2016, "season_type": "playoffs", "team_abbr": "GSW", "g": 24, "w": 15, "l": 9},
        {"season": 2027, "season_type": "regular", "team_abbr": "GSW", "g": 20, "w": 15, "l": 5},
    ],
    "fact_playoff_series": [
        {"series_id": "2016-R4-CLE-GSW", "season": 2016, "stage": "knockout", "round_num": 4, "round_name": "Finals",
         "depth_from_finals": 0, "winner_abbr": "CLE", "loser_abbr": "GSW", "winner_franchise_id": CLE, "loser_franchise_id": GSW,
         "winner_wins": 4, "loser_wins": 3, "series_result": "4-3", "games": 7,
         "start_date": dt.datetime(2016, 6, 2), "end_date": dt.datetime(2016, 6, 19)},
    ],
    "fact_award_vote": [
        {"season": 2016, "award": "mvp", "player_id": "curryst01", "player_name": "Stephen Curry", "award_share": 1.0,
         "first_place_votes": 131, "winner": True},
        # votado sin ganar: no sale en /award-winners
        {"season": 2016, "award": "mvp", "player_id": "duranke01", "player_name": "Kevin Durant", "award_share": 0.3,
         "first_place_votes": 0, "winner": False},
        # traspasado (TOT, PHO y BRK)
        {"season": 2016, "award": "dpoy", "player_id": "duranke01", "player_name": "Kevin Durant", "award_share": 0.5,
         "first_place_votes": 40, "winner": True},
        # empate: dos ganadores (como el mejor novato de 2000); sin temporada en Gold, sin equipos
        {"season": 2016, "award": "roy", "player_id": "onealsh01", "player_name": "Shaquille O'Neal",
         "award_share": 0.4, "first_place_votes": 20, "winner": True},
        {"season": 2016, "award": "roy", "player_id": "smithax01", "player_name": "Axb Smith", "award_share": 0.4,
         "first_place_votes": 20, "winner": True},
        {"season": 1960, "award": "roy", "player_id": "noyear01", "player_name": "No Year", "winner": True},
    ],
    # el equipo es el de la final: LeBron no tiene temporada regular en Gold (sin él, saldría sin equipos)
    "fact_finals_mvp": [
        {"season": 2016, "player_id": "jamesle01", "player_name": "LeBron James", "team_abbr": "CLE"},
        {"season": 2017, "player_id": "duranke01", "player_name": "Kevin Durant", "team_abbr": "GSW"},
        {"season": 2018, "player_id": "duranke01", "player_name": "Kevin Durant", "team_abbr": "GSW"},
    ],
    "fact_all_league": [{"season": 2016, "selection_type": "All-NBA", "player_id": "curryst01", "team_number": 1}],
    "fact_all_star": [{"season": 2016, "player_id": "curryst01"}],
    "fact_draft_pick": [
        {"season": 1978, "round": 3, "overall_pick": 57, "team_abbr": "DEN", "player_id": "higgske01"},
        {"season": 1985, "round": 4, "overall_pick": 77, "team_abbr": "ATL", "player_id": "sabonar01"},
        {"season": 1986, "round": 1, "overall_pick": 24, "team_abbr": "POR", "player_id": "sabonar01"},
        # distinta de la de la NBA a propósito: manda la oficial
        {"season": 2009, "round": 1, "overall_pick": 99, "team_abbr": "GSW", "player_id": "curryst01"},
        {"season": 1959, "round": 1, "overall_pick": 3, "team_abbr": "BOS", "player_id": "noyear01"},
        # elegido cuando ya jugaba: no es la elección con la que llegó a la liga
        {"season": 1952, "round": 1, "overall_pick": 5, "team_abbr": "NYK", "player_id": "latepick01"},
        # /draft: GSW tiene página en 2016, la temporada siguiente al draft de 2015
        {"season": 2015, "round": 1, "overall_pick": 1, "team_abbr": "GSW", "player_id": "doncilu01",
         "player_name": "Luka Dončić"},
        # draft de 2016: sin ficha en dim_player (nunca jugaron), una no numerada y un equipo sin página
        {"season": 2016, "round": 2, "overall_pick": None, "team_abbr": "SEA", "player_id": "unnumbe01",
         "player_name": "Un Numbered"},
        {"season": 2016, "round": 2, "overall_pick": 31, "team_abbr": "SEA", "player_id": "secondr01",
         "player_name": "Second Rounder"},
        # sin ronda en BBRef (las 17 de 1949): al final del draft, detrás de todas las rondas
        {"season": 2016, "round": None, "overall_pick": None, "team_abbr": "SEA", "player_id": "noround01",
         "player_name": "A No Round"},
        {"season": 2016, "round": 1, "overall_pick": 2, "team_abbr": "CLE", "player_id": "nobodyp01",
         "player_name": "Nobody Played", "college": "Duke"},
        {"season": 2016, "round": 1, "overall_pick": 1, "team_abbr": "GSW", "player_id": "jamesle01",
         "player_name": "LeBron James"},
    ],
}


def make_gold(path, data):
    """Gold sintético con las tablas de SCHEMA y las filas de `data`."""
    con = duckdb.connect(str(path))
    for table, columns in SCHEMA.items():
        con.execute(f"CREATE TABLE {table} ({columns})")
        names = [c.split()[0] for c in columns.split(", ")]
        for row in data.get(table, []):
            con.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(names))})", [row.get(n) for n in names])
    con.close()
    return path


@pytest.fixture(scope="module")
def gold_path(tmp_path_factory):
    return make_gold(tmp_path_factory.mktemp("gold") / "gold.duckdb", DATA)


@pytest.fixture(scope="module")
def client(gold_path):
    with TestClient(create_app(gold_path)) as c:
        yield c


def errors(client, url, **params):
    """Respuesta 422 con el formato de validación de FastAPI (el que declara /openapi.json): lista de errores."""
    r = client.get(V1 + url, params=params or None)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert isinstance(detail, list) and all({"type", "loc", "msg"} <= set(e) for e in detail), detail
    return detail


def get(client, url, status=200, **params):
    r = client.get(V1 + url, params=params or None)
    assert r.status_code == status, r.text
    return r.json()


def test_connection_is_read_only(client):
    with pytest.raises(duckdb.Error):
        client.app.state.db.execute("CREATE TABLE x (a INTEGER)")


def test_health_checks_that_gold_answers(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "gold": "3 temporadas"}


def test_concurrent_requests_use_their_own_cursor(client):
    def leaders(_):
        return client.get(V1 + "/leaders/2016?stat=pts").json()["items"][0]["player_id"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert set(pool.map(leaders, range(32))) == {"curryst01"}


def test_openapi_lists_the_closed_set_of_stats(client):
    spec = client.get("/openapi.json").json()
    params = spec["paths"][V1 + "/leaders/{season}"]["get"]["parameters"]
    stat = next(p for p in params if p["name"] == "stat")["schema"]
    enum = spec["components"]["schemas"][stat["$ref"].rsplit("/", 1)[1]]["enum"] if "$ref" in stat else stat["enum"]
    assert {"pts", "ast", "per", "ws", "vorp"} <= set(enum) and "xyz" not in enum


def test_openapi_declares_the_error_formats(client):
    """422: la lista de errores de validación de FastAPI, también en las comprobaciones propias de cada ruta; 404:
    {"detail": "..."}. Así lo puede tipar un cliente generado desde el contrato (web o MCP)."""
    spec = client.get("/openapi.json").json()
    schemas = spec["components"]["schemas"]
    assert schemas["HTTPValidationError"]["properties"]["detail"]["type"] == "array"
    assert schemas["ErrorMessage"]["properties"]["detail"]["type"] == "string"
    for path in ("/seasons/{season}", "/games/{game_id}", "/players/{player_id}", "/teams/{team_abbr}/{season}",
                 "/playoffs/{season}", "/playoffs/series/{series_id}/players", "/playoffs/{season}/odds",
                 "/playoffs/series/{series_id}/odds", "/leaders/{season}"):
        responses = spec["paths"][V1 + path]["get"]["responses"]
        assert responses["404"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorMessage"), path
        assert "422" in responses, path


def test_every_422_has_the_validation_format(client):
    """Errores automáticos (parámetro mal formado) y propios de la ruta, con el mismo formato."""
    automatic = errors(client, "/leaders/2016", stat="xyz")
    assert automatic[0]["loc"] == ["query", "stat"]
    own = errors(client, "/leaders/1960", stat="stl")
    assert own[0]["loc"] == ["query", "stat"] and "no se registraba" in own[0]["msg"]
    assert errors(client, "/players", q="   ")[0]["loc"] == ["query", "q"]


def test_seasons_are_paginated_most_recent_first(client):
    body = get(client, "/seasons?limit=2")
    assert body["total"] == 3 and [s["season"] for s in body["items"]] == [2027, 2016]
    assert get(client, "/seasons?limit=2&offset=2")["items"][0]["season"] == 1960
    get(client, "/seasons?limit=501", 422)
    get(client, "/seasons?offset=-1", 422)
    get(client, "/seasons?offset=1000000")                  # el máximo
    for huge in ("1000001", "9223372036854775808"):         # antes: 500 al no caber en un BIGINT
        errors(client, "/seasons", offset=huge)


def test_season_detail_has_the_standings(client):
    body = get(client, "/seasons/2016")
    assert (body["champion_abbr"], body["finals_result"]) == ("CLE", "4-3")
    assert [t["team_abbr"] for t in body["standings"]] == ["GSW", "CLE"]  # sin puesto en la liga: por % de victorias
    gsw, cle = body["standings"]
    assert (gsw["w"], gsw["l"], gsw["conference_rank"], gsw["made_playoffs"]) == (73, 9, 1, True)
    assert cle["w"] is None and cle["team_name"] == "Cleveland Cavaliers"  # sin balance en fact_team_season
    assert get(client, "/seasons/1960")["standings"] == []
    assert get(client, "/seasons/1999", 404) == {"detail": "No existe la temporada 1999"}
    get(client, "/seasons/1900", 422)


def test_adjacent_game_days_skip_the_days_without_games(client):
    assert get(client, "/games/adjacent-days", date="2016-04-13") == {
        "date": "2016-04-13", "previous": "2015-12-25", "next": "2016-06-19"}
    assert get(client, "/games/adjacent-days", date="2000-01-01")["previous"] is None
    assert get(client, "/games/adjacent-days", date="2016-06-19")["next"] is None
    assert "AAAA-MM-DD" in errors(client, "/games/adjacent-days", date="0")[0]["msg"]
    get(client, "/games/adjacent-days", 422)


def test_web_types_match_the_api_contract():
    """web/src/api/types.gen.ts sale de los esquemas de la API: si cambian, hay que regenerarlo."""
    from src.api import typescript

    written = typescript.OUTPUT.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert written == typescript.render(create_app().openapi()), "Regenera con: python -m src.api.typescript"


def test_typescript_types_of_the_openapi_schemas():
    from src.api.typescript import ts_type

    assert ts_type({"anyOf": [{"type": "integer"}, {"type": "null"}]}) == "number | null"
    assert ts_type({"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "integer"}]}}) == \
        "(string | number)[]"
    assert ts_type({"$ref": "#/components/schemas/Page_Season_"}) == "Page<Season>"
    assert ts_type({"type": "string", "enum": ["pts", "ast"]}) == '"pts" | "ast"'
    assert ts_type({"title": "Input"}) == "unknown"
    # lo que no sabe traducir falla en vez de convertirse en `unknown` sin avisar
    for unsupported in ({"type": "tuple"}, {"oneOf": [{"type": "string"}]}, {"allOf": [{"$ref": "#/x/A"}]},
                        {"not": {"type": "null"}}, {"prefixItems": [{"type": "string"}]}):
        with pytest.raises(ValueError, match="no soportado"):
            ts_type(unsupported)


def test_typescript_checks_the_whole_shape_of_page():
    """Page[T] se publica como un genérico: cualquier diferencia en sus campos tiene que fallar, no perderse."""
    from src.api.typescript import render

    def page(**changes):
        schema = {"type": "object", "required": ["items", "total"], "properties": {
            "items": {"type": "array", "items": {"$ref": "#/components/schemas/Season"}},
            "total": {"type": "integer"}}}
        for key, value in changes.items():
            if key == "required":
                schema["required"] = value
            else:
                schema["properties"][key] = value
        return {"components": {"schemas": {"Page_Season_": schema, "Season": {"type": "object", "properties": {}}}}}

    assert "export interface Page<T> {" in render(page())
    for broken in (page(total={"type": "string"}), page(items={"type": "integer"}), page(required=["items"]),
                   page(items={"type": "array", "items": {"$ref": "#/components/schemas/Player"}}),
                   page(extra={"type": "string"}), page(total={"anyOf": [{"type": "integer"}, {"type": "null"}]})):
        with pytest.raises(ValueError, match="Page"):
            render(broken)


def test_typescript_leaves_out_the_fastapi_schemas():
    """El error 422 lo define FastAPI y cambia con su versión: no entra en types.gen.ts (la web lo declara)."""
    from src.api.typescript import render

    schema = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}
    text = render({"components": {"schemas": {"A": schema, "HTTPValidationError": schema, "ValidationError": schema}}})
    assert "export interface A {\n  x: number;\n}" in text
    assert "ValidationError" not in text


def test_games_on_date_nests_home_and_away(client):
    body = get(client, "/games?date=2016-06-19")
    assert body["total"] == 1
    game = body["items"][0]
    assert game["game_date"] == "2016-06-19" and game["series_id"] == "2016-R4-CLE-GSW"
    assert game["home"] == {"team_abbr": "GSW", "franchise_id": GSW, "pts": 89}
    assert game["away"]["pts"] == 93
    assert get(client, "/games?date=2015-12-25&limit=2")["total"] == 3
    assert get(client, "/games?date=2000-01-01") == {"items": [], "total": 0}
    play_in = get(client, "/games?date=2016-04-13")["items"]
    assert [(g["game_id"], g["season_type"], g["series_id"]) for g in play_in] == [(PLAY_IN, "play_in", None)]
    get(client, "/games?date=2016-13-40", 422)
    get(client, "/games", 422)
    for not_iso in ("0", "1466294400", "20160619", "2016-6-19"):  # Pydantic tomaría un número como fecha Unix
        assert "AAAA-MM-DD" in errors(client, "/games", date=not_iso)[0]["msg"]


def test_game_detail_box_scores_and_absences(client):
    body = get(client, f"/games/{G7}")
    assert [t["team_abbr"] for t in body["teams"]] == ["CLE", "GSW"]  # visitante primero
    assert [t["filled_from_players"] for t in body["teams"]] == [["stl", "blk"], []]
    assert [p["player_name"] for p in body["players"]] == ["LeBron James", "Sin Ficha", "Stephen Curry"]
    assert body["players"][1]["player_id"] is None  # jugador sin ficha en BBRef
    assert body["absences"] == [{"player_id": "bogutan01", "nba_person_id": 2, "player_name": "Andrew Bogut",
                                 "team_abbr": "GSW", "franchise_id": GSW, "status": "inactive",
                                 "category": "injury_illness", "reason": "Knee"}]
    get(client, "/games/0000000000", 404)
    get(client, "/games/abc", 422)


def test_filled_stats_of_the_api_are_the_ones_silver_can_fill():
    """El tipo cerrado de `filled_from_players` (web incluida) sigue a games.FILL_FROM_PLAYERS_SINCE."""
    from typing import get_args

    from src.api.schemas import FilledStat
    from src.silver.games import FILL_FROM_PLAYERS_SINCE

    assert get_args(FilledStat) == tuple(FILL_FROM_PLAYERS_SINCE)


def test_game_detail_without_box_score(client):
    body = get(client, f"/games/{PLAY_IN}")
    assert body["season_type"] == "play_in" and body["home"]["pts"] == 110
    assert body["teams"] == [] and body["players"] == [] and body["absences"] == []


def test_player_search_ignores_accents_and_case_and_escapes_wildcards(client):
    assert [p["player_id"] for p in get(client, "/players?q=DONCIC")["items"]] == ["doncilu01"]
    assert get(client, "/players?q=dončić")["total"] == 1
    assert get(client, "/players?q=a_b")["total"] == 0      # "_" no es comodín: no encuentra "Axb Smith"
    assert get(client, "/players?q=xb sm")["total"] == 1
    assert get(client, "/players", q="a%b")["total"] == 0    # "%" tampoco
    assert get(client, "/players", q="ax\\")["total"] == 0   # ni la barra de escape
    assert get(client, "/players", q="  Kevin Durant  ")["items"][0]["player_id"] == "duranke01"
    get(client, "/players?q=a", 422)
    # al menos 2 letras o números, en lo escrito y en la clave («æ.» y «ß.» dan «ae» y «ss», pero son una letra)
    for blank in ("   ", "  a ", "'.", "!!", "%%", "__", "a%", "æ.", "ß."):
        assert "al menos 2" in errors(client, "/players", q=blank)[0]["msg"]


@pytest.mark.parametrize(("query", "player_id"), [
    ("pleiss", "pleisti01"), ("Pleiß", "pleisti01"), ("gudmundsson", "gudmupe01"), ("asik", "asikom01"),
    ("oneal", "onealsh01"), ("o'neal", "onealsh01"), ("O’Neal", "onealsh01"), ("jr smith", "smithjr01"),
    ("j.r. smith", "smithjr01"),
])
def test_player_search_ignores_special_letters_apostrophes_and_dots(client, query, player_id):
    assert [p["player_id"] for p in get(client, "/players", q=query)["items"]] == [player_id]


def test_player_championships_are_the_champion_playoff_roster(tmp_path):
    """Sintético, 2016 (campeón CLE): un anillo por estar en la plantilla del campeón en los playoffs, jugándolos o
    inactivo en alguno de sus partidos, y uno solo si consta de las dos formas (Short Playoffs jugó y se quedó sin
    jugar el 7.º partido). No por estar en su plantilla solo en la temporada regular, ni con el finalista (Curry
    jugando, Bogut inactivo: GSW), ni en la temporada en curso (sin campeón)."""
    absent = [("injurcl01", "Injured Cle", 3, "inactive", "injury_illness", "Knee"),
              ("shortpo01", "Short Playoffs", 4, "dnp", "coach_decision", "Coach's Decision")]
    data = {**DATA,
            "dim_player": [*DATA["dim_player"], *(
                {"player_id": pid, "player_name": name, "from_season": 2016, "to_season": 2016}
                for pid, name in [("shortpo01", "Short Playoffs"), ("benchcl01", "Bench Cle"),
                                  ("injurcl01", "Injured Cle"), ("bogutan01", "Andrew Bogut")])],
            "fact_player_game_absence": [*DATA["fact_player_game_absence"], *(
                {"game_id": G7, "nba_person_id": nba_id, "player_id": pid, "player_name": name, "franchise_id": CLE,
                 "team_abbr": "CLE", "status": status, "category": category, "reason": reason}
                for pid, name, nba_id, status, category, reason in absent)],
            "fact_player_season": [*DATA["fact_player_season"], _season_row("benchcl01", "Bench Cle", "CLE", 5, 10),
                                   _season_row("shortpo01", "Short Playoffs", "CLE", 2, 10, season=2027,
                                               season_type="playoffs")]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        assert get(c, "/players/shortpo01")["championships"] == [{"season": 2016, "team_abbr": "CLE"}]
        assert get(c, "/players/injurcl01")["championships"] == [{"season": 2016, "team_abbr": "CLE"}]
        for loser in ("benchcl01", "curryst01", "bogutan01"):
            assert get(c, f"/players/{loser}")["championships"] == [], loser


def test_player_detail_with_traded_seasons_and_awards(client):
    body = get(client, "/players/curryst01")
    assert body["birth_date"] == "1988-03-14" and body["all_star_seasons"] == [2016]
    assert body["awards"] == [{"season": 2016, "award": "mvp", "award_share": 1.0, "first_place_votes": 131.0,
                               "winner": True}]
    assert body["finals_mvp_seasons"] == []
    assert get(client, "/players/duranke01")["finals_mvp_seasons"] == [2017, 2018]
    regular = next(s for s in body["seasons"] if s["season_type"] == "regular")
    assert regular["pts_per_g"] == pytest.approx(2375 / 79)
    durant = get(client, "/players/duranke01")["seasons"]
    # la fila TOT y luego sus equipos en el orden de BBRef (PHO antes, aunque jugó más en BRK)
    assert [(s["team_abbr"], s["is_season_total"], s["stint"]) for s in durant] == [
        ("TOT", True, 0), ("PHO", False, 1), ("BRK", False, 2)]
    assert durant[0]["n_teams"] == 2
    assert get(client, "/players/nadie99", 404) == {"detail": "No existe el jugador nadie99"}
    get(client, "/players/DROP TABLE", 422)


def test_player_career_sums_full_seasons_and_only_what_was_recorded(tmp_path):
    """Carrera por tipo de temporada: la suma de sus temporadas completas (de un traspasado, la fila TOT y no sus
    equipos). Cada promedio divide entre los partidos de las temporadas que registraron el dato (sin robos en 1973:
    2 por partido en 1975, no 1 entre las dos), lo que sale de los totales se recalcula con ellos (los porcentajes de
    tiro, eFG%, 3PAr solo de las temporadas con triples...), las demás tasas se ponderan por los minutos, y las WS y el
    VORP se suman a una décima, sin -0.0 cuando sus décimas se anulan (Randolph Morris: -0.1 - 0.2 + 0.0 + 0.3 da
    -2.8e-17 en coma flotante)."""
    old = {"fg": 300, "fga": 600, "ft": 100, "fta": 200, "trb": 500, "ast": 100, "pf": 150, "per": 10.0, "ws": 2.0,
           "ows": 1.5, "dws": 0.5, "ast_pct": 0.1, "ws_per_48": 0.1, "fg_pct": 0.5, "mp": 1000.0}
    new = {"fg": 200, "fga": 500, "fg3": 50, "fg3a": 100, "ft": 80, "fta": 100, "trb": 300, "ast": 200, "stl": 100,
           "blk": 20, "pf": 100, "per": 20.0, "ws": 5.0, "bpm": 3.0, "vorp": 1.5, "mp": 3000.0,
           "ows": 3.0, "dws": 2.0, "ast_pct": 0.2, "ws_per_48": 0.08, "obpm": 2.0, "dbpm": 1.0, "tov": 50}
    on_off = [(1973, "BOS", 9.0, -1.0), (1975, "TOT", 5.0, 3.0), (1975, "BOS", 50.0, 50.0), (1975, "NYK", -50.0, -50.0)]
    data = {**DATA,
            "fact_player_season_pbp": [
                {"season": season, "player_id": "careeca01", "team_abbr": team, "on_court_plus_minus_per_100_poss": on,
                 "net_plus_minus_per_100_poss": net} for season, team, on, net in on_off],
            "dim_player": [*DATA["dim_player"],
                           {"player_id": "careeca01", "player_name": "Career Case", "from_season": 1973,
                            "to_season": 1975},
                           {"player_id": "morrira01", "player_name": "Randolph Morris", "from_season": 2006,
                            "to_season": 2009}],
            "fact_player_season": [
                *DATA["fact_player_season"],
                _season_row("careeca01", "Career Case", "BOS", 50, 700, season=1973, **{**old, "gs": None}),
                _season_row("careeca01", "Career Case", "TOT", 50, 480, season=1975, n_teams=2, **new),
                _season_row("careeca01", "Career Case", "BOS", 20, 200, season=1975, total=False, stint=1, stl=40),
                _season_row("careeca01", "Career Case", "NYK", 30, 280, season=1975, total=False, stint=2, stl=60),
                _season_row("careeca01", "Career Case", "BOS", 4, 40, season=1973, season_type="playoffs"),
                *(_season_row("morrira01", "Randolph Morris", "NYK", 10, 20, season=season, ws=ws, vorp=ws)
                  for season, ws in [(2006, -0.1), (2007, -0.2), (2008, 0.0), (2009, 0.3)])]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        body = get(c, "/players/careeca01")
        regular, playoffs = body["career"]
        assert get(c, "/players/doncilu01")["career"] == []  # sin temporadas, sin carrera
        (morris,) = get(c, "/players/morrira01")["career"]
    assert [(morris[c], math.copysign(1, morris[c])) for c in ("ws", "vorp")] == [(0.0, 1), (0.0, 1)]
    assert regular == pytest.approx({
        "season_type": "regular", "n_seasons": 2, "g": 100, "gs": 50, "mp": 4000.0, "fg": 500, "fga": 1100,
        "fg3": 50, "fg3a": 100, "ft": 180, "fta": 300, "trb": 800, "ast": 300, "stl": 100, "blk": 20, "tov": 50,
        "pf": 250, "pts": 1180, "mp_per_g": 40.0, "pts_per_g": 11.8, "trb_per_g": 8.0, "ast_per_g": 3.0,
        "stl_per_g": 2.0, "blk_per_g": 0.4, "fg_per_g": 5.0, "fga_per_g": 11.0, "fg3_per_g": 1.0, "fg3a_per_g": 2.0,
        "ft_per_g": 1.8, "fta_per_g": 3.0, "fg_pct": 500 / 1100, "fg3_pct": 0.5, "ft_pct": 0.6,
        "ts_pct": 1180 / (2 * (1100 + 0.44 * 300)), "efg_pct": 525 / 1100, "fg3a_rate": 100 / 500,
        "fta_rate": 300 / 1100, "tov_pct": 50 / (500 + 0.44 * 100 + 50), "per": 17.5, "ast_pct": 0.175,
        "ws_per_48": 0.085, "obpm": 2.0, "dbpm": 1.0, "bpm": 3.0, "on_court_plus_minus_per_100_poss": 6.0,
        "net_plus_minus_per_100_poss": 2.0, "ows": 4.5, "dws": 2.5, "ws": 7.0, "vorp": 1.5,
        **dict.fromkeys(["orb_pct", "drb_pct", "trb_pct", "stl_pct", "blk_pct", "usg_pct", "off_rtg", "def_rtg"])})
    assert (playoffs["season_type"], playoffs["n_seasons"], playoffs["g"], playoffs["pts"]) == ("playoffs", 1, 4, 40)
    # cada temporada: el +/- en pista de su fila (en playoffs, desde 1997) y, antes del triple, el eFG% es el % de campo
    assert [(s["season_type"], s["team_abbr"], s["on_court_plus_minus_per_100_poss"], s["efg_pct"])
            for s in body["seasons"]] == [("regular", "BOS", 9.0, 0.5), ("playoffs", "BOS", None, None),
                                          ("regular", "TOT", 5.0, 0.45), ("regular", "BOS", 50.0, None),
                                          ("regular", "NYK", -50.0, None)]


def test_draft_by_round_with_links_only_where_they_exist(client):
    body = get(client, "/draft/2016")
    assert (body["season"], body["previous"], body["next"]) == (2016, 2015, None)
    # todos los drafts con datos, del más reciente al primero, para elegir uno (con huecos: el anterior a 2015 es 2009)
    assert body["years"] == [2016, 2015, 2009, 1986, 1985, 1978, 1959, 1952]
    # por ronda y número; la no numerada, al final de su ronda, y la que no tiene ronda, al final del draft (aunque su
    # nombre vaya antes). Sin ficha (nunca jugaron): sin player_id. El equipo enlaza a la temporada siguiente al draft
    # o, si no existe, a la del draft (GSW y CLE 2016); SEA, a ninguna
    assert [(p["round"], p["overall_pick"], p["team_abbr"], p["team_season"], p["player_id"], p["player_name"])
            for p in body["picks"]] == [
        (1, 1, "GSW", 2016, None, "LeBron James"),
        (1, 2, "CLE", 2016, None, "Nobody Played"),
        (2, 31, "SEA", None, None, "Second Rounder"),
        (2, None, "SEA", None, None, "Un Numbered"),
        (None, None, "SEA", None, None, "A No Round")]
    assert body["picks"][1]["college"] == "Duke"
    first = get(client, "/draft/2015")
    assert (first["previous"], first["next"]) == (2009, 2016)
    assert first["picks"] == [{"round": 1, "overall_pick": 1, "team_abbr": "GSW", "team_season": 2016,
                               "player_id": "doncilu01", "player_name": "Luka Dončić", "college": None}]
    assert get(client, "/draft/2000", 404) == {"detail": "No hay draft de 2000"}
    get(client, "/draft/1900", 422)


def test_award_winners_newest_first_with_ties_and_traded_teams(client):
    body = get(client, "/award-winners")
    assert body["total"] == 8
    assert [(w["season"], w["award"], w["player_id"], w["teams"]) for w in body["items"]] == [
        (2018, "finals_mvp", "duranke01", ["GSW"]),
        (2017, "finals_mvp", "duranke01", ["GSW"]),
        (2016, "mvp", "curryst01", ["GSW"]),
        (2016, "finals_mvp", "jamesle01", ["CLE"]),   # el MVP de las Finales, después del MVP
        (2016, "dpoy", "duranke01", ["PHO", "BRK"]),  # traspasado: sus equipos en orden, nunca TOT
        (2016, "roy", "smithax01", []),               # empate: los dos; sin temporada en Gold, sin equipos
        (2016, "roy", "onealsh01", []),
        (1960, "roy", "noyear01", [])]
    mvp = body["items"][2]
    assert (mvp["award_share"], mvp["first_place_votes"]) == (1.0, 131.0)
    assert body["items"][-1]["award_share"] is None  # votación que no consta
    finals = get(client, "/award-winners", award="finals_mvp")
    assert finals["total"] == 3 and [w["season"] for w in finals["items"]] == [2018, 2017, 2016]
    # sin votación publicada
    assert {(w["award_share"], w["first_place_votes"]) for w in finals["items"]} == {(None, None)}
    assert get(client, "/award-winners", award="finals_mvp", season=1960) == {"items": [], "total": 0}
    roy = get(client, "/award-winners", award="roy", season=2016)
    assert [w["player_id"] for w in roy["items"]] == ["smithax01", "onealsh01"] and roy["total"] == 2
    assert get(client, "/award-winners", award="mvp", season=1960) == {"items": [], "total": 0}
    season = get(client, "/award-winners", season=2016)
    assert [w["award"] for w in season["items"]] == ["mvp", "finals_mvp", "dpoy", "roy", "roy"] and season["total"] == 5
    page = get(client, "/award-winners", limit=2, offset=1)
    assert [(w["season"], w["award"]) for w in page["items"]] == [(2017, "finals_mvp"), (2016, "mvp")]
    assert page["total"] == 8
    errors(client, "/award-winners", award="nba mvp")
    errors(client, "/award-winners", season=1900)


def test_award_winners_runners_up_share_place_when_tied(tmp_path):
    """Sintético: el 2.º y el 3.º de cada votación con sus equipos; los empatados comparten puesto y se saltan los
    siguientes (con dos ganadores, el siguiente es 3.º); sin puntos o sin votación, ninguno."""
    def vote(award, player_id, share, winner=False, first=0.0, points=None):
        if points is None and share is not None:
            points = share * 1000
        return {"season": 2016, "award": award, "player_id": player_id, "player_name": player_id.title(),
                "award_share": share, "points_won": points, "first_place_votes": first, "winner": winner}
    votes = [
        vote("mvp", "curryst01", 1.0, winner=True), vote("mvp", "duranke01", 0.3, first=2.5),  # traspasado: PHO y BRK
        vote("mvp", "zzz01", 0.2), vote("mvp", "aaa01", 0.2),  # empate en el 3.º: los dos, por nombre
        vote("mvp", "fourth01", 0.1), vote("mvp", "nullshare01", None),
        # empate en el 1.º: el siguiente es 3.º y no hay 2.º
        vote("roy", "onealsh01", 0.4, winner=True), vote("roy", "smithax01", 0.4, winner=True),
        vote("roy", "next01", 0.3),
        # empate en el 2.º: no hay 3.º
        vote("smoy", "curryst01", 0.9, winner=True), vote("smoy", "bbb01", 0.5), vote("smoy", "ccc01", 0.5),
        vote("smoy", "ddd01", 0.4),
        # solo consta el ganador: sin puntos no hay puesto
        vote("dpoy", "duranke01", 0.5, winner=True), vote("dpoy", "nopoints01", None),
        # el ganador va primero aunque no conste su cuota: el votado es 2.º
        vote("mip", "curryst01", None, winner=True), vote("mip", "eee01", 0.2, first=None),
        # dos ganadores con cuotas distintas: el segundo sigue siendo ganador, no 2.º
        vote("clutch_poy", "aaa01", 0.5, winner=True), vote("clutch_poy", "bbb01", 0.4, winner=True),
        # y el orden lo dan los puntos: misma cuota (redondeada) y un punto menos es otro puesto
        vote("clutch_poy", "ccc01", 0.013, points=17), vote("clutch_poy", "ddd01", 0.013, points=16),
    ]
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", {**DATA, "fact_award_vote": votes}))) as c:
        items = get(c, "/award-winners", season=2016)["items"]
    podium = {(w["award"], w["player_id"]): [(r["rank"], r["player_id"], r["teams"]) for r in w["runners_up"]]
              for w in items}
    assert podium == {
        ("mvp", "curryst01"): [(2, "duranke01", ["PHO", "BRK"]), (3, "aaa01", []), (3, "zzz01", [])],
        ("finals_mvp", "jamesle01"): [],
        ("dpoy", "duranke01"): [],
        ("roy", "onealsh01"): [(3, "next01", [])],
        ("roy", "smithax01"): [(3, "next01", [])],
        ("smoy", "curryst01"): [(2, "bbb01", []), (2, "ccc01", [])],
        ("mip", "curryst01"): [(2, "eee01", [])],
        ("clutch_poy", "aaa01"): [(3, "ccc01", [])],
        ("clutch_poy", "bbb01"): [(3, "ccc01", [])],
    }
    # con su nombre y sus votos al 1.º (null si no constan)
    assert items[0]["runners_up"][0] == {"rank": 2, "player_id": "duranke01", "player_name": "Duranke01",
                                         "teams": ["PHO", "BRK"], "first_place_votes": 2.5}
    assert next(w for w in items if w["award"] == "mip")["runners_up"][0]["first_place_votes"] is None


def test_selections_by_season_grouped_by_lineup_or_all_star_team(tmp_path):
    """Sintético: cada lista por temporada; sin temporada, la última con datos; los quintetos, por posición y nombre."""
    def chosen(season, kind, team, player_id, position=None):
        return {"season": season, "selection_type": kind, "team_number": team, "player_id": player_id,
                "player_name": player_id.title(), "position": position}

    def star(season, team, player_id, replaced=False):
        return {"season": season, "all_star_team": team, "player_id": player_id, "player_name": player_id.title(),
                "replaced": replaced}
    data = {**DATA, "fact_all_league": [
        chosen(2016, "All-NBA", 2, "duranke01", "F"),
        chosen(2016, "All-NBA", 1, "center01", "C"), chosen(2016, "All-NBA", 1, "aforward01", "F"),
        chosen(2016, "All-NBA", 1, "zguard01", "G"), chosen(2016, "All-NBA", 1, "curryst01", "G"),
        chosen(2010, "All-NBA", 1, "curryst01", "G"),
        chosen(1948, "All-BAA", 1, "zzz01"), chosen(1948, "All-BAA", 1, "aaa01"),
        # otras listas: no se mezclan con los All-NBA
        chosen(2017, "All-Rookie", 1, "rookie01"), chosen(2016, "All-Defense", 1, "defender01"),
    ], "fact_all_star": [
        star(2016, "West", "curryst01"), star(2016, "East", "zzz01"), star(2016, "East", "aaa01", replaced=True),
        star(2014, "LeBron", "curryst01"), star(2014, "Team Giannis", "aaa01"),
    ]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        latest = get(c, "/selections/all_nba")
        assert latest == get(c, "/selections/all_nba", season=2016)
        assert {k: latest[k] for k in ("kind", "season", "previous", "next", "years")} == {
            "kind": "all_nba", "season": 2016, "previous": 2010, "next": None, "years": [2016, 2010, 1948]}
        assert [(g["team_number"], g["all_star_team"], [p["player_id"] for p in g["players"]])
                for g in latest["groups"]] == [
            (1, None, ["curryst01", "zguard01", "aforward01", "center01"]), (2, None, ["duranke01"])]
        # con su posición y sus equipos de la temporada: los del traspasado, en orden y sin TOT
        # y el nombre de su ficha, no el de la lista
        assert latest["groups"][1]["players"] == [{"player_id": "duranke01", "player_name": "Kevin Durant",
                                                   "position": "F", "teams": ["PHO", "BRK"]}]
        middle = get(c, "/selections/all_nba", season=2010)
        assert (middle["previous"], middle["next"]) == (1948, 2016)
        # los de la BAA, con los All-NBA; sin posición, por nombre
        baa = get(c, "/selections/all_nba", season=1948)["groups"]
        assert [(p["player_id"], p["position"], p["teams"]) for p in baa[0]["players"]] == [
            ("aaa01", None, []), ("zzz01", None, [])]
        assert get(c, "/selections/all_rookie")["years"] == [2017]
        assert get(c, "/selections/all_defense")["groups"][0]["players"][0]["player_id"] == "defender01"
        # All-Star: por equipo, con todos los elegidos (también los marcados en `replaced`) y «Team» delante si falta
        stars = get(c, "/selections/all_star")
        assert [(g["team_number"], g["all_star_team"], [p["player_id"] for p in g["players"]])
                for g in stars["groups"]] == [(None, "East", ["aaa01", "zzz01"]), (None, "West", ["curryst01"])]
        assert [g["all_star_team"] for g in get(c, "/selections/all_star", season=2014)["groups"]] == [
            "Team Giannis", "Team LeBron"]
        assert get(c, "/selections/all_star", 404, season=2015) == {"detail": "No hay All-Star de 2015"}
        errors(c, "/selections/all_europe")
        errors(c, "/selections/all_nba", season=1900)
    empty = {**DATA, "fact_all_star": []}
    with TestClient(create_app(make_gold(tmp_path / "empty.duckdb", empty))) as c:
        assert get(c, "/selections/all_star", 404) == {"detail": "No hay All-Star"}


def test_finals_mvp_team_is_the_finals_one_not_the_regular_season_ones(tmp_path):
    """Sintético: un MVP de las Finales con temporada regular en otros equipos (Durant 2016, traspasado entre PHO y
    BRK) lleva solo el equipo con el que jugó la final."""
    data = {**DATA, "fact_finals_mvp": [
        {"season": 2016, "player_id": "duranke01", "player_name": "Kevin Durant", "team_abbr": "GSW"}]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        winners = get(c, "/award-winners", season=2016)["items"]
    teams = {w["award"]: w["teams"] for w in winners if w["player_id"] == "duranke01"}
    assert teams == {"finals_mvp": ["GSW"], "dpoy": ["PHO", "BRK"]}


@pytest.mark.parametrize(("player_id", "draft"), [
    ("pleisti01", (2010, 2, 31)),     # oficial de la NBA
    ("curryst01", (2009, 1, 7)),      # la NBA manda aunque BBRef diga otra cosa
    ("smithjr01", (None, None, None)),  # -1: no drafteado
    ("mccontj01", (None, None, None)),  # 2015, 0, -1: no drafteado, aunque tenga año
    ("norveza01", (None, None, None)),  # 2019, -22, -22
    ("higgske01", (1978, 3, 57)),     # -1 en la NBA, elegido según BBRef
    ("sabonar01", (1986, 1, 24)),     # elegido dos veces: la última antes de llegar a la liga
    ("oldpick01", (1949, 1, None)),   # ronda conocida, número no
    ("noyear01", (None, 2, 15)),      # ronda oficial sin año: manda la NBA, aunque BBRef tenga otra
    ("latepick01", (None, None, None)),  # solo una elección posterior a su debut
])
def test_draft_never_returns_sentinels(client, player_id, draft):
    body = get(client, f"/players/{player_id}")
    assert (body["draft_year"], body["draft_round"], body["draft_number"]) == draft


def test_team_season_record_roster_and_series(client):
    body = get(client, "/teams/gsw/2016")
    assert body["team_abbr"] == "GSW" and body["regular"]["w"] == 73 and body["playoffs"]["g"] == 24
    assert body["series"] == [{"series_id": "2016-R4-CLE-GSW", "stage": "knockout", "round_num": 4,
                               "round_name": "Finals", "opponent_abbr": "CLE", "won": False, "series_result": "4-3"}]
    assert {(p["player_id"], p["season_type"]) for p in body["roster"]} == {
        ("curryst01", "regular"), ("lowgaga01", "regular"), ("curryst01", "playoffs")}
    get(client, "/teams/GSW/2015", 404)
    get(client, "/teams/G1W/2016", 422)


def test_team_season_without_record(client):
    body = get(client, "/teams/CLE/2016")
    assert body["regular"] is None and body["playoffs"] is None
    assert [(s["opponent_abbr"], s["won"]) for s in body["series"]] == [("GSW", True)]
    assert [p["player_id"] for p in body["roster"]] == ["shortpo01"]


def test_playoff_bracket_groups_games_by_series(client):
    body = get(client, "/playoffs/2016")
    assert body["champion_abbr"] == "CLE" and len(body["series"]) == 1
    series = body["series"][0]
    assert series["start_date"] == "2016-06-02" and [g["game_id"] for g in series["games"]] == [G7]
    assert get(client, "/playoffs/2027")["series"] == []  # temporada en curso sin playoffs todavía
    get(client, "/playoffs/2000", 404)


def _series_box(game_id, nba_person_id, player_id, name, team, franchise_id, minutes, pts, season=2016, **box):
    return {"game_id": game_id, "season": season, "season_type": "playoffs", "game_date": dt.datetime(season, 6, 1),
            "nba_person_id": nba_person_id, "player_id": player_id, "player_name": name, "franchise_id": franchise_id,
            "team_abbr": team, "minutes": minutes, "pts": pts, **box}


def test_series_players_average_each_player_over_the_games_he_played(tmp_path):
    """Sintético: dos partidos (el 1 y el 7) de la final de 2016, de 7, y una serie de 1960 en la que los minutos, los
    triples y las asistencias no constan. Un promedio solo sale si el dato está en todos los partidos del jugador; los
    porcentajes, sobre el total de la serie."""
    g1, old, det = "0041500401", "0045900101", 1610612765
    data = {**DATA,
            "fact_game": [*DATA["fact_game"],
                          {**DATA["fact_game"][0], "game_id": g1, "series_game_number": 1},
                          {"game_id": old, "season": 1960, "season_type": "playoffs",
                           "game_date": dt.datetime(1960, 3, 12), "home_franchise_id": LAL, "home_team_abbr": "MNL",
                           "away_franchise_id": det, "away_team_abbr": "DET", "home_pts": 113, "away_pts": 112,
                           "series_id": "1960-R1-DET-MNL"}],
            "fact_playoff_series": [*DATA["fact_playoff_series"],
                                    {"series_id": "1960-R1-DET-MNL", "season": 1960, "round_num": 1,
                                     "winner_abbr": "MNL", "loser_abbr": "DET", "winner_franchise_id": LAL,
                                     "loser_franchise_id": det, "games": 1}],
            "fact_player_game": [
                _series_box(g1, 2544, "jamesle01", "LeBron James", "CLE", CLE, 40.0, 25, fg=10, fga=20, fg3=1,
                            fg3a=4, ft=4, fta=6, stl=2, plus_minus=-15),
                # sin robos en un partido: su promedio de robos sale nulo, no 2 en 2 partidos
                _series_box(G7, 2544, "jamesle01", "LeBron James", "CLE", CLE, 47.0, 27, fg=9, fga=24, fg3=1,
                            fg3a=2, ft=8, fta=10, plus_minus=4),
                # desde 1997, 0 minutos son unos segundos en pista: cuentan, y sin intentos no hay porcentaje
                _series_box(G7, 1, None, "Sin Ficha", "CLE", CLE, 0.0, 0, fg=0, fga=0, fg3=0, fg3a=0, ft=0, fta=0),
                # desde 1997 un equipo con 0 robos y 0 tapones en un partido es un dato
                _series_box(g1, 201939, "curryst01", "Stephen Curry", "GSW", GSW, 38.0, 11, fg=4, fga=15, stl=0,
                            blk=0),
                # 1960: «0 minutos» con 30 puntos son minutos sin registrar, el 0 en triples no es un dato y un equipo
                # sin asistencias tampoco; 0 tapones con algún robo, sí
                _series_box(old, 76127, "bayloel01", "Elgin Baylor", "MNL", LAL, 0.0, 30, season=1960, fg=12,
                            fga=25, fg3=0, fg3a=0, trb=15, ast=0, stl=2, blk=0),
                _series_box(old, 76003, "mikkeve01", "Vern Mikkelsen", "MNL", LAL, 30.0, 8, season=1960, fg=3,
                            fga=9, fg3=0, fg3a=0, trb=10, ast=0, stl=0, blk=0),
            ]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        final = get(c, "/playoffs/series/2016-R4-CLE-GSW/players")
        old_series = get(c, "/playoffs/series/1960-R1-DET-MNL/players")
        get(c, "/playoffs/series/2016-R1-CLE-DET/players", 404)
        errors(c, "/playoffs/series/2016-finals/players")
    assert final["games"] == 7 and final["season"] == 2016
    assert [(t["team_abbr"], t["won"], t["games_with_box"]) for t in final["teams"]] == \
        [("CLE", True, 2), ("GSW", False, 1)]
    cle, gsw = (t["players"] for t in final["teams"])
    assert [p["player_name"] for p in cle] == ["LeBron James", "Sin Ficha"]
    lebron, garbage = cle
    assert lebron["g"] == 2 and lebron["player_id"] == "jamesle01"
    assert (lebron["mp_per_g"], lebron["pts_per_g"], lebron["plus_minus_per_g"]) == (43.5, 26.0, -5.5)
    assert lebron["fg_pct"] == pytest.approx(19 / 44) and lebron["fg3_pct"] == pytest.approx(2 / 6)
    assert lebron["ft_pct"] == pytest.approx(12 / 16) and lebron["stl_per_g"] is None
    assert (garbage["player_id"], garbage["mp_per_g"], garbage["fg_pct"]) == (None, 0.0, None)
    [curry] = gsw
    assert (curry["g"], curry["pts_per_g"], curry["stl_per_g"], curry["blk_per_g"]) == (1, 11.0, 0.0, 0.0)
    # 1960: a Baylor le falta el dato de minutos, así que el equipo va por puntos (no Mikkelsen primero por tenerlos)
    mnl, det_team = old_series["teams"]
    assert [p["player_name"] for p in mnl["players"]] == ["Elgin Baylor", "Vern Mikkelsen"]
    baylor = mnl["players"][0]
    assert baylor["mp_per_g"] is None and baylor["pts_per_g"] == 30.0 and baylor["fg_pct"] == pytest.approx(12 / 25)
    assert baylor["fg3_per_g"] is None and baylor["fg3a_per_g"] is None and baylor["fg3_pct"] is None
    assert (baylor["trb_per_g"], baylor["ast_per_g"], baylor["stl_per_g"], baylor["blk_per_g"]) == \
        (15.0, None, 2.0, 0.0)
    assert (det_team["team_abbr"], det_team["games_with_box"], det_team["players"]) == ("DET", 0, [])


MIL = 1610612749


def _one_game_series(season, *players):
    """Gold sintético con una serie MIL-CLE de un partido en `season` y el box score `players`."""
    game, series_id = f"004{(season - 1) % 100:02d}00101", f"{season}-R1-CLE-MIL"
    return series_id, {
        **DATA,
        "dim_season": [*DATA["dim_season"], {"season": season, "has_three_point_line": season >= 1980}],
        "fact_game": [*DATA["fact_game"],
                      {"game_id": game, "season": season, "season_type": "playoffs", "home_franchise_id": MIL,
                       "home_team_abbr": "MIL", "away_franchise_id": CLE, "away_team_abbr": "CLE",
                       "series_id": series_id}],
        "fact_playoff_series": [{"series_id": series_id, "season": season, "winner_abbr": "MIL", "loser_abbr": "CLE",
                                 "winner_franchise_id": MIL, "loser_franchise_id": CLE, "games": 1}],
        "fact_player_game": [_series_box(game, *p[:5], 30.0, p[5], season=season, **p[6]) for p in players],
    }


@pytest.mark.parametrize(("season", "zeros_are_data"), [(1982, False), (1983, True), (1995, True)])
def test_series_players_team_zeros_are_data_since_1983(tmp_path, season, zeros_are_data):
    """Sintético: hasta 1982, un equipo con 0 robos o 0 pérdidas en un partido no los registró, y con 0 tapones solo si
    tampoco tiene robos (con algún robo, el 0 en tapones es un dato). Desde 1983, todo 0 es un dato (Indiana, 0 robos
    en un partido de la final del Este de 1995)."""
    series_id, data = _one_game_series(
        season,
        (10, "a", "Con Robos", "MIL", MIL, 20, {"stl": 1, "blk": 0, "tov": 3}),
        (11, "b", "Sin Nada", "CLE", CLE, 20, {"stl": 0, "blk": 0, "tov": 0}))
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        teams = get(c, f"/playoffs/series/{series_id}/players")["teams"]
    [mil_player], [cle_player] = (t["players"] for t in teams)
    assert (mil_player["stl_per_g"], mil_player["blk_per_g"], mil_player["tov_per_g"]) == (1.0, 0.0, 3.0)
    zeros = (0.0, 0.0, 0.0) if zeros_are_data else (None, None, None)
    assert (cle_player["stl_per_g"], cle_player["blk_per_g"], cle_player["tov_per_g"]) == zeros


def test_series_players_keep_what_was_recorded_beside_the_zeros(tmp_path):
    """Sintético, 1976: sin los intentos de tiro, la fuente deja 0 intentos a quien no anotó (Silver anula los de quien
    sí): los intentos no constan, pero las canastas y los tiros libres anotados sí (Joe Fulks, 1947). Y con 0 rebotes
    de defensa en todo el equipo, el desglose que suma el total es un dato (Tom McMillen, 1976: 1 de ataque, 0 de
    defensa); el que no lo suma ya viene nulo de Silver."""
    series_id, data = _one_game_series(
        1976,
        (10, "a", "Anotador", "MIL", MIL, 12, {"fg": 5, "fga": None, "ft": 2, "fta": None, "trb": 6}),
        (11, "b", "Sin Anotar", "MIL", MIL, 0, {"fg": 0, "fga": 0, "ft": 0, "fta": 0, "trb": 0, "orb": 0, "drb": 0}),
        (12, "c", "Un Rebote", "CLE", CLE, 2, {"fg": 1, "fga": 2, "ft": 0, "fta": 0, "orb": 1, "drb": 0, "trb": 1}),
        (13, "d", "Sin Desglose", "CLE", CLE, 4, {"fg": 2, "fga": 5, "ft": 0, "fta": 1, "trb": 7}))
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        teams = get(c, f"/playoffs/series/{series_id}/players")["teams"]
    (scorer, blank), (no_split, one_reb) = (sorted(t["players"], key=lambda p: p["player_name"]) for t in teams)
    assert (scorer["fg_per_g"], scorer["ft_per_g"], blank["fg_per_g"], blank["ft_per_g"]) == (5.0, 2.0, 0.0, 0.0)
    assert scorer["fga_per_g"] is blank["fga_per_g"] is scorer["fg_pct"] is scorer["fta_per_g"] is None
    assert (one_reb["orb_per_g"], one_reb["drb_per_g"], one_reb["trb_per_g"]) == (1.0, 0.0, 1.0)
    assert (no_split["orb_per_g"], no_split["drb_per_g"], no_split["trb_per_g"]) == (None, None, 7.0)
    assert (blank["orb_per_g"], blank["drb_per_g"], blank["trb_per_g"]) == (0.0, 0.0, 0.0)
    assert no_split["fg_pct"] == pytest.approx(2 / 5)


def _odds(team, champion, finals, conf_finals, round2, round1, from_game=None):
    return {"season": 2016, "scenario_id": "base", "mode": "from_game" if from_game else "start",
            "from_game_id": from_game, "team_abbr": team, "p_round1": round1, "p_round2": round2,
            "p_conf_finals": conf_finals, "p_finals": finals, "p_champion": champion, "n_sims": 10_000,
            "model_version": "playoff-sim-test"}


@pytest.fixture(scope="module")
def odds_client(tmp_path_factory):
    """Sintético: cuadro de 2016 con primera ronda (CLE exento en ella), semifinales, final de conferencia y Final, y
    la salida del simulador desde el inicio y desde los partidos 1 (2 jun) y 7 (19 jun) de la Final."""
    import pandas as pd

    g1 = "0041500401"
    series = [
        {"series_id": "2016-R1-GSW-HOU", "season": 2016, "stage": "knockout", "round_num": 1,
         "round_name": "First Round", "depth_from_finals": 3, "winner_abbr": "GSW", "loser_abbr": "HOU"},
        {"series_id": "2016-R2-CLE-ATL", "season": 2016, "stage": "knockout", "round_num": 2,
         "round_name": "Conference Semifinals", "depth_from_finals": 2, "winner_abbr": "CLE", "loser_abbr": "ATL"},
        {"series_id": "2016-R3-GSW-OKC", "season": 2016, "stage": "knockout", "round_num": 3,
         "round_name": "Conference Finals", "depth_from_finals": 1, "winner_abbr": "GSW", "loser_abbr": "OKC"},
        *DATA["fact_playoff_series"],
        {"series_id": "1954-RR-MNL-ROC", "season": 1954, "stage": "round_robin", "round_num": 1,
         "round_name": "Round Robin", "depth_from_finals": 2, "winner_abbr": "MNL", "loser_abbr": "ROC"},
    ]
    data = {**DATA, "fact_playoff_series": series,
            "fact_game": [*DATA["fact_game"], {**DATA["fact_game"][0], "game_id": g1, "series_game_number": 1,
                                               "game_date": dt.datetime(2016, 6, 2)}]}
    root = tmp_path_factory.mktemp("odds")
    (root / "ml" / "playoff_sim").mkdir(parents=True)
    pd.DataFrame([
        # GSW juega las cuatro rondas; CLE entra exento en semifinales: sin p_round2, y su p_round1 es esa ronda
        _odds("GSW", 0.5, 0.6, 0.8, 0.8, 0.9), _odds("CLE", 0.4, 0.5, 0.7, None, 0.7),
        _odds("HOU", 0.1, 0.2, 0.3, 0.3, 0.4),
        _odds("CLE", 0.2, 1.0, 1.0, None, 1.0, from_game=g1), _odds("GSW", 0.8, 1.0, 1.0, 1.0, 1.0, from_game=g1),
        _odds("CLE", 0.3, 1.0, 1.0, None, 1.0, from_game=G7), _odds("GSW", 0.7, 1.0, 1.0, 1.0, 1.0, from_game=G7),
        # ya eliminados antes de la Final: HOU en primera ronda, OKC en la final de conferencia y ATL, exento de la
        # primera ronda, en semifinales
        _odds("HOU", 0.0, 0.0, 0.0, 0.0, 0.0, from_game=G7), _odds("OKC", 0.0, 0.0, 1.0, 1.0, 1.0, from_game=G7),
        _odds("ATL", 0.0, 0.0, 0.0, None, 0.0, from_game=G7),
    ]).to_parquet(root / "ml" / "playoff_sim" / "odds.parquet", index=False)
    with TestClient(create_app(make_gold(root / "gold.duckdb", data), root / "ml")) as c:
        yield c


def test_odds_win_probability_of_each_round_of_the_real_bracket(odds_client):
    body = get(odds_client, "/playoffs/2016/odds")
    assert [(r["round_num"], r["depth_from_finals"]) for r in body["rounds"]] == [(1, 3), (2, 2), (3, 1), (4, 0)]
    assert (body["from_game"], body["cutoff_date"], body["n_sims"]) == (None, None, 10_000)
    # por probabilidad de título; la primera ronda de CLE es nula (exento), no su p_round1
    assert [(t["team_abbr"], t["p_win"]) for t in body["teams"]] == [
        ("GSW", [0.9, 0.8, 0.6, 0.5]), ("CLE", [None, 0.7, 0.5, 0.4]), ("HOU", [0.4, 0.3, 0.2, 0.1])]
    # un corte por día: el primer partido de cada uno
    assert body["cutoffs"] == [{"game_id": "0041500401", "game_date": "2016-06-02"},
                               {"game_id": G7, "game_date": "2016-06-19"}]


def test_odds_from_a_game(odds_client):
    body = get(odds_client, "/playoffs/2016/odds", from_game=G7)
    assert (body["from_game"], body["cutoff_date"]) == (G7, "2016-06-19")
    # a igualdad de título (0), el que llegó más lejos primero, no por orden alfabético: OKC (final de conferencia),
    # ATL (semifinales, exento de la primera ronda: su raya cuenta como superada) y HOU (primera ronda)
    assert [(t["team_abbr"], t["p_win"]) for t in body["teams"]][2:] == [
        ("OKC", [1.0, 1.0, 0.0, 0.0]), ("ATL", [None, 0.0, 0.0, 0.0]), ("HOU", [0.0, 0.0, 0.0, 0.0])]
    assert [t["team_abbr"] for t in body["teams"]][:2] == ["GSW", "CLE"]
    get(odds_client, "/playoffs/2016/odds", 404, from_game="0041500402")  # sin simulación desde ese partido
    get(odds_client, "/playoffs/1960/odds", 404)  # temporada sin simulación
    get(odds_client, "/playoffs/1900/odds", 422)
    errors(odds_client, "/playoffs/2016/odds", scenario="lillard")
    errors(odds_client, "/playoffs/2016/odds", from_game="G7")


def test_series_odds_before_each_game(odds_client):
    body = get(odds_client, "/playoffs/series/2016-R4-CLE-GSW/odds")
    assert (body["winner_abbr"], body["model_version"]) == ("CLE", "playoff-sim-test")
    # la Final: la probabilidad de CLE de ganar la serie es la de ganar el título
    assert [(g["series_game_number"], g["p_winner"]) for g in body["games"]] == [(1, 0.2), (7, 0.3)]
    get(odds_client, "/playoffs/series/1954-RR-MNL-ROC/odds", 404)  # liguilla: no hay eliminatoria
    get(odds_client, "/playoffs/series/2016-R1-XXX-YYY/odds", 404)


def test_odds_without_the_simulator_output(tmp_path, gold_path):
    """Sin el parquet del simulador, o a medio escribir mientras se genera, sus rutas dan 503 y el resto de la API
    sigue funcionando."""
    with TestClient(create_app(gold_path, tmp_path)) as c:
        assert "python -m src.ml.playoff_sim" in get(c, "/playoffs/2016/odds", 503)["detail"]
        get(c, "/playoffs/series/2016-R4-CLE-GSW/odds", 503)
        get(c, "/playoffs/2016")
        (tmp_path / "playoff_sim").mkdir()
        (tmp_path / "playoff_sim" / "odds.parquet").write_bytes(b"PAR1 a medio escribir")
        assert "se está generando" in get(c, "/playoffs/2016/odds", 503)["detail"]
        get(c, "/playoffs/series/2016-R4-CLE-GSW/odds", 503)


def test_leaders_per_game_apply_minimum_games(client):
    body = get(client, "/leaders/2016?stat=pts")
    assert body["min_games"] == 55 and body["per"] == "game"   # el de las temporadas de 82 partidos
    assert [i["player_id"] for i in body["items"]] == ["curryst01", "hardeja01", "duranke01"]
    assert body["items"][0]["value"] == pytest.approx(2375 / 79)
    playoffs = get(client, "/leaders/2016?stat=pts&season_type=playoffs")
    # el mínimo de minutos es solo de las tasas: Garbage Time (6 partidos, 8 minutos) sí entra en los promedios
    assert playoffs["min_games"] == 4 and playoffs["min_minutes"] is None
    assert [i["player_id"] for i in playoffs["items"]] == ["curryst01", "garbage01"]
    current = get(client, "/leaders/2027?stat=pts")       # en curso: 65 % de los 20 jugados hasta ahora
    assert current["min_games"] == 13 and current["items"][0]["value"] == pytest.approx(30.0)


def test_leaders_totals_and_traded_players(client):
    body = get(client, "/leaders/2016?stat=pts&per=total")
    assert body["min_games"] is None and body["total"] == 4
    assert [(i["rank"], i["player_id"]) for i in body["items"]][:2] == [(1, "hardeja01"), (2, "curryst01")]
    durant = next(i for i in body["items"] if i["player_id"] == "duranke01")
    # nunca "TOT": sus equipos reales en el orden de BBRef (stint), no por partidos jugados
    assert durant["teams"] == ["PHO", "BRK"] and durant["value"] == 1500 and durant["mp"] == 1800
    assert next(i for i in body["items"] if i["player_id"] == "curryst01")["teams"] == ["GSW"]


def test_leaders_pagination_has_a_stable_order(client):
    ties = [i["player_id"] for i in get(client, "/leaders/2016?stat=mp&per=game&limit=10")["items"]]
    pages = [i["player_id"] for off in range(len(ties)) for i in
             get(client, f"/leaders/2016?stat=mp&per=game&limit=1&offset={off}")["items"]]
    assert pages == ties


def test_leaders_advanced_stats(client):
    ws = get(client, "/leaders/2016?stat=ws")              # acumulado: sin mínimo y sin `per`
    assert ws["per"] is None and ws["min_games"] is None and ws["min_minutes"] is None
    assert ws["items"][0]["value"] == 17.9
    per = get(client, "/leaders/2016?stat=per")            # tasa: con mínimo (Low Games queda fuera)
    assert (per["min_games"], per["min_minutes"]) == (55, 825)  # 15 minutos por cada partido del mínimo
    assert [i["player_id"] for i in per["items"]] == ["curryst01", "hardeja01"]


def test_leaders_where_the_lowest_value_leads(client):
    body = get(client, "/leaders/2016?stat=def_rtg")
    assert body["ascending"] and [i["player_id"] for i in body["items"]] == ["curryst01", "hardeja01"]
    assert not get(client, "/leaders/2016?stat=per")["ascending"]


def test_leaders_on_off_in_each_season_type(tmp_path):
    """En temporada regular, el de Basketball-Reference; en playoffs, el calculado con los quintetos, y el On-Off pide
    los mismos minutos a su equipo sin él: el que casi no descansa (Reggie Miller, 2001) no lidera, aunque sí cuenta en
    el +/- en pista, que no compara."""
    names = ["curryst01", "millere01", "greendr01", "sesayan01"]
    # el último, con 60 minutos en Basketball-Reference (mp) y 59,3 en los quintetos: no llega (Ansu Sesay, 2002)
    values = [(10.0, 12.0, 199.0, 60.0), (-4.0, 49.0, 199.0, 59.9), (15.0, 8.0, 60.0, 200.0), (21.0, 43.0, 59.3, 200.0)]
    data = {**DATA,
            "fact_player_season": [*(
                _season_row(p, p, "GSW", 70, 700) for p in names[:1]), *(
                _season_row(p, p, "GSW", 5, 50, season_type="playoffs", per=20.0,
                            mp=60.0 if p == "sesayan01" else 200.0)
                for p in names)],
            "fact_player_playoff_on_off": [
                {"season": 2016, "player_id": p, "team_abbr": "GSW", "on_court_plus_minus_per_100_poss": on,
                 "net_plus_minus_per_100_poss": net, "on_minutes": on_minutes, "off_minutes": off_minutes}
                for p, (on, net, on_minutes, off_minutes) in zip(names, values, strict=True)]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        regular = get(c, "/leaders/2016?stat=net_plus_minus_per_100_poss")
        net = get(c, "/leaders/2016?stat=net_plus_minus_per_100_poss&season_type=playoffs")
        on = get(c, "/leaders/2016?stat=on_court_plus_minus_per_100_poss&season_type=playoffs")
        per = get(c, "/leaders/2016?stat=per&season_type=playoffs")   # las demás tasas, con el mp de siempre
    assert [(i["player_id"], i["value"]) for i in regular["items"]] == [("curryst01", 22.6)]
    assert [(i["player_id"], i["value"]) for i in net["items"]] == [("curryst01", 12.0), ("greendr01", 8.0)]
    assert [i["player_id"] for i in on["items"]] == ["greendr01", "curryst01", "millere01"]
    assert "sesayan01" in {i["player_id"] for i in per["items"]}
    assert [(b["min_minutes"], b["min_off_minutes"]) for b in (regular, net, on)] == [(825, None), (60, 60), (60, None)]


def test_openapi_says_how_the_career_on_off_is_weighted(client):
    """El agente MCP lee /openapi.json: la carrera de playoffs del On-Off no es una media por minutos."""
    career = client.get("/openapi.json").json()["components"]["schemas"]["PlayerCareer"]
    assert "ponderados por posesiones" in " ".join(career["description"].split())
    assert "n * m / (n + m)" in career["properties"]["net_plus_minus_per_100_poss"]["description"]
    assert "posesiones en pista" in career["properties"]["on_court_plus_minus_per_100_poss"]["description"]


def test_playoff_on_off_career_weighs_each_year_by_its_possessions(tmp_path):
    """La carrera de playoffs pondera por posesiones: el On-Off de unos playoffs con 10 posesiones sin él (+100 en 2015)
    casi no pesa, y el de quien solo salió unos segundos (nulo en 2014) o los jugó antes de 1997, nada. Se comparan los
    años uno a uno: dos On-Off positivos no pueden dar una carrera negativa, aunque sin él su equipo de 2016 fuera
    mejor que con él el de 2017."""
    def on_off(player, season, on_poss, off_poss, on, net):
        return {"season": season, "player_id": player, "team_abbr": "BOS", "off_minutes": 1.0, "on_poss": on_poss,
                "off_poss": off_poss, "on_court_plus_minus_per_100_poss": on, "net_plus_minus_per_100_poss": net}

    seasons = {"careeca01": (1990, 2014, 2015, 2016), "simpson01": (2016, 2017)}
    data = {**DATA,
            "dim_player": [*DATA["dim_player"], *({"player_id": p, "player_name": p} for p in seasons)],
            "fact_player_playoff_on_off": [
                on_off("careeca01", 2014, 0, 900, None, None), on_off("careeca01", 2015, 90, 10, 0.0, 100.0),
                on_off("careeca01", 2016, 300, 100, 10.0, 16.0),
                on_off("simpson01", 2016, 10, 1000, 25.0, 5.0), on_off("simpson01", 2017, 1000, 500, -10.0, 2.0)],
            "fact_player_season": [_season_row(p, p, "BOS", 10, 100, season=season, mp=400.0, season_type="playoffs")
                                   for p, years in seasons.items() for season in years]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        body = get(c, "/players/careeca01")
        (simpson,) = get(c, "/players/simpson01")["career"]
    assert [(s["on_court_plus_minus_per_100_poss"], s["net_plus_minus_per_100_poss"]) for s in body["seasons"]] == [
        (None, None), (None, None), (0.0, 100.0), (10.0, 16.0)]
    (career,) = body["career"]
    assert career["on_court_plus_minus_per_100_poss"] == pytest.approx(10 * 300 / 390)
    # pesos: 90 × 10 / 100 = 9 y 300 × 100 / 400 = 75
    assert career["net_plus_minus_per_100_poss"] == pytest.approx((9 * 100 + 75 * 16) / 84)
    assert 2.0 < simpson["net_plus_minus_per_100_poss"] < 2.1


def test_leaders_from_totals_rank_by_the_exact_value(tmp_path):
    """Gold redondea las tasas a tres decimales: 0,7317 y 0,7323 empatarían en 0,732 y mandaría el alfabeto. Un empate
    de verdad sí comparte puesto: 300 de 600 y 600 de 1200, y un TS% de 250 puntos con 250 tiros y 11 libres frente al
    triple de todo, que con 0,44 en coma flotante daría dos valores distintos."""
    def row(player_id, **kw):
        return _season_row(player_id, player_id, "GSW", 70, kw.pop("pts", 700), **kw)

    data = {**DATA, "fact_player_season": [
        row("gaffoda01", fg=7317, fga=10000, efg_pct=0.732), row("poweldw01", fg=7323, fga=10000, efg_pct=0.732),
        row("tieaaaa01", fg=300, fga=600, efg_pct=0.5), row("tiebbbb01", fg=600, fga=1200, efg_pct=0.5)]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        efg = get(c, "/leaders/2016?stat=efg_pct")["items"]
    data["fact_player_season"] = [row("tieaaaa01", pts=250, fga=250, fta=11), row("tiebbbb01", pts=750, fga=750, fta=33)]
    with TestClient(create_app(make_gold(tmp_path / "ties.duckdb", data))) as c:
        ts = get(c, "/leaders/2016?stat=ts_pct")["items"]
    assert [(i["rank"], i["player_id"]) for i in efg] == [
        (1, "poweldw01"), (2, "gaffoda01"), (3, "tieaaaa01"), (3, "tiebbbb01")]
    assert [i["rank"] for i in ts] == [1, 1]


def test_no_bpm_without_minutes(tmp_path):
    """La fuente da un BPM de -1000 a quien jugó un partido sin sumar minutos. El TS% sale de sus tiros y sí vale."""
    data = {**DATA,
            "dim_player": [*DATA["dim_player"], {"player_id": "nedovne01", "player_name": "Nemanja Nedović"}],
            "fact_player_season": [_season_row("nedovne01", "Nemanja Nedović", "GSW", 1, 0, season_type="playoffs", mp=0.0,
                                               fga=0, fta=2, obpm=-1000.0, dbpm=0.0, bpm=-1000.0, vorp=0.0)]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        body = get(c, "/players/nedovne01")
    for line in (*body["seasons"], *body["career"]):
        assert (line["obpm"], line["dbpm"], line["bpm"], line["vorp"], line["ts_pct"]) == (None, None, None, 0.0, 0.0)


def test_leaders_need_the_stat_of_most_players(tmp_path):
    """Con datos de un solo equipo, su mejor jugador saldría como líder de la liga."""
    names = ["dukeswa01", "russebi01", "pettibo01"]
    data = {**DATA, "fact_player_season": [
        _season_row(p, p, "MNL" if p == "dukeswa01" else "BOS", 70, 700, trb_pct=0.16 if p == "dukeswa01" else None)
        for p in names]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        assert "solo de 1 de 3" in errors(c, "/leaders/2016", stat="trb_pct")[0]["msg"]
        assert get(c, "/leaders/2016?stat=pts")["total"] == 3


def test_rate_leaders_without_minutes_only_need_games(tmp_path):
    """Hasta 1951 no se registraban los minutos: exigirlos dejaría vacías las tasas de esas temporadas."""
    rows = [_season_row("mikange01", "George Mikan", "MNL", 60, 1698, season=1960, mp=None, fga=1403, fta=689),
            _season_row("fewgame01", "Few Games", "MNL", 10, 100, season=1960, mp=None, fga=70, fta=30)]
    data = {**DATA, "fact_player_season": rows, "fact_team_season": [
        {"season": 1960, "season_type": "regular", "team_abbr": "MNL", "g": 60, "w": 44, "l": 16}]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        body = get(c, "/leaders/1960?stat=ts_pct")
    assert (body["min_games"], body["min_minutes"]) == (39, None)
    assert [i["player_id"] for i in body["items"]] == ["mikange01"]


def test_rate_leaders_need_minutes_in_playoffs(client):
    """PER 42,2 en 8 minutos (minutos de la basura) no lidera: hacen falta 15 × 4 = 60 minutos."""
    body = get(client, "/leaders/2016?stat=per&season_type=playoffs")
    assert (body["min_games"], body["min_minutes"]) == (4, 60)
    assert [i["player_id"] for i in body["items"]] == ["curryst01"]


def test_leaders_rank_ties_share_the_position(client):
    body = get(client, "/leaders/2016?stat=mp&per=game")  # todos con 30 minutos por partido
    assert {i["rank"] for i in body["items"]} == {1}


def test_leaders_reject_unknown_or_missing_stats(client):
    get(client, "/leaders/2016?stat=xyz", 422)
    get(client, "/leaders/2016?stat=pts&season_type=play_in", 422)
    get(client, "/leaders/2016?stat=pts&per=week", 422)
    get(client, "/leaders/2016?stat=bpm", 422)              # no hay datos de esa estadística esa temporada
    get(client, "/leaders/1999?stat=pts", 404)
    get(client, "/leaders/2016", 422)


def test_leaders_explain_why_there_is_no_data(client):
    assert "no se registraba" in errors(client, "/leaders/1960", stat="stl")[0]["msg"]
    assert "aún no se han jugado" in errors(client, "/leaders/2027", stat="pts", season_type="playoffs")[0]["msg"]
    assert "temporada en curso" in errors(client, "/leaders/2027", stat="bpm")[0]["msg"]


def test_cors_allows_the_web_dev_server(client):
    r = client.get(V1 + "/seasons", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    r = client.get(V1 + "/seasons", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_missing_gold_fails_at_startup(tmp_path):
    with pytest.raises(FileNotFoundError), TestClient(create_app(tmp_path / "no.duckdb")):
        pass


def test_empty_gold_variable_falls_back_to_the_default(gold_path, monkeypatch):
    monkeypatch.setenv("NBA_CORTEX_GOLD_DB", "")
    monkeypatch.setattr(paths, "GOLD_DB", gold_path)
    with TestClient(create_app()) as c:
        assert c.get("/health").status_code == 200


def test_contract_example_matches_the_schema():
    """El JSON de ejemplo de docs/contratos_api.md cumple el esquema de su ruta (si cambia uno, falla)."""
    doc = (paths.DOCS_DIR / "contratos_api.md").read_text(encoding="utf-8")
    example = re.search(r"## Ejemplo de respuesta: `GET /games\?date=[^`]+`\s+```json\n(.*?)```", doc, re.S)
    Page[GameSummary].model_validate(json.loads(example.group(1)), strict=False)
