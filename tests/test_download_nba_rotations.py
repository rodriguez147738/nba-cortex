"""Tests unitarios de la descarga de la rotación y las posesiones oficiales (T-38): sin red ni datos."""
from __future__ import annotations

import json

import pandas as pd
import pytest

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
        return {"teamId": tid, "teamTricode": tri, "statistics": {"minutes": "240:00", "possessions": poss, "pace": 98.4}}
    return {"boxScoreAdvanced": {"gameId": gid, "homeTeam": team(1610612748, "MIA", 98),
                                 "awayTeam": team(1610612749, "MIL", 97)}}


@pytest.mark.parametrize("gid, season", [("0049600044", 1997), ("0049900001", 2000), ("0040000047", 2001),
                                         ("0042200103", 2023), ("0052500101", 2026)])
def test_season_of(gid, season):
    assert D.season_of(gid) == season


def test_game_ids_keeps_playoffs_and_play_in_of_the_seasons(tmp_path):
    csv = tmp_path / "Games.csv"
    pd.DataFrame({"gameId": [49600044, 42200103, 22200001, 52200101, 42600101],
                  "gameType": ["Playoffs", "Playoffs", "Regular Season", "Play-in Tournament", "Playoffs"]}
                 ).to_csv(csv, index=False)
    assert D.game_ids(csv, 1997, 2026) == ["0042200103", "0049600044", "0052200101"]
    assert D.game_ids(csv, 2000, 2026) == ["0042200103", "0052200101"]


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
        raise TimeoutError("sin respuesta")

    data, how = D.cached(tmp_path, "advanced", "0042200103", broken, retries=2, pause=0)
    assert data is None and how.startswith("error: TimeoutError") and len(calls) == 3
    assert not (tmp_path / "advanced" / "0042200103.json").exists()   # un error no se guarda: se reintenta luego

    (tmp_path / "rotation" / "0042200103.json").write_text('{"resultSets": [', encoding="utf-8")   # cortado a medias
    data, how = D.cached(tmp_path, "rotation", "0042200103", fetch, pause=0)
    assert how == "descargado" and data == _rotation("0042200103")
    assert not list((tmp_path / "rotation").glob("*.tmp"))


def test_download_writes_the_three_tables(tmp_path):
    def fetch(kind, gid):
        if gid == "0049600044":                   # sin rotación (respuesta vacía)
            return {"resultSets": []} if kind == "rotation" else _advanced(gid)
        return _rotation(gid) if kind == "rotation" else _advanced(gid)

    out = D.download(["0042200103", "0049600044"], tmp_path / "out", tmp_path / "cache", fetch, pause=0)
    for name in ("game_rotation", "team_possessions", "download_status"):
        assert (tmp_path / "out" / f"{name}.parquet").exists()
    assert out["game_rotation"]["game_id"].unique().tolist() == ["0042200103"]
    assert len(out["team_possessions"]) == 4
    status = out["download_status"].set_index(["game_id", "kind"])["status"]
    assert status[("0049600044", "rotation")] == "vacía" and status[("0042200103", "rotation")] == "descargado"
    cached = json.loads((tmp_path / "cache" / "rotation" / "0049600044.json").read_text(encoding="utf-8"))
    assert cached == {"resultSets": []}
