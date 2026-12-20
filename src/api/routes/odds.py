"""Probabilidades del simulador de playoffs (F1): la salida de Codex en data/ml/playoff_sim/odds.parquet
(docs/contratos_ml.md), leída con DuckDB y cruzada con el cuadro real de Gold."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path as FilePath
from typing import Annotated, Any, Literal

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from src.api.db import one, rows
from src.api.routes import NOT_FOUND, Db
from src.api.routes.playoffs import SERIES_ID
from src.api.schemas import ErrorMessage, PlayoffOdds, SeriesOdds

router = APIRouter(tags=["playoffs"])

ODDS_FILE = FilePath("playoff_sim") / "odds.parquet"
UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorMessage, "description": "Falta la salida del simulador o no se puede leer"}}
GAME_ID = r"^\d{10}$"
# Probabilidad de ganar cada ronda del cuadro, por su distancia a la Final, a partir de los hitos del simulador:
# ganar la Final es el título; la final de conferencia, llegar a la Final; las semifinales, llegar a la final de
# conferencia; la primera ronda, p_round1, solo si el equipo la juega (con p_round2 nula entró exento en las
# semifinales y p_round1 es la primera eliminatoria que juega). Nula si no juega esa ronda: p_conf_finals lo es para
# quien entra directamente en la final de conferencia (o de división).
P_WIN_BY_DEPTH = {
    0: "o.p_champion",
    1: "o.p_finals",
    2: "o.p_conf_finals",
    3: "CASE WHEN o.p_round2 IS NOT NULL THEN o.p_round1 END",
}


def odds_file(request: Request) -> str:
    """Ruta del parquet del simulador; 503 si no se ha generado."""
    path = request.app.state.ml_dir / ODDS_FILE
    if not path.exists():
        raise HTTPException(503, f"Falta {ODDS_FILE.as_posix()}: genera la simulación con python -m src.ml.playoff_sim")
    return str(path)


OddsFile = Annotated[str, Depends(odds_file)]


@contextmanager
def readable_odds() -> Iterator[None]:
    """503 si el parquet no se puede leer: a medio escribir (el simulador lo está generando) o borrado entre medias."""
    try:
        yield
    except (duckdb.InvalidInputException, duckdb.IOException) as e:
        raise HTTPException(503, f"No se puede leer {ODDS_FILE.as_posix()}: ¿se está generando?") from e


def simulated(db: Db, odds: str, season: int) -> dict[str, Any]:
    """Versión del modelo y simulaciones por corte de una temporada; 404 si el simulador no la cubre."""
    return one(db, """SELECT any_value(n_sims) AS n_sims, any_value(model_version) AS model_version
                      FROM read_parquet(?) WHERE season = ? AND scenario_id = 'base' HAVING count(*) > 0""",
               [odds, season], not_found=f"No hay simulación de los playoffs de {season}")


@router.get("/playoffs/{season}/odds", response_model=PlayoffOdds, responses={**NOT_FOUND, **UNAVAILABLE})
def playoff_odds(season: Annotated[int, Path(ge=1947, le=2100)], db: Db, odds: OddsFile,
                 scenario: Annotated[Literal["base"], Query(
                     description="Escenario: por ahora solo `base`, la simulación real (los what-if llegan con F6)")]
                 = "base",
                 from_game: Annotated[str | None, Query(
                     pattern=GAME_ID, description="Simular desde este partido, con lo jugado los días anteriores "
                                                  "(sin él, desde el inicio de los playoffs)")] = None):
    """Probabilidad de cada equipo de ganar cada ronda y el título, desde el inicio de los playoffs o desde un
    partido. Las rondas son las del cuadro real de esa temporada, de la primera a la Final."""
    one(db, "SELECT season FROM dim_season WHERE season = ?", [season], not_found=f"No existe la temporada {season}")
    with readable_odds():
        meta = simulated(db, odds, season)
        rounds = rows(db, """
            SELECT min(round_num) AS round_num, any_value(round_name) AS round_name, depth_from_finals
            FROM fact_playoff_series WHERE season = ? GROUP BY depth_from_finals ORDER BY depth_from_finals DESC""",
                      [season])
        p_win = ", ".join(f"{P_WIN_BY_DEPTH[r['depth_from_finals']]} AS p{i}" for i, r in enumerate(rounds))
        # por probabilidad de título y, a igualdad (los eliminados, ya con 0), por la de las rondas anteriores: el que
        # cayó en la final de conferencia, antes que el que cayó en primera ronda. Una ronda de la que se está exento
        # (nula) cuenta como superada: el exento que cayó en semifinales va antes que quien cayó en primera ronda
        by_round = ", ".join(f"coalesce(p{i}, 1) DESC" for i in reversed(range(len(rounds))))
        teams = rows(db, f"""
            SELECT o.team_abbr, {p_win} FROM read_parquet(?) o
            WHERE o.season = ? AND o.scenario_id = ? AND o.mode = ? AND o.from_game_id IS NOT DISTINCT FROM ?
            ORDER BY {by_round}, o.team_abbr""",
                     [odds, season, scenario, "from_game" if from_game else "start", from_game])
        if not teams:
            raise HTTPException(404, f"No hay simulación de {season} desde el partido {from_game}")
        cutoffs = rows(db, """
            SELECT min(o.from_game_id) AS game_id, CAST(g.game_date AS DATE) AS game_date
            FROM (SELECT DISTINCT from_game_id FROM read_parquet(?)
                  WHERE season = ? AND scenario_id = ? AND mode = 'from_game') o
            JOIN fact_game g ON g.game_id = o.from_game_id
            GROUP BY CAST(g.game_date AS DATE) ORDER BY game_date""", [odds, season, scenario])
    cutoff_date = next((c["game_date"] for c in rows(db, "SELECT CAST(game_date AS DATE) AS game_date FROM fact_game "
                                                       "WHERE game_id = ?", [from_game])), None) if from_game else None
    return {"season": season, "scenario": scenario, "from_game": from_game, "cutoff_date": cutoff_date, **meta,
            "rounds": rounds, "cutoffs": cutoffs,
            "teams": [{"team_abbr": t["team_abbr"], "p_win": [t[f"p{i}"] for i in range(len(rounds))]} for t in teams]}


@router.get("/playoffs/series/{series_id}/odds", response_model=SeriesOdds, responses={**NOT_FOUND, **UNAVAILABLE})
def series_odds(series_id: Annotated[str, SERIES_ID], db: Db, odds: OddsFile):
    """Antes de cada partido de una serie, la probabilidad de que la gane quien la acabó ganando, según el simulador
    con lo jugado hasta el día anterior. La liguilla de 1954 no tiene: el simulador da la de pasar de fase."""
    s = one(db, """SELECT series_id, season, stage, depth_from_finals, winner_abbr, loser_abbr
                   FROM fact_playoff_series WHERE series_id = ?""", [series_id],
            not_found=f"No existe la serie {series_id}")
    if s["stage"] != "knockout":
        raise HTTPException(404, f"{series_id} es un enfrentamiento de la liguilla: el simulador da la probabilidad de "
                                 f"pasar de fase (/playoffs/{s['season']}/odds), no la de cada enfrentamiento")
    with readable_odds():
        meta = simulated(db, odds, s["season"])
        games = rows(db, f"""
            SELECT g.game_id, CAST(g.game_date AS DATE) AS game_date, g.series_game_number,
                   {P_WIN_BY_DEPTH[s['depth_from_finals']]} AS p_winner
            FROM fact_game g
            LEFT JOIN read_parquet(?) o ON o.from_game_id = g.game_id AND o.season = g.season
                 AND o.scenario_id = 'base' AND o.mode = 'from_game' AND o.team_abbr = ?
            WHERE g.series_id = ? ORDER BY g.game_date, g.game_id""", [odds, s["winner_abbr"], series_id])
    return {**{k: s[k] for k in ("series_id", "season", "winner_abbr", "loser_abbr")}, **meta, "games": games}
