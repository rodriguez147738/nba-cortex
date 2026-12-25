"""Tests unitarios de la descarga de la rotación y las posesiones oficiales (T-38 y T-44): sin red ni datos."""
from __future__ import annotations

import pandas as pd
import pytest
import requests

from src.ingestion import download_nba_rotations as D

ROT_HEADERS = ["GAME_ID", "TEAM_ID", "TEAM_CITY", "TEAM_NAME", "PERSON_ID", "PLAYER_FIRST", "PLAYER_LAST",
               "IN_TIME_REAL", "OUT_TIME_REAL", "PLAYER_PTS", "PT_DIFF", "USG_PCT"]


def _rotation(gid: str = "0042200103") -> dict:
    """Respuesta de GameRotation con un jugador por equipo."""
    def rs(name, team, person, first):
        return {"name": name, "headers": ROT_HEADERS,
                "rowSet": [[gid, team, "City", "Name", person, first, "Last", 0.0, 7200.0, 10, 3.0, 0.2]]}
    return {"resultSets": [rs("AwayTeam", 1610612749, 203507, "Giannis"), rs("HomeTeam", 1610612748, 202710, "Jimmy")]}


def _advanced(gid: str = "0042200103") -> dict:
    """Respuesta de BoxScoreAdvancedV3 (solo lo que se lee)."""
    def team(tid, tri, poss):
        return {"teamId": tid, "teamTricode": tri,
                "statistics": {"minutes": "240:00", "possessions": poss, "pace": 98.4}}
    return {"boxScoreAdvanced": {"gameId": gid, "homeTeam": team(1610612748, "MIA", 98),
                                 "awayTeam": team(1610612749, "MIL", 97)}}


@pytest.mark.parametrize("gid, season", [("0049600044", 1997), ("0049900001", 2000), ("0040000047", 2001),
                                         ("0042200103", 2023), ("0052500101", 2026)])
def test_season_of(gid, season):
    assert D.season_of(gid) == season


def test_game_ids_by_kind_of_game_and_season(tmp_path):
    """El tipo sale del ID: los partidos de la Copa NBA de 2023-24 que cuentan como temporada regular (`0022300004`)
    llevan otra etiqueta en Games.csv, y la final de la Copa de 2024-25 (`0062400001`), la de temporada regular."""
    csv = tmp_path / "Games.csv"
    rows = [(49600044, "Playoffs"), (42200103, "Playoffs"), (22200001, "Regular Season"), (12200001, "Preseason"),
            (52200101, "Play-in Tournament"), (42600101, "Playoffs"), (22300004, "NBA Emirates Cup"),
            (62400001, "Regular Season"), (29600001, "Regular Season"), (32500001, "All-Star Game")]
    pd.DataFrame(rows, columns=["gameId", "gameType"]).to_csv(csv, index=False)
    post, regular = ["0042200103", "0049600044", "0052200101"], ["0022200001", "0022300004", "0029600001"]
    assert D.game_ids(csv, 1997, 2026) == post                                # por defecto, playoffs y play-in
    assert D.game_ids(csv, 2000, 2026) == ["0042200103", "0052200101"]
    assert D.game_ids(csv, 1997, 2026, "regular") == regular
    assert D.game_ids(csv, 1997, 2026, "all") == sorted(post + regular)


def test_parse_rotation():
    out = D.parse_rotation(_rotation())
    assert out.columns.tolist() == D.ROTATION_COLS
    assert out["team_id"].tolist() == [1610612749, 1610612748]
    assert out[["in_time_real", "out_time_real", "pt_diff"]].values.tolist() == [[0.0, 7200.0, 3.0]] * 2
    assert D.parse_rotation({"resultSets": []}).empty


def test_parse_possessions():
    out = D.parse_possessions(_advanced())
    assert out.columns.tolist() == D.POSSESSION_COLS
    assert out[["team_id", "is_home", "possessions"]].values.tolist() == [[1610612748, True, 98.0],
                                                                         [1610612749, False, 97.0]]
    assert D.parse_possessions({"boxScoreAdvanced": {"homeTeam": {"teamId": 0, "statistics": {}}}}).empty
    # partido sin estadísticas avanzadas (0020300778): vacío, no un error
    no_stats = {"gameId": "0020300778", "homeTeam": {"teamId": 0, "statistics": None},
                "awayTeam": {"teamId": 0, "statistics": None}}
    assert D.complete("advanced", "0020300778", {"boxScoreAdvanced": no_stats}).empty
    assert D.complete("advanced", "0020300778", {"boxScoreAdvanced": None}).empty


