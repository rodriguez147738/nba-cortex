"""Tests unitarios de los históricos de la API (T-55) sobre un Gold sintético: carreras, temporadas y partidos."""
from __future__ import annotations

import datetime as dt

import duckdb
import pytest
from fastapi.testclient import TestClient
from test_api import V1, _season_row, errors, get, make_gold

from src.api.main import create_app
from src.api.routes import game_highs, season_highs
from src.api.routes.leaders import min_games

HOME, AWAY = 1, 2
PLAYERS = {"ana01": "Ana", "bea01": "Bea", "caro01": "Caro", "dora01": "Dora", "eva01": "Eva"}


def _season(season, complete=True):
    return {"season": season, "league": "NBA", "season_complete": complete}


def _row(player_id, season, team, g, pts, **kw):
    return _season_row(player_id, PLAYERS[player_id], team, g, pts, season=season, **kw)


def _game(game_id, season, season_type="regular", home_pts=110, away_pts=100, day=1):
    return {"game_id": game_id, "season": season, "season_type": season_type, "home_team_abbr": "HOM",
            "away_team_abbr": "AWY", "home_franchise_id": HOME, "away_franchise_id": AWAY, "home_pts": home_pts,
            "away_pts": away_pts, "game_date": dt.datetime(season - 1, 11, day)}


def _box(game, player_id, home=True, **stats):
    return {"game_id": game["game_id"], "season": game["season"], "season_type": game["season_type"],
            "game_date": game["game_date"], "player_id": player_id, "player_name": PLAYERS.get(player_id),
            "team_abbr": "HOM" if home else "AWY", "franchise_id": HOME if home else AWAY, "is_home": home,
            "win": (game["home_pts"] > game["away_pts"]) == home, **stats}


OLD = _game("0025900001", 1960)
WON, LOST = _game("0021500001", 2016), _game("0021500002", 2016, home_pts=90, away_pts=95, day=2)
PLAY_IN, PLAYOFF = _game("0051500001", 2016, "play_in"), _game("0041500001", 2016, "playoffs")
# temporada en curso: los box scores (3) van por delante de los totales de Ana (2 partidos)
CURRENT = [_game(f"002260000{i}", 2027, day=i) for i in (1, 2, 3)]

DATA = {
    "dim_season": [_season(1960), _season(1999), _season(2016), _season(2027, complete=False)],
    "dim_player": [{"player_id": i, "player_name": n} for i, n in PLAYERS.items()],
    "fact_team_season": [
        {"season": s, "season_type": t, "team_abbr": "HOM", "g": g}
        for s, t, g in [(1960, "regular", 75), (1999, "regular", 50), (2016, "regular", 82), (2027, "regular", 3),
                        (2016, "playoffs", 20)]],
    "fact_player_season": [
        _row("ana01", 2016, "HOM", 55, 1100, stl=55, fg=440, fg3=100, fga=900, fg3a=300),
        _row("ana01", 2027, "HOM", 2, 100, stl=2, fg=40, fg3=10, fga=60, fg3a=20),
        _row("ana01", 2016, "HOM", 4, 80, season_type="playoffs", stl=8),
        # traspasada: TOT es la suma de sus dos equipos, en los que jugó primero en HOM
        _row("bea01", 2016, "TOT", 60, 1200, n_teams=2, stl=0, fg=500, fg3=0, fga=1000, fg3a=0),
        _row("bea01", 2016, "AWY", 40, 900, total=False, stint=2, stl=0),
        _row("bea01", 2016, "HOM", 20, 300, total=False, stint=1, stl=0),
        # empata a puntos con Bea y no llega al mínimo de 2016 (55), pero sí al de 1999 (30)
        _row("caro01", 2016, "AWY", 54, 0, stl=100),
        _row("caro01", 1999, "AWY", 30, 1200, stl=30),
        # sin robos ni triples registrados
        _row("dora01", 1960, "AWY", 70, 1190, fg=500, fga=1200),
        # tres partidos de playoffs, con el mejor promedio
        _row("eva01", 2016, "AWY", 3, 120, season_type="playoffs", stl=1),
    ],
    "fact_game": [OLD, WON, LOST, PLAY_IN, PLAYOFF, *CURRENT],
    "fact_player_game": [
        _box(OLD, "dora01", home=False, pts=50),
        _box(WON, "ana01", pts=40, stl=3, plus_minus=12, fg=15, fg3=5, pf=6),
        _box(WON, "bea01", home=False, pts=60, stl=0, plus_minus=-12, fg=20, fg3=0),
        _box(LOST, "ana01", pts=50, stl=1, plus_minus=-5, fg=20, fg3=2),
        _box(LOST, None, pts=99),                               # sin ficha en Basketball-Reference: no sale
        _box(PLAY_IN, "ana01", pts=98, stl=9),                  # el play-in no es de ninguna de las dos fases
        _box(PLAYOFF, "ana01", home=False, pts=33, stl=2),
        *[_box(g, "ana01", pts=10) for g in CURRENT],
    ],
}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with TestClient(create_app(make_gold(tmp_path_factory.mktemp("history") / "gold.duckdb", DATA))) as c:
        yield c


