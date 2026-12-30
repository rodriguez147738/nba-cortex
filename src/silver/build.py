"""Orquestador de la capa Silver: construye, valida (Pandera) y escribe cada tabla en data/silver/*.parquet.

El orden importa: cada tabla se registra como vista DuckDB para que las siguientes puedan usarla.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

import duckdb
import pandas as pd

from src.common import bronze, paths
from src.silver import (
    absences,
    awards,
    games,
    lineups,
    participation,
    player_seasons,
    players,
    playoffs,
    salaries,
    schemas,
    standings,
    team_seasons,
    teams,
)


@dataclass(frozen=True)
class SilverTable:
    name: str
    build: Callable[[duckdb.DuckDBPyConnection], pd.DataFrame]
    schema: object | None
    view: str  # nombre de la vista DuckDB para las tablas siguientes


SILVER_TABLES: list[SilverTable] = [
    SilverTable("team_seasons_xref", teams.build_team_seasons_xref, schemas.TEAM_SEASONS_XREF, "xref_teams"),
    SilverTable("games", games.build_games, schemas.GAMES, "silver_games"),
    SilverTable("player_game_evidence", participation.build_participation_evidence, schemas.PLAYER_GAME_EVIDENCE,
                "silver_player_game_evidence"),
    # después de partidos y evidencia: el cruce por equipo y temporada usa la misma definición de "jugó"
    SilverTable("player_xref", players.build_player_xref, schemas.PLAYER_XREF, "xref_players"),
    SilverTable("players", lambda c: players.build_players(c, c.execute("SELECT * FROM xref_players").df()),
                schemas.PLAYERS, "silver_players"),
    # antes de player_games: sus partidos por temporada (BBRef) sirven para quitar filas que los contradicen
    SilverTable("player_seasons", player_seasons.build_player_seasons, schemas.PLAYER_SEASONS, "silver_player_seasons"),
    SilverTable("player_games", games.build_player_games, schemas.PLAYER_GAMES, "silver_player_games"),
    # después de player_games y player_seasons: los totales que faltan se completan con la suma de sus jugadores,
    # comprobada con los totales de temporada de BBRef
    SilverTable("team_games", games.build_team_games, schemas.TEAM_GAMES, "silver_team_games"),
    # después de player_games y team_games: el box score completa titulares y valida minutos, +/- y posesiones
    SilverTable("lineup_stints", lineups.build_lineup_stints, schemas.LINEUP_STINTS, "silver_lineup_stints"),
    SilverTable("team_standings", standings.build_team_standings, schemas.TEAM_STANDINGS, "silver_team_standings"),
    # después de player_games: una ausencia contradicha por una participación se descarta
    SilverTable("player_game_absences", absences.build_player_game_absences, schemas.PLAYER_GAME_ABSENCES,
                "silver_player_game_absences"),
    SilverTable("player_season_shooting", player_seasons.build_player_season_shooting, None, "silver_player_season_shooting"),
    SilverTable("player_season_pbp", player_seasons.build_player_season_pbp, None, "silver_player_season_pbp"),
    SilverTable("team_seasons", team_seasons.build_team_seasons, schemas.TEAM_SEASONS, "silver_team_seasons"),
    SilverTable("playoff_series", playoffs.build_playoff_series, schemas.PLAYOFF_SERIES, "silver_playoff_series"),
    SilverTable("champions", lambda c: playoffs.build_champions(c.execute("SELECT * FROM silver_playoff_series").df()),
                schemas.CHAMPIONS, "silver_champions"),
    SilverTable("award_votes", awards.build_award_votes, schemas.AWARD_VOTES, "silver_award_votes"),
    SilverTable("finals_mvp", awards.build_finals_mvp, schemas.FINALS_MVP, "silver_finals_mvp"),
    SilverTable("all_league_teams", awards.build_all_league_teams, schemas.ALL_LEAGUE_TEAMS, "silver_all_league_teams"),
    # después de player_seasons, player_games, team_games y player_game_absences: dicen con qué equipo estaba un traspasado
    SilverTable("all_star_selections", awards.build_all_star, schemas.ALL_STAR, "silver_all_star_selections"),
    SilverTable("draft_picks", awards.build_draft_picks, None, "silver_draft_picks"),
    SilverTable("player_salaries", salaries.build_player_salaries, schemas.PLAYER_SALARIES, "silver_player_salaries"),
    SilverTable("team_payrolls", salaries.build_team_payrolls, schemas.TEAM_PAYROLLS, "silver_team_payrolls"),
]


def register_existing(con: duckdb.DuckDBPyConnection, upto: str | None = None) -> None:
    """Registra como vistas las tablas Silver ya escritas (para reconstruir solo una parte)."""
    for t in SILVER_TABLES:
        if t.name == upto:
            break
        path = paths.SILVER_DIR / f"{t.name}.parquet"
        if path.exists():
            con.execute(f"CREATE OR REPLACE VIEW {t.view} AS SELECT * FROM read_parquet({bronze.sql_path(path)})")


def build_silver(only: list[str] | None = None) -> dict:
    paths.SILVER_DIR.mkdir(parents=True, exist_ok=True)
    con = bronze.connect()
    if only:
        register_existing(con)
    manifest = {"generated_at_utc": datetime.now(timezone.utc).isoformat(), "tables": {}}
    for t in SILVER_TABLES:
        if only and t.name not in only:
            continue
        start = time.time()
        df = schemas.validate(t.name, t.schema, t.build(con))
        path = paths.SILVER_DIR / f"{t.name}.parquet"
        df.to_parquet(path, index=False)
        con.execute(f"CREATE OR REPLACE VIEW {t.view} AS SELECT * FROM read_parquet({bronze.sql_path(path)})")
        manifest["tables"][t.name] = {"rows": len(df), "columns": len(df.columns), "seconds": round(time.time() - start, 1)}
        print(f"  OK silver.{t.name:<24} {len(df):>10,} filas  ({time.time() - start:5.1f}s)")
    manifest_path = paths.SILVER_DIR / "_manifest.json"
    if only and manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        previous["tables"].update(manifest["tables"])
        manifest = {**previous, "generated_at_utc": manifest["generated_at_utc"]}
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    con.close()
    return manifest