@pytest.mark.parametrize("kind, data, error", [
    ("rotation", {"error": "bad response"}, KeyError),                  # sin resultSets: no es una respuesta vacía
    ("rotation", {"resultSets": [None]}, TypeError),
    ("rotation", {"resultSets": {"name": "HomeTeam"}}, TypeError),
    ("advanced", {"error": "bad response"}, KeyError),
    ("advanced", {"boxScoreAdvanced": {"homeTeam": {"teamId": 1, "statistics": [1]}}}, TypeError),
    ("advanced", {"boxScoreAdvanced": ["no es un objeto"]}, TypeError),
    ("advanced", {"boxScoreAdvanced": []}, TypeError),                  # de otro tipo, aunque esté vacío (ronda 11)
    ("advanced", {"boxScoreAdvanced": False}, TypeError),
    ("advanced", {"boxScoreAdvanced": {"homeTeam": []}}, TypeError),
    ("advanced", {"boxScoreAdvanced": {"homeTeam": {"teamId": 1, "statistics": []}}}, TypeError),
])
def test_complete_rejects_responses_without_the_expected_shape(kind, data, error):
    """Una respuesta con otra forma es un error que se reintenta (`BAD_RESPONSE`), no una respuesta vacía ni un error
    que pare la descarga (Codex y Antigravity, ronda 10)."""
    with pytest.raises(error):
        D.complete(kind, "0042200103", data)
    assert issubclass(error, D.BAD_RESPONSE) and issubclass(AttributeError, D.BAD_RESPONSE)


@pytest.mark.parametrize("kind, module, name", [("rotation", "gamerotation", "GameRotation"),
                                                 ("advanced", "boxscoreadvancedv3", "BoxScoreAdvancedV3")])
def test_fetch_returns_the_response_without_letting_nba_api_read_it(monkeypatch, kind, module, name):
    """nba_api falla al leer un partido sin estadísticas avanzadas (`statistics` nulo, 0020300778) y paraba la
    descarga: `_fetch` devuelve el JSON tal cual. La red se sustituye por una respuesta fija."""
    endpoint = getattr(pytest.importorskip(f"nba_api.stats.endpoints.{module}"), name)
    raw = {"boxScoreAdvanced": {"gameId": "0020300778", "homeTeam": {"teamId": 0, "statistics": None}}}

    class Response:
        def get_dict(self):
            return raw

    asked = []

    class Http:
        def send_api_request(self, endpoint, parameters, **kwargs):
            asked.append((endpoint, parameters["GameID"]))
            return Response()

    monkeypatch.setitem(endpoint.get_request.__globals__, "NBAStatsHTTP", Http)

    def unreadable(self):
        raise AttributeError("'NoneType' object has no attribute 'keys'")

    monkeypatch.setattr(endpoint, "load_response", unreadable)
    assert D._fetch(kind, "0020300778") == raw
    assert asked == [(endpoint.endpoint, "0020300778")]


def test_main_downloads_the_games_asked_for(monkeypatch, tmp_path):
    csv = tmp_path / "Games.csv"
    pd.DataFrame({"gameId": [42200103, 22200001], "gameType": ["Playoffs", "Regular Season"]}).to_csv(csv, index=False)
    monkeypatch.setattr(D, "GAMES_CSV", csv)
    asked = []

    def download(ids, out, cache):
        asked.append((ids, out, cache))
        return {"download_status": pd.DataFrame({"kind": ["rotation"], "status": ["cache"]})}

    monkeypatch.setattr(D, "download", download)
    D.main(["--out", str(tmp_path)])
    D.main(["--games", "regular", "--out", str(tmp_path), "--cache-dir", str(tmp_path / "otra")])
    assert asked == [(["0042200103"], tmp_path, tmp_path / "_cache"), (["0022200001"], tmp_path, tmp_path / "otra")]
    monkeypatch.setattr(D, "failing_games", lambda silver, first, last: [f"{first}-{last}"])
    D.main(["--games", "failing", "--out", str(tmp_path), "--first", "2000"])
    assert asked[-1][0] == ["2000-2026"]


