"""
Capa Bronze - Descarga de estadísticas oficiales agregadas de PLAYOFFS vía nba_api (stats.nba.com).
Descarga temporadas 1996-97 a 2025-26 (donde existen métricas avanzadas oficiales en stats.nba.com):
  - Jugadores Playoffs (Base + Advanced: OFF_RATING, DEF_RATING, NET_RATING, USG_PCT, TS_PCT, PIE...)
  - Equipos Playoffs (Base + Advanced: OFF_RATING, DEF_RATING, NET_RATING, PACE, EFG_PCT, TS_PCT...)
  - Clasificación Regular Season / Seeds (1996-97 a 2025-26) para cruzar cabezas de serie de Playoffs.
Guarda archivos combinados en data/bronze/playoffs_nba_api/.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
from nba_api.stats.endpoints import (
    leaguedashplayerstats,
    leaguedashteamstats,
    leaguestandingsv3,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "bronze" / "playoffs_nba_api"
CACHE_DIR = OUT_DIR / "_season_cache"

SEASONS = [f"{y}-{str(y + 1)[-2:]}" for y in range(1996, 2026)]  # 1996-97 .. 2025-26


def fetch_with_retry(fn, label: str, max_retries: int = 3) -> pd.DataFrame | None:
    for attempt in range(1, max_retries + 1):
        try:
            time.sleep(0.65)
            df = fn()
            return df
        except Exception as exc:
            wait = 2.0 * attempt
            print(f"    [Intento {attempt}/{max_retries}] Error en {label}: {exc} -> reintentando en {wait:.0f}s")
            time.sleep(wait)
    print(f"    [FALLO] No se pudo descargar {label}")
    return None


def download_group(prefix: str, fetcher_factory) -> pd.DataFrame:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for season in SEASONS:
        cache_file = CACHE_DIR / f"{prefix}_{season.replace('-', '_')}.parquet"
        if cache_file.exists():
            frames.append(pd.read_parquet(cache_file))
            continue

        df = fetch_with_retry(lambda s=season: fetcher_factory(s), f"{prefix} {season}")
        if df is not None and not df.empty:
            df["SEASON"] = season
            df["SEASON_END_YEAR"] = int(season[:4]) + 1
            df["INGESTED_AT_UTC"] = datetime.now(timezone.utc).isoformat()
            df.to_parquet(cache_file, index=False)
            frames.append(df)
            print(f"  OK {prefix:<24} {season}: {len(df):>4} filas")
        else:
            print(f"  -- {prefix:<24} {season}: sin datos")

    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)
    out_path = OUT_DIR / f"{prefix}_1997_2026.parquet"
    combined.to_parquet(out_path, index=False)
    print(f">>> Guardado {out_path.name}: {len(combined):,} filas totales ({combined['SEASON'].nunique()} temporadas)\n")
    return combined


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print("=== 1/5 Jugadores Playoffs (Base - PerGame) ===")
    download_group(
        "playoffs_players_base",
        lambda s: leaguedashplayerstats.LeagueDashPlayerStats(
            season=s,
            season_type_all_star="Playoffs",
            measure_type_detailed_defense="Base",
            per_mode_detailed="PerGame",
            timeout=30,
        ).get_data_frames()[0],
    )

    print("=== 2/5 Jugadores Playoffs (Advanced: NET_RATING, USG%, TS%, PIE...) ===")
    download_group(
        "playoffs_players_advanced",
        lambda s: leaguedashplayerstats.LeagueDashPlayerStats(
            season=s,
            season_type_all_star="Playoffs",
            measure_type_detailed_defense="Advanced",
            per_mode_detailed="Totals",
            timeout=30,
        ).get_data_frames()[0],
    )

    print("=== 3/5 Equipos Playoffs (Base - PerGame) ===")
    download_group(
        "playoffs_teams_base",
        lambda s: leaguedashteamstats.LeagueDashTeamStats(
            season=s,
            season_type_all_star="Playoffs",
            measure_type_detailed_defense="Base",
            per_mode_detailed="PerGame",
            timeout=30,
        ).get_data_frames()[0],
    )

    print("=== 4/5 Equipos Playoffs (Advanced: OFF/DEF/NET_RATING, PACE, TS%...) ===")
    download_group(
        "playoffs_teams_advanced",
        lambda s: leaguedashteamstats.LeagueDashTeamStats(
            season=s,
            season_type_all_star="Playoffs",
            measure_type_detailed_defense="Advanced",
            per_mode_detailed="Totals",
            timeout=30,
        ).get_data_frames()[0],
    )

    print("=== 5/5 Standings / Seeds Regular Season (1996-97 a 2025-26) ===")
    download_group(
        "regular_season_standings_seeds",
        lambda s: leaguestandingsv3.LeagueStandingsV3(
            season=s,
            season_type="Regular Season",
            timeout=30,
        ).get_data_frames()[0],
    )


if __name__ == "__main__":
    main()