def lines(page, *fields):
    return [tuple(i[f] for f in fields) for i in page["items"]]


# --- toda la carrera ------------------------------------------------------------------------------------------------
def test_career_totals_add_one_row_per_season_and_share_rank_when_tied(client):
    page = get(client, "/career-leaders/regular/pts")
    # Ana suma la temporada en curso; Bea, la fila TOT y no sus equipos; los empatados, por nombre y con su puesto
    assert lines(page, "rank", "player_name", "value", "g") == [
        (1, "Ana", 1200, 57), (1, "Bea", 1200, 60), (1, "Caro", 1200, 84), (4, "Dora", 1190, 70)]
    assert (page["total"], page["since"], page["stat"], page["season_type"]) == (4, 1960, "pts", "regular")
    ana, _, caro, _ = page["items"]
    assert (ana["n_seasons"], ana["first_season"], ana["last_season"]) == (2, 2016, 2027)
    assert (caro["first_season"], caro["last_season"], caro["games_missing"]) == (1999, 2016, None)
    # la temporada regular y los playoffs nunca se suman
    assert lines(get(client, "/career-leaders/playoffs/pts"), "player_name", "value") == [("Eva", 120), ("Ana", 80)]


def test_career_totals_leave_out_who_has_none(client):
    page = get(client, "/career-leaders/regular/stl")       # Bea, cero robos; Dora, sin registrar
    assert lines(page, "player_name", "value") == [("Caro", 130), ("Ana", 57)]
    assert page["since"] == 1999
    unrecorded = get(client, "/career-leaders/regular/blk")
    assert (unrecorded["items"], unrecorded["total"], unrecorded["since"]) == ([], 0, None)


def test_two_point_shots_are_all_of_them_before_threes_existed(client):
    assert lines(get(client, "/career-leaders/regular/fg2"), "player_name", "value") == [
        ("Bea", 500), ("Dora", 500), ("Ana", 370)]
    assert lines(get(client, "/career-leaders/regular/fg2a"), "player_name", "value") == [
        ("Dora", 1200), ("Bea", 1000), ("Ana", 640)]


def test_career_wins_come_from_the_box_scores(client):
    page = get(client, "/career-leaders/regular/wins")
    # Ana: 1 de 2 en 2016 (de 55 partidos) y los 2 primeros de la temporada en curso, que son los que cuentan sus totales
    # (el tercero, todavía no); ni el play-in ni los playoffs. Bea y Dora perdieron el suyo: sin victorias, no salen
    assert lines(page, "player_name", "value", "g", "games_missing") == [("Ana", 3, 57, 53)]
    assert get(client, "/career-leaders/playoffs/wins")["items"] == []


def _wins_client(tmp_path, seasons, boxes):
    """Gold con solo las temporadas (jugadora, temporada, partidos) y los box scores (jugadora, partido, minutos) dados."""
    data = {"dim_season": DATA["dim_season"], "dim_player": DATA["dim_player"],
            "fact_game": list({g["game_id"]: g for _, g, _ in boxes}.values()),
            "fact_player_season": [_row(p, s, "HOM", g, 10) for p, s, g in seasons],
            "fact_player_game": [_box(g, p, pts=1, minutes=m) for p, g, m in boxes]}
    return TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data)))