def test_failing_games_of_the_regular_season(tmp_path):
    """Los que no pasan alguna de las dos validaciones y los que no tienen quintetos; ni los que validan, ni los de
    playoffs, ni los de otras temporadas."""
    with pytest.raises(FileNotFoundError, match="src.pipeline"):
        D.failing_games(tmp_path)
    ids = ["0022200001", "0022200002", "0022200003", "0022200004", "0042200103", "0022600001"]
    pd.DataFrame({"game_id": ids, "season": [2023] * 5 + [2027], "season_type": ["regular"] * 4 + ["playoffs", "regular"]}
                 ).to_parquet(tmp_path / "games.parquet")
    pd.DataFrame({"game_id": [ids[0], ids[0], ids[1], ids[2], ids[4]], "game_validated": [True, True, False, True, False],
                  "possessions_validated": [True, True, True, False, False]}).to_parquet(tmp_path / "lineup_stints.parquet")
    assert D.failing_games(tmp_path) == ids[1:4]
    assert D.failing_games(tmp_path, 2024, 2027) == ["0022600001"]


def test_cached_downloads_once_and_retries_errors(tmp_path):
    calls = []

    def fetch(kind, gid):
        calls.append((kind, gid))
        return _rotation(gid)

    data, how = D.cached(tmp_path, "rotation", "0042200103", fetch, pause=0)
    assert how == "descargado" and (tmp_path / "rotation" / "0042200103.json").exists()
    again, how = D.cached(tmp_path, "rotation", "0042200103", fetch, pause=0)
    assert how == "cache" and again == data and len(calls) == 1

    def broken(kind, gid):
        calls.append((kind, gid))
        raise requests.ConnectionError("sin respuesta")

    data, how = D.cached(tmp_path, "advanced", "0042200103", broken, retries=2, pause=0)
    assert data is None and how.startswith("error: ConnectionError") and len(calls) == 3
    assert not (tmp_path / "advanced" / "0042200103.json").exists()   # un error no se guarda: se reintenta luego

    (tmp_path / "rotation" / "0042200103.json").write_text('{"resultSets": [', encoding="utf-8")   # cortado a medias
    data, how = D.cached(tmp_path, "rotation", "0042200103", fetch, pause=0)
    assert how == "descargado" and data == _rotation("0042200103")
    assert not list((tmp_path / "rotation").glob("*.tmp"))


def test_cached_does_not_retry_programming_errors(tmp_path):
    calls = []

    def buggy(kind, gid):
        calls.append(gid)
        raise TypeError("argumento que no existe")

    with pytest.raises(TypeError):
        D.cached(tmp_path, "rotation", "0042200103", buggy, retries=3, pause=0)
    assert len(calls) == 1


def _fetch_ok(kind, gid):
    if gid == "0049600044" and kind == "rotation":      # sin rotación (respuesta vacía)
        return {"resultSets": []}
    return _rotation(gid) if kind == "rotation" else _advanced(gid)


def test_download_writes_the_three_tables(tmp_path):
    out = D.download(["0042200103", "0049600044"], tmp_path / "out", tmp_path / "cache", _fetch_ok, pause=0)
    for name in ("game_rotation", "team_possessions", "download_status"):
        assert (tmp_path / "out" / f"{name}.parquet").exists()
    assert out["game_rotation"]["game_id"].unique().tolist() == ["0042200103"]
    assert len(out["team_possessions"]) == 4
    status = out["download_status"].set_index(["game_id", "kind"])["status"]
    assert status[("0049600044", "rotation")] == "vacía" and status[("0042200103", "rotation")] == "descargado"
    # la respuesta vacía no se queda en la caché: la próxima descarga la vuelve a pedir
    assert not (tmp_path / "cache" / "rotation" / "0049600044.json").exists()
    assert (tmp_path / "cache" / "advanced" / "0049600044.json").exists()


def test_partial_download_keeps_the_other_seasons(tmp_path):
    """Volver a descargar solo una temporada (`--first 2023`) no borra de los parquet las demás que hay en la caché."""
    D.download(["0042200103", "0049600044"], tmp_path / "out", tmp_path / "cache", _fetch_ok, pause=0)
    out = D.download(["0042200103"], tmp_path / "out", tmp_path / "cache", _fetch_ok, pause=0)
    assert sorted(out["team_possessions"]["game_id"].unique()) == ["0042200103", "0049600044"]
    status = out["download_status"].set_index(["game_id", "kind"])["status"]
    assert status[("0042200103", "advanced")] == "cache" and status[("0049600044", "advanced")] == "cache"


def test_download_stops_after_consecutive_failures(tmp_path):
    def down(kind, gid):
        raise requests.Timeout("stats.nba.com no responde")

    with pytest.raises(RuntimeError, match="2 partidos seguidos con error"):
        D.download(["0042200101", "0042200102", "0042200103"], tmp_path / "out", tmp_path / "cache", down, pause=0,
                   max_failed=2)
    assert not (tmp_path / "out").exists()


