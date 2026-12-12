"""
Cliente reutilizable y verificación inicial de nba_api (stats.nba.com).
Descarga catálogos estáticos de jugadores/equipos y prueba una consulta en vivo
de la temporada actual guardándola en data/bronze/nba_api/.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
from nba_api.stats.static import players, teams
from nba_api.stats.endpoints import leaguedashplayerstats

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "bronze" / "nba_api"


def export_static_catalogs() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df_players = pd.DataFrame(players.get_players())
    df_teams = pd.DataFrame(teams.get_teams())
    df_players.to_parquet(OUT_DIR / "static_players.parquet", index=False)
    df_teams.to_parquet(OUT_DIR / "static_teams.parquet", index=False)
    print(f"OK: static_players ({len(df_players)} filas) y static_teams ({len(df_teams)} filas)")


def fetch_season_player_stats(season: str = "2024-25") -> bool:
    """Descarga estadísticas agregadas de jugadores por temporada desde stats.nba.com."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f">>> Consultando nba_api (LeagueDashPlayerStats) para temporada {season}...")
    try:
        time.sleep(0.8)
        endpoint = leaguedashplayerstats.LeagueDashPlayerStats(
            season=season,
            per_mode_detailed="Per100Possessions",
            timeout=30,
        )
        df = endpoint.get_data_frames()[0]
        df["ingested_at_utc"] = datetime.now(timezone.utc).isoformat()
        out_file = OUT_DIR / f"league_dash_player_per100_{season.replace('-', '_')}.parquet"
        df.to_parquet(out_file, index=False)
        print(f"    OK: {len(df)} jugadores guardados en {out_file.name}")
        return True
    except Exception as exc:
        print(f"    AVISO: stats.nba.com no respondió a tiempo ({exc}). Los catálogos estáticos sí están listos.")
        return False


if __name__ == "__main__":
    export_static_catalogs()
    fetch_season_player_stats("2024-25")
    fetch_season_player_stats("2025-26")