def test_career_wins_never_count_more_games_than_played(tmp_path):
    """Un partido de más, que casi siempre es el que no tiene minutos, no cuenta, ni tapa uno que falta de otra
    temporada."""
    won = [_game(f"002150010{i}", 2016, day=i) for i in range(1, 4)]
    with _wins_client(tmp_path, [("ana01", 2016, 2), ("ana01", 1999, 3), ("bea01", 2016, 1)], [
        ("ana01", won[0], 0.0), ("ana01", won[1], 30.0), ("ana01", won[2], 25.0),  # la que sobra es la primera por fecha
        ("bea01", won[0], None), ("bea01", won[1], None),                          # sin minutos en ninguna: la primera
    ]) as c:
        page = get(c, "/career-leaders/regular/wins")
    assert lines(page, "player_name", "value", "g", "games_missing") == [("Ana", 2, 5, 3), ("Bea", 1, 1, 0)]


def test_tiebreakers_are_not_in_the_career_totals(tmp_path):
    """La fuente da como de temporada regular los desempates de 1950, 1956 y 1957: los totales oficiales no los cuentan."""
    with _wins_client(tmp_path, [("ana01", 1960, 1), ("bea01", 1960, 2)], [
        ("ana01", _game("0025500290", 1960), None), ("ana01", _game("0025500200", 1960, day=20), None),
        ("bea01", _game("0025500290", 1960), None)]) as c:
        page = get(c, "/career-leaders/regular/wins")
    assert lines(page, "player_name", "value", "games_missing") == [("Ana", 1, 0)]