def _one_team() -> dict:
    """GameRotation con solo el equipo visitante."""
    return {"resultSets": [rs for rs in _rotation()["resultSets"] if rs["name"] == "AwayTeam"]}


def test_cached_retries_incomplete_responses_and_does_not_keep_them(tmp_path):
    """Una respuesta sin uno de los dos equipos o de otro partido no se guarda: se reintenta (Codex y Antigravity,
    ronda 9)."""
    answers = [_one_team(), _rotation("0042200101"), _rotation()]
    data, how = D.cached(tmp_path, "rotation", "0042200103", lambda kind, gid: answers.pop(0), retries=3, pause=0)
    assert how == "descargado" and data == _rotation() and not answers
    data, how = D.cached(tmp_path, "advanced", "0042200103", lambda kind, gid: _advanced("0042200101"), retries=2,
                         pause=0)
    assert data is None and how.startswith("error: respuesta incompleta")
    assert not (tmp_path / "advanced" / "0042200103.json").exists()
    data, how = D.cached(tmp_path, "rotation", "0042200101", lambda kind, gid: {"error": "bad response"}, retries=2,
                         pause=0)
    assert data is None and how.startswith("error: respuesta incompleta (KeyError")


@pytest.mark.parametrize("bad", ['{"resultSets": [{"name": "HomeTeam", "rowSet": []}]}',   # sin cabeceras
                                 '["no es un objeto"]'])
def test_cached_downloads_again_a_cached_response_that_cannot_be_read(tmp_path, bad):
    (tmp_path / "rotation").mkdir()
    (tmp_path / "rotation" / "0042200103.json").write_text(bad, encoding="utf-8")
    data, how = D.cached(tmp_path, "rotation", "0042200103", lambda kind, gid: _rotation(gid), pause=0)
    assert how == "descargado" and data == _rotation()


def test_download_with_another_cache_keeps_what_bronze_already_had(tmp_path):
    """Bronze hecho desde una caché (`--cache-dir`) y después una temporada con la suya, vacía: los parquet conservan
    los partidos de las demás temporadas (Codex, ronda 9)."""
    def both(kind, gid):
        return _rotation(gid) if kind == "rotation" else _advanced(gid)

    D.download(["0042200103", "0049600044"], tmp_path / "out", tmp_path / "private", both, pause=0)
    out = D.download(["0042200103"], tmp_path / "out", tmp_path / "out" / "_cache", both, pause=0)
    for name in ("game_rotation", "team_possessions"):
        saved = pd.read_parquet(tmp_path / "out" / f"{name}.parquet")
        assert len(out[name]) == len(saved) == 4                     # dos filas por partido, sin repetir 0042200103
        assert sorted(saved["game_id"].unique()) == ["0042200103", "0049600044"]
    status = out["download_status"].set_index(["game_id", "kind"])["status"]
    assert status[("0042200103", "rotation")] == "descargado" and status[("0049600044", "rotation")] == "descargado"


@pytest.mark.parametrize("answer", ["error", "vacía"])
def test_a_query_that_fails_now_keeps_its_previous_status(tmp_path, answer):
    """Si una consulta que ya estaba en Bronze falla o sale vacía con otra caché, sus datos se conservan y su estado
    también: no queda como error o vacía con 0 filas (Antigravity, ronda 10)."""
    def both(kind, gid):
        return _rotation(gid) if kind == "rotation" else _advanced(gid)

    def failing(kind, gid):
        if gid == "0049600044" and kind == "rotation":
            if answer == "error":
                raise requests.Timeout("stats.nba.com no responde")
            return {"resultSets": []}
        return both(kind, gid)

    D.download(["0042200103", "0049600044"], tmp_path / "out", tmp_path / "private", both, pause=0)
    out = D.download(["0049600044"], tmp_path / "out", tmp_path / "out" / "_cache", failing, pause=0)
    assert sorted(out["game_rotation"]["game_id"].unique()) == ["0042200103", "0049600044"]
    status = out["download_status"].set_index(["game_id", "kind"])
    assert not status.index.duplicated().any()
    assert status.loc[("0049600044", "rotation"), "status"] == "descargado"
    assert status.loc[("0049600044", "rotation"), "rows"] == 2
    assert status.loc[("0049600044", "advanced"), "status"] == "descargado"     # esta, de la caché nueva
