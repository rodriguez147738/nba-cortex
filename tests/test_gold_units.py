"""Tests unitarios de los SQL de Gold con datos sintéticos (sin datos reales)."""
from __future__ import annotations

import duckdb
import pandas as pd
import pytest

from src.gold.build import on_off_sql


def _stint(game_id, home, away, home_pts, away_pts, home_poss, away_poss, minutes, season_type="playoffs", teams=("CLE", "GSW")):
    """Un tramo de 2016. `home` y `away`: los cinco de cada equipo, una letra por jugador."""
    return {"game_id": game_id, "season": 2016, "season_type": season_type, "duration_seconds": 60.0 * minutes,
            "home_team_abbr": teams[0], "away_team_abbr": teams[1],
            **{f"home_player_{k}": p for k, p in enumerate(home, 1)}, **{f"away_player_{k}": p for k, p in enumerate(away, 1)},
            "home_pts": home_pts, "away_pts": away_pts, "home_poss": home_poss, "away_poss": away_poss}


def _on_off(stints, season_type="playoffs"):
    con = duckdb.connect()
    con.register("fact_lineup_stint", pd.DataFrame(stints))
    return con.execute(on_off_sql(season_type)).df().set_index("player_id")


STINTS = [
    # partido 1, CLE en casa: con «a» +10 en 20 posesiones; sin él (entra «f»), -4 en 10
    _stint("1", "abcde", "vwxyz", 30, 20, 20, 20, 10),
    _stint("1", "fbcde", "vwxyz", 6, 10, 10, 10, 5),
    # partido 2, CLE fuera y «a» sin jugar: también cuenta como «sin él»
    _stint("2", "vwxyz", "fbcde", 24, 20, 20, 16, 10, teams=("GSW", "CLE")),
    # otro tipo de temporada: fuera
    _stint("3", "abcde", "vwxyz", 99, 0, 10, 10, 10, season_type="regular"),
]


def test_on_off_counts_points_and_possessions_with_and_without_each_player():
    table = _on_off(STINTS)
    assert sorted(table.index) == list("abcdefvwxyz")
    a = table.loc["a"]
    assert (a.team_abbr, a.on_minutes, a.on_pts, a.on_opp_pts, a.on_poss, a.on_opp_poss) == ("CLE", 10, 30, 20, 20, 20)
    assert (a.off_minutes, a.off_pts, a.off_opp_pts, a.off_poss, a.off_opp_poss) == (15, 26, 34, 26, 30)
    # cada equipo entre sus propias posesiones: 100 × 30/20 − 100 × 20/20, y menos (100 × 26/26 − 100 × 34/30)
    assert a.on_court_plus_minus_per_100_poss == pytest.approx(50)
    assert a.net_plus_minus_per_100_poss == pytest.approx(50 - (100 - 100 * 34 / 30))
    # el rival, con los puntos al revés
    v = table.loc["v"]
    assert (v.team_abbr, v.on_pts, v.on_opp_pts, v.off_minutes) == ("GSW", 54, 56, 0)


def test_on_off_is_null_without_possessions_to_compare():
    """Quien juega todos los minutos no tiene «sin él», y quien sale unos segundos sin posesiones no tiene «con él»."""
    table = _on_off([*STINTS, _stint("2", "vwxyg", "fbcde", 0, 0, 0, 1, 0.1, teams=("GSW", "CLE"))])
    always, seconds = table.loc["v"], table.loc["g"]
    assert always.off_poss == 0 and pd.isna(always.net_plus_minus_per_100_poss)
    assert always.on_court_plus_minus_per_100_poss == pytest.approx(100 * 54 / 50 - 100 * 56 / 47)
    assert seconds.on_minutes == pytest.approx(0.1)
    assert pd.isna(seconds.on_court_plus_minus_per_100_poss) and pd.isna(seconds.net_plus_minus_per_100_poss)


def test_on_off_only_accepts_known_season_types():
    with pytest.raises(ValueError, match="season_type desconocido"):
        on_off_sql("playoffs' OR '1'='1")


def test_on_off_ignores_players_without_a_crossed_id_and_separates_teams():
    """Un jugador sin cruce (ID nulo) no crea una fila, pero su tramo cuenta para el equipo; y las filas van por equipo."""
    table = _on_off([_stint("1", ["a", "b", "c", "d", None], "vwxyz", 10, 8, 10, 10, 5),
                     _stint("2", "abcde", "lmnop", 10, 8, 10, 10, 5, teams=("BOS", "MIA"))])
    a = table.loc[["a"]].set_index("team_abbr")
    assert table.index.notna().all() and sorted(a.index) == ["BOS", "CLE"] and (a.on_pts == 10).all()
