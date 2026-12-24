"""Rutas del Lakehouse (Medallion) del proyecto."""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
BRONZE_DIR = DATA_DIR / "bronze"
SILVER_DIR = DATA_DIR / "silver"
GOLD_DIR = DATA_DIR / "gold"
GOLD_DB = GOLD_DIR / "nba_cortex.duckdb"
GOLD_EXPORTS = GOLD_DIR / "exports"
REFERENCE_DIR = DATA_DIR / "reference"
DOCS_DIR = PROJECT_ROOT / "docs"

SUMITRO = BRONZE_DIR / "kaggle_sumitro_stats"
EOIN = BRONZE_DIR / "kaggle_eoinamoore_historical"
WYATT = BRONZE_DIR / "kaggle_wyatt_nbadb"
SALARIES = BRONZE_DIR / "nba_salaries" / "salaries_and_caps"
BBREF = BRONZE_DIR / "bbref"
NBA_API_GAMES = BRONZE_DIR / "nba_api_games"  # rotación y posesiones oficiales por partido (playoffs y play-in)

# Última temporada completa. La siguiente (en curso) se conserva con season_complete = false.
LAST_COMPLETE_SEASON = 2026
FIRST_SEASON = 1947
