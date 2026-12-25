"""Tests unitarios de la descarga del jugada a jugada de los partidos incompletos en Eoin (T-47): sin red ni datos."""
from __future__ import annotations

import json

import pandas as pd
import pytest
import requests

from src.ingestion import download_nba_pbp as D
from src.ingestion.download_nba_rotations import BAD_RESPONSE

GID = "0041900305"


def _action(n: int, atype: str, period: int = 1, clock: str = "PT12M00.00S", team: int = 0, sub: str = "",
            home: str = "", away: str = "") -> dict:
    return {"actionNumber": n, "clock": clock, "period": period, "teamId": team, "teamTricode": "", "personId": 0,
            "playerName": "", "playerNameI": "", "xLegacy": 0, "yLegacy": 0, "shotDistance": 0, "shotResult": "",
            "isFieldGoal": 0, "scoreHome": home, "scoreAway": away, "pointsTotal": 0, "location": "",
            "description": "", "actionType": atype, "subType": sub, "videoAvailable": 0, "shotValue": 0, "actionId": n}


def _game(gid: str = GID, last_period: int = 4, end: str | None = "PT00M00.00S",
          teams: tuple = (1610612738, 1610612748), skip: tuple = (), drop: tuple = ()) -> dict:
    """Respuesta de PlayByPlayV3 (solo lo que se lee): en cada periodo, su inicio, una canasta por equipo y su final.
    `end`: reloj del final del último periodo (None: cortado, sin él). `skip`: periodos que faltan, con las jugadas
    renumeradas. `drop`: números de jugada que faltan."""
    rows = []
    for p in (p for p in range(1, last_period + 1) if p not in skip):
        rows += [("period", p, "PT12M00.00S", 0, "start", "0", "0")]
        rows += [("Made Shot", p, "PT04M45.00S", t, "", "2", str(2 * i)) for i, t in enumerate(teams)]
        if p < last_period or end:
            rows += [("period", p, "PT00M00.00S" if p < last_period else end, 0, "end", "", "")]
    rows += [("Instant Replay", last_period, "PT00M00.00S", 0, "", "", "")] if end else []   # detrás del final
    actions = [_action(n, *row) for n, row in enumerate(rows, 1) if n not in drop]
    return {"meta": {}, "game": {"gameId": gid, "videoAvailable": 1, "actions": actions}}


def test_parse_pbp():
    out = D.parse_pbp(_game())
    assert out.columns.tolist() == D.PBP_COLS and set(out["gameId"]) == {GID}
    assert out["scoreHome"].tolist()[:4] == [0, 2, 2, pd.NA]         # las jugadas sin marcador, nulas y no 0
    assert out["scoreAway"].dtype == "Int64"


@pytest.mark.parametrize("data", [
    _game(end=None),                                    # cortado a medias: justo lo que se quiere evitar
    _game(end="PT04M45.00S"),
    _game(last_period=3),
    # con huecos por dentro (Codex, PR #21): falta un cuarto, con los números de jugada seguidos o no, o una jugada
    _game(skip=(2,)),
    _game(drop=(5, 6, 7, 8)),
    _game(drop=(6,)),
    _game(drop=(1,)),
    _game(gid="0041900304"),
    _game(teams=(1610612738, 1610612738)),
    {"meta": {}, "game": {"gameId": GID, "actions": []}},
    {"error": "bad response"},
    {"game": None},
])
def test_complete_rejects_cut_or_wrong_games(data):
    with pytest.raises(BAD_RESPONSE):
        D.complete(D.KIND, GID, data)


@pytest.mark.parametrize("last_period", [4, 5])
def test_complete_accepts_whole_games(last_period):
    assert len(D.complete(D.KIND, GID, _game(last_period=last_period))) == 4 * last_period + 1


def test_fetch_asks_for_the_game(monkeypatch):
    """La red se sustituye por una respuesta fija; nba_api no llega a interpretarla (`raw_response`)."""
    endpoint = pytest.importorskip("nba_api.stats.endpoints.playbyplayv3").PlayByPlayV3
    asked = []

    class Response:
        def get_dict(self):
            return _game()

    class Http:
        def send_api_request(self, endpoint, parameters, **kwargs):
            asked.append((endpoint, parameters["GameID"]))
            return Response()

    monkeypatch.setitem(endpoint.get_request.__globals__, "NBAStatsHTTP", Http)
    assert D._fetch(D.KIND, GID) == _game() and asked == [("playbyplayv3", GID)]


def test_download_writes_all_the_games_and_reads_the_cache(tmp_path):
    asked = []

    def fetch(kind, gid):
        asked.append(gid)
        # la primera respuesta del segundo partido viene cortada: se vuelve a pedir
        return _game(gid) if asked.count(gid) > 1 or gid == GID else _game(gid, end=None)

    ids = [GID, "0051900111"]
    D.download(tmp_path / "out", tmp_path / "cache", ids, fetch, pause=0)
    assert asked == [GID, "0051900111", "0051900111"]
    again = D.download(tmp_path / "out", tmp_path / "cache", ids, fetch, pause=0)
    assert len(asked) == 3                                            # la segunda vez, todo de la caché
    saved = pd.read_parquet(tmp_path / "out" / "play_by_play.parquet")
    assert saved["gameId"].value_counts().to_dict() == {GID: 17, "0051900111": 17} and len(again) == len(saved)
    assert json.loads((tmp_path / "cache" / D.KIND / f"{GID}.json").read_text(encoding="utf-8")) == _game()


def test_download_writes_nothing_if_a_game_is_missing(tmp_path):
    """Un parquet con parte de los partidos dejaría en Silver los demás sin quintetos sin que se notara."""
    def fetch(kind, gid):
        if gid == GID:
            return _game(gid)
        raise requests.Timeout("stats.nba.com no responde")

    with pytest.raises(RuntimeError, match="faltan 1 de 2 partidos \\(0051900111\\)"):
        D.download(tmp_path / "out", tmp_path / "cache", [GID, "0051900111"], fetch, pause=0)
    assert not (tmp_path / "out").exists()
    assert (tmp_path / "cache" / D.KIND / f"{GID}.json").exists()


def test_a_failed_write_keeps_the_previous_file(tmp_path, monkeypatch):
    """Un corte al escribir no deja `play_by_play.parquet` a medias: se escribe aparte y se renombra (Codex, PR #21)."""
    D.download(tmp_path / "out", tmp_path / "cache", [GID], lambda kind, gid: _game(gid), pause=0)

    def cut(self, path, **kwargs):
        path.write_bytes(b"PAR1 a medias")
        raise OSError("disco lleno")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", cut)
    with pytest.raises(OSError, match="disco lleno"):
        D.download(tmp_path / "out", tmp_path / "cache", [GID], lambda kind, gid: _game(gid), pause=0)
    assert len(pd.read_parquet(tmp_path / "out" / "play_by_play.parquet")) == 17


def test_main_uses_the_folders_asked_for(monkeypatch, tmp_path):
    asked = []

    def download(out, cache):
        asked.append((out, cache))
        return pd.DataFrame({"gameId": [GID]})

    monkeypatch.setattr(D, "download", download)
    D.main(["--out", str(tmp_path)])
    D.main(["--out", str(tmp_path), "--cache-dir", str(tmp_path / "otra")])
    assert asked == [(tmp_path, tmp_path / "_cache"), (tmp_path, tmp_path / "otra")]


def test_games_are_the_eleven_of_2019_20():
    assert len(D.GAMES) == len(set(D.GAMES)) == 11 and {g[3:5] for g in D.GAMES} == {"19"}