def test_the_game_left_over_is_the_one_that_fits_the_season_total(tmp_path):
    """Ana jugó dos partidos y sumó 25 puntos: de los tres que trae la fuente, sobra el de 12, y no el último ni el que no
    tiene minutos."""
    games = [_game("0021500401", 2016, day=1), _game("0021500402", 2016, home_pts=90, away_pts=95, day=2),
             _game("0021500403", 2016, home_pts=90, away_pts=95, day=3)]
    data = {"dim_season": DATA["dim_season"], "dim_player": DATA["dim_player"], "fact_game": games,
            "fact_player_season": [_row("ana01", 2016, "HOM", 2, 25, fg=10, ft=5)],
            "fact_player_game": [_box(games[0], "ana01", pts=12, fg=5, ft=2, minutes=20.0),
                                 _box(games[1], "ana01", pts=10, fg=4, ft=2, minutes=0.0),
                                 _box(games[2], "ana01", pts=15, fg=6, ft=3, minutes=30.0)]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        assert get(c, "/career-leaders/regular/wins")["items"] == []  # la única victoria era la que sobra


@pytest.mark.parametrize(("minutes", "wins"), [(5.0, 3), (0.0, 2)])
def test_no_game_is_left_over_if_the_other_totals_need_them_all(tmp_path, minutes, wins):
    """Bobby Lewis, 1970: 73 partidos en sus totales, pero los minutos, los puntos y los rebotes son los de 78. Sin minutos,
    en cambio, no jugó."""
    games = [_game(f"002150050{i}", 2016, day=i) for i in (1, 2, 3)]
    data = {"dim_season": DATA["dim_season"], "dim_player": DATA["dim_player"], "fact_game": games,
            "fact_player_season": [_row("ana01", 2016, "HOM", 2, 20, fg=8, ft=4, trb=6, ast=2, mp=40 + minutes)],
            "fact_player_game": [_box(games[0], "ana01", pts=0, fg=0, ft=0, trb=0, ast=0, minutes=minutes),
                                 _box(games[1], "ana01", pts=10, fg=4, ft=2, trb=3, ast=1, minutes=20.0),
                                 _box(games[2], "ana01", pts=10, fg=4, ft=2, trb=3, ast=1, minutes=20.0)]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        assert lines(get(c, "/career-leaders/regular/wins"), "value", "games_missing") == [(wins, 0)]


def test_career_wins_are_counted_team_by_team(tmp_path):
    """Los box scores que sobran con un equipo no tapan los que faltan con otro (Don Henriksen, 1955)."""
    games = [_game(f"002150030{i}", 2016, day=i) for i in range(1, 4)]
    data = {"dim_season": DATA["dim_season"], "dim_player": DATA["dim_player"], "fact_game": games,
            "fact_player_season": [_row("ana01", 2016, "TOT", 4, 10, n_teams=2),
                                   _row("ana01", 2016, "AWY", 2, 5, total=False, stint=1),
                                   _row("ana01", 2016, "HOM", 2, 5, total=False, stint=2)],
            "fact_player_game": [_box(g, "ana01", pts=1, minutes=10.0) for g in games]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        page = get(c, "/career-leaders/regular/wins")
    assert lines(page, "value", "g", "games_missing") == [(2, 4, 2)]


def test_the_line_without_minutes_is_the_one_left_out(tmp_path):
    lost = _game("0021500201", 2016, home_pts=90, away_pts=95, day=2)
    with _wins_client(tmp_path, [("ana01", 2016, 1), ("bea01", 2016, 1)], [
        ("ana01", _game("0021500200", 2016, day=1), None), ("ana01", lost, 30.0),  # ganó la que sobra: no es suya
        ("bea01", _game("0021500202", 2016, day=3), 12.0), ("bea01", lost, 0.0),
    ]) as c:
        page = get(c, "/career-leaders/regular/wins")
    assert lines(page, "player_name", "value") == [("Bea", 1)]


@pytest.fixture(scope="module")
def doubles(tmp_path_factory):
    """Ana, en 2016: 6 partidos y 5 box scores. En la temporada en curso, un partido en sus totales y dos box scores."""
    games = [_game(f"002150060{i}", 2016, day=i) for i in range(1, 6)]
    playoffs, before = [_game(f"004150060{i}", 2016, "playoffs", day=i) for i in (1, 2)], _game("0029800001", 1999)
    data = {"dim_season": DATA["dim_season"], "dim_player": DATA["dim_player"], "fact_game": [before, *games, *playoffs, *CURRENT],
            "fact_team_season": DATA["fact_team_season"],
            "fact_player_season": [
                _row("ana01", 2016, "HOM", 6, 60, trb=40, triple_doubles=7), _row("ana01", 1999, "HOM", 3, 30),
                _row("ana01", 2016, "HOM", 2, 20, season_type="playoffs", trb=20),
                _row("ana01", 2027, "HOM", 1, 10, trb=10, triple_doubles=0),
                _row("bea01", 2016, "TOT", 2, 20, n_teams=2, trb=20, triple_doubles=1),
                _row("bea01", 2016, "HOM", 1, 10, total=False, stint=1, trb=10, triple_doubles=1),
                _row("bea01", 2016, "AWY", 1, 10, total=False, stint=2, trb=10, triple_doubles=0)],
            "fact_player_game": [
                _box(before, "ana01", pts=10, ast=10),                   # aún no se registraban los rebotes: no cuenta
                _box(games[0], "ana01", pts=10, trb=10, ast=10),
                _box(games[1], "ana01", pts=9, trb=9, ast=0, stl=10, blk=10),
                _box(games[2], "ana01", pts=30, trb=9, ast=9),           # ninguno
                _box(games[3], "ana01", pts=15, ast=2),                  # sin rebotes: no se sabe
                _box(games[4], "ana01", pts=9, ast=9),                   # con los rebotes tampoco llegaría
                _box(games[0], "bea01", pts=10, trb=10, ast=0), _box(games[1], "bea01", home=False, pts=10, trb=10, ast=0),
                _box(playoffs[0], "ana01", pts=10, trb=10, ast=10), _box(playoffs[1], "ana01", pts=10, trb=10),
                *[_box(g, "ana01", pts=10, trb=10, ast=0) for g in CURRENT[:2]]]}
    with TestClient(create_app(make_gold(tmp_path_factory.mktemp("doubles") / "gold.duckdb", data))) as c:
        yield c


def test_double_doubles_are_counted_in_the_box_scores(doubles):
    page = get(doubles, "/career-leaders/regular/double_doubles")
    # Ana: dos en 2016, con dos partidos en duda (uno sin box score y otro sin rebotes), y uno en la temporada en curso (el
    # segundo box score aún no está en sus totales). De 1999, cuando no se registraban los rebotes, no cuenta ni falta nada
    assert lines(page, "player_name", "value", "g", "games_missing") == [("Ana", 3, 10, 2), ("Bea", 2, 2, 0)]
    assert page["since"] == 2016
    # en una temporada: cuántos, no un promedio, y sin mínimo de partidos; la que está en curso, no
    season = get(doubles, "/season-highs/regular/double_doubles")
    assert lines(season, "rank", "player_name", "season", "value", "g", "games_missing", "teams") == [
        (1, "Ana", 2016, 2, 6, 2, ["HOM"]), (1, "Bea", 2016, 2, 2, 0, ["HOM", "AWY"])]


def test_triple_doubles_are_the_official_count_except_in_playoffs(doubles):
    expected = [("Ana", 7, None), ("Bea", 1, None)]   # en sus box scores, a Ana solo le consta uno
    for url in ("/career-leaders", "/season-highs"):
        assert lines(get(doubles, f"{url}/regular/triple_doubles"), "player_name", "value", "games_missing") == expected
        # sin recuento oficial: uno, y otro partido sin las asistencias
        assert lines(get(doubles, f"{url}/playoffs/triple_doubles"), "player_name", "value", "games_missing") == [("Ana", 1, 1)]
    assert lines(get(doubles, "/career-leaders/playoffs/double_doubles"), "value", "games_missing") == [(2, 0)]
    assert lines(get(doubles, "/season-highs/regular/pts"), "value") == []   # los promedios sí piden un mínimo


def test_pages_say_how_many_ties_they_leave_out(client, monkeypatch):
    """`tied_after`: los que hay detrás del último de la página con su mismo valor, también fuera de las 500."""
    career = "/career-leaders/regular/pts"  # 1200, 1200, 1200 y 1190
    assert [get(client, f"{career}?limit={n}")["tied_after"] for n in (1, 2, 3, 4)] == [2, 1, 0, 0]
    assert get(client, f"{career}?limit=1&offset=1")["tied_after"] == 1
    season = "/season-highs/regular/pts"    # 40, 20, 20 y 17
    assert [get(client, f"{season}?limit={n}")["tied_after"] for n in (1, 2, 3, 4)] == [0, 1, 0, 0]
    game = "/game-highs/regular/pts"        # 60, 50, 50, 40 y 10, 10, 10
    assert [get(client, f"{game}?limit={n}")["tied_after"] for n in (1, 2, 3, 5, 7)] == [0, 1, 0, 2, 0]
    for url in (career, season, game):
        assert get(client, f"{url}?offset=50")["tied_after"] == 0
    monkeypatch.setattr(season_highs, "LISTED", 2)
    monkeypatch.setattr(game_highs, "LISTED", 5)
    assert (get(client, season)["total"], get(client, season)["tied_after"]) == (2, 1)
    assert (get(client, game)["total"], get(client, game)["tied_after"]) == (5, 2)
    assert get(client, f"{game}?limit=1&offset=4")["tied_after"] == 2


def test_career_pages_and_summary(client):
    whole = get(client, "/career-leaders/regular/pts")["items"]
    pages = [i for offset in range(5) for i in get(client, f"/career-leaders/regular/pts?limit=1&offset={offset}")["items"]]
    assert pages == whole
    beyond = get(client, "/career-leaders/regular/pts?offset=50")
    assert (beyond["items"], beyond["total"]) == ([], 4)
    summary = get(client, "/career-leaders/regular")
    assert summary["season_type"] == "regular" and len(summary["stats"]) == 22
    for stat in summary["stats"]:
        assert stat == get(client, f"/career-leaders/regular/{stat['stat']}?limit=5")


# --- una temporada --------------------------------------------------------------------------------------------------
def test_season_highs_are_averages_with_a_minimum_of_games(client):
    page = get(client, "/season-highs/regular/pts")
    # fuera: Caro en 2016 (54 partidos) y la temporada en curso; dentro, Ana, con los 55 justos
    assert lines(page, "rank", "player_name", "season", "value", "g") == [
        (1, "Caro", 1999, 40, 30), (2, "Ana", 2016, 20, 55), (2, "Bea", 2016, 20, 60), (4, "Dora", 1960, 17, 70)]
    assert (page["total"], page["since"]) == (4, 1960)
    # la traspasada, con su temporada completa y sus equipos en el orden en que jugó
    assert [i["teams"] for i in page["items"]] == [["AWY"], ["HOM"], ["HOM", "AWY"], ["AWY"]]
    playoffs = get(client, "/season-highs/playoffs/pts")   # Eva promedia 40, pero en 3 partidos
    assert lines(playoffs, "player_name", "value", "g") == [("Ana", 20, 4)]


def test_season_highs_pages_and_summary(client, monkeypatch):
    beyond = get(client, "/season-highs/regular/pts?offset=50")
    assert (beyond["items"], beyond["total"]) == ([], 4)
    second = get(client, "/season-highs/regular/pts?limit=1&offset=2")["items"][0]
    assert (second["rank"], second["player_name"]) == (2, "Bea")  # el puesto es el de toda la lista
    summary = get(client, "/season-highs/regular")
    assert len(summary["stats"]) == 20
    for stat in summary["stats"]:
        assert stat == get(client, f"/season-highs/regular/{stat['stat']}?limit=5")
    monkeypatch.setattr(season_highs, "LISTED", 3)
    assert len(get(client, "/season-highs/regular/pts")["items"]) == get(client, "/season-highs/regular/pts")["total"] == 3


@pytest.mark.parametrize(("season", "most", "minimum"), [
    (2016, 82, 55), (1968, 82, 55), (1999, 50, 30), (2012, 66, 42), (2020, 75, 45), (2021, 72, 45),
    (1962, 80, 52), (1967, 81, 53), (1961, 79, 52), (1947, 61, 40),  # el 65 %, redondeado hacia arriba
    (1960, 60, 39),                                                   # un 65 % exacto no pide uno más
    (2027, 20, 13), (2027, 82, 55),                                   # en curso: de lo jugado hasta ahora
])
def test_minimum_of_games_of_leaders_and_season_highs(season, most, minimum):
    con = duckdb.connect()
    con.execute("CREATE TABLE fact_team_season (season BIGINT, season_type VARCHAR, g BIGINT)")
    con.executemany("INSERT INTO fact_team_season VALUES (?, ?, ?)", [
        (season, "regular", most), (season, "regular", most - 1), (season, "playoffs", 3)])
    assert min_games(con, season, "regular") == minimum
    assert min_games(con, season, "playoffs") == 3          # nadie jugó 4
    assert min_games(con, season + 1, "regular") == 0       # sin partidos


# --- un partido -----------------------------------------------------------------------------------------------------
def test_game_highs_with_their_game(client):
    page = get(client, "/game-highs/regular/pts?limit=3")
    # ni el play-in (98 puntos) ni quien no tiene ficha (99); a igualdad, primero la marca más antigua
    assert lines(page, "rank", "player_name", "value", "season") == [
        (1, "Bea", 60, 2016), (2, "Dora", 50, 1960), (2, "Ana", 50, 2016)]
    assert (page["total"], page["complete_since"]) == (7, 1955)
    bea, _, ana = page["items"]
    # el rival y el marcador, desde el lado de cada una
    game = ("game_id", "game_date", "team_abbr", "opp_team_abbr", "is_home", "win", "team_pts", "opp_pts")
    assert [bea[f] for f in game] == ["0021500001", "2015-11-01", "AWY", "HOM", False, False, 100, 110]
    assert [ana[f] for f in game] == ["0021500002", "2015-11-02", "HOM", "AWY", True, False, 90, 95]
    assert lines(get(client, "/game-highs/playoffs/pts"), "player_name", "value", "win") == [("Ana", 33, False)]


def test_game_highs_only_list_positive_marks(client):
    assert lines(get(client, "/game-highs/regular/plus_minus"), "player_name", "value") == [("Ana", 12)]
    assert lines(get(client, "/game-highs/regular/stl"), "player_name", "value") == [("Ana", 3), ("Ana", 1)]
    assert lines(get(client, "/game-highs/regular/fg2"), "player_name", "value") == [("Bea", 20), ("Ana", 18), ("Ana", 10)]


def test_two_point_attempts_need_the_three_point_attempts(tmp_path):
    """Ricky Sobers, 1983: 18 tiros y 2 triples, sin los triples que intentó. No fueron 18 tiros de dos."""
    data = {**DATA, "fact_player_game": [_box(WON, "ana01", pts=30, fg=9, fg3=2, fga=18),
                                         _box(LOST, "ana01", pts=30, fg=9, fg3=2, fga=18, fg3a=5)]}
    with TestClient(create_app(make_gold(tmp_path / "gold.duckdb", data))) as c:
        page = get(c, "/game-highs/regular/fg2a")
        assert lines(page, "value", "game_id") == [(13, "0021500002")]
        assert lines(get(c, "/game-highs/regular/fga"), "value") == [(18,), (18,)]


def test_complete_since_depends_on_the_phase(client):
    since = {t: {s["stat"]: s["complete_since"] for s in get(client, f"/game-highs/{t}")["stats"]}
             for t in ("regular", "playoffs")}
    assert (since["regular"]["mp"], since["playoffs"]["mp"]) == (1983, 1975)
    assert get(client, "/game-highs/playoffs/fta")["complete_since"] == since["playoffs"]["fta"] == 1956


def test_game_highs_pages_and_summary(client, monkeypatch):
    beyond = get(client, "/game-highs/regular/pts?offset=50")
    assert (beyond["items"], beyond["total"]) == ([], 7)
    third = get(client, "/game-highs/regular/pts?limit=1&offset=2")["items"][0]
    assert (third["rank"], third["player_name"]) == (2, "Ana")
    summary = get(client, "/game-highs/regular")
    assert len(summary["stats"]) == 18
    for stat in summary["stats"]:
        assert stat == get(client, f"/game-highs/regular/{stat['stat']}?limit=5")
    monkeypatch.setattr(game_highs, "LISTED", 2)
    page = get(client, "/game-highs/regular/pts")
    assert len(page["items"]) == page["total"] == 2


# --- las tres -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("path", "name", "missing"), [
    ("career-leaders", "CareerStat", {"plus_minus"}), ("season-highs", "SeasonStat", {"g", "wins", "plus_minus"}),
    # la fuente copió puntos en la columna de faltas de un partido
    ("game-highs", "GameStat", {"g", "wins", "pf", "triple_doubles", "double_doubles"}),
])
def test_only_the_closed_lists_are_accepted(client, path, name, missing):
    listed = set(client.get("/openapi.json").json()["components"]["schemas"][name]["enum"])
    everything = {"pts", "g", "wins", "mp", "plus_minus", "fg", "fga", "fg2", "fg2a", "fg3", "fg3a", "ft", "fta", "trb",
                  "orb", "drb", "ast", "stl", "blk", "tov", "pf", "triple_doubles", "double_doubles"}
    assert listed == everything - missing
    for stat in [*missing, "xyz", "pts;DROP TABLE dim_player"]:
        assert errors(client, f"/{path}/regular/{stat}")[0]["loc"] == ["path", "stat"]
    for season_type in ("play_in", "xyz"):
        assert errors(client, f"/{path}/{season_type}")[0]["loc"] == ["path", "season_type"]
        assert errors(client, f"/{path}/{season_type}/pts")[0]["loc"] == ["path", "season_type"]
    assert client.get(V1 + f"/{path}/regular/pts", params={"limit": 501}).status_code == 422
