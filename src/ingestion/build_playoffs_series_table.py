"""
OBSOLETO: sustituido por src/silver/playoffs.py, que usa Eoin + Wyatt deduplicados por ID de partido y
recupera los 5 campeones que aquí faltaban (1958, 1959, 1961, 1965, 1969). Se conserva solo como histórico.

Construye dos tablas limpias y verificables de Playoffs (1947-2026) combinando:
  - nba.sqlite (1947-1993, season_type='Playoffs')
  - hoopr_parquet/team_box (1994-2026, season_type=3)
  - playoffs_nba_api/regular_season_standings_seeds_1997_2026.parquet (para seeds 1-8)

Genera en data/bronze/playoffs_nba_api/:
  1. playoffs_series_1947_2026.parquet / .csv  (todas las series: ronda, equipos, resultado, ganador, seeds)
  2. nba_champions_1947_2026.parquet / .csv    (campeón, subcampeón, resultado de Finales por año)
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRONZE_DIR = PROJECT_ROOT / "data" / "bronze"
OUT_DIR = BRONZE_DIR / "playoffs_nba_api"

# Normalización básica de abreviaturas ESPN -> NBA estándar para cruzar seeds
ESPN_TO_NBA_ABBREV = {
    "GS": "GSW",
    "NO": "NOP",
    "NY": "NYK",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
    "BKN": "BKN",
    "PHX": "PHX",
    "CHA": "CHA",
}


def load_sqlite_playoff_games(max_season_end_year: int = 1993) -> pd.DataFrame:
    db_path = BRONZE_DIR / "kaggle_wyatt_nbadb" / "nba.sqlite"
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    df = pd.read_sql_query(
        """
        SELECT
            CAST(SUBSTR(season_id, 2, 4) AS INTEGER) + 1 AS season_end_year,
            DATE(game_date) AS game_date,
            team_abbreviation_home AS home_team,
            team_abbreviation_away AS away_team,
            CAST(pts_home AS INTEGER) AS home_pts,
            CAST(pts_away AS INTEGER) AS away_pts,
            CASE WHEN wl_home = 'W' THEN team_abbreviation_home ELSE team_abbreviation_away END AS winner
        FROM game
        WHERE season_type = 'Playoffs'
          AND wl_home IS NOT NULL
        """,
        con,
    )
    con.close()
    df = df[df["season_end_year"] <= max_season_end_year].copy()
    df["source"] = "nba_sqlite"
    return df


def load_hoopr_playoff_games(min_season_end_year: int = 1994) -> pd.DataFrame:
    p_glob = (BRONZE_DIR / "hoopr_parquet" / "team_box" / "*.parquet").as_posix()
    df = duckdb.sql(
        f"""
        SELECT
            CAST(season AS INTEGER) AS season_end_year,
            CAST(game_date AS VARCHAR) AS game_date,
            team_abbreviation AS home_team,
            opponent_team_abbreviation AS away_team,
            CAST(team_score AS INTEGER) AS home_pts,
            CAST(opponent_team_score AS INTEGER) AS away_pts,
            CASE WHEN team_winner THEN team_abbreviation ELSE opponent_team_abbreviation END AS winner
        FROM read_parquet('{p_glob}')
        WHERE season_type = 3
          AND team_home_away = 'home'
          AND season >= {min_season_end_year}
          AND team_score IS NOT NULL
        """
    ).df()
    for col in ("home_team", "away_team", "winner"):
        df[col] = df[col].replace(ESPN_TO_NBA_ABBREV)
    df["source"] = "hoopr_parquet"
    return df


def assign_rounds_for_season(season_series: pd.DataFrame) -> pd.DataFrame:
    """Etiqueta rondas recorriendo el árbol hacia atrás desde las Finales (última serie)."""
    df = season_series.sort_values("end_date").reset_index(drop=True)
    rounds = [""] * len(df)

    # Última serie cronológica = NBA Finals
    finals_idx = df["end_date"].idxmax()
    rounds[finals_idx] = "NBA Finals"
    finals_teams = {df.loc[finals_idx, "winner"], df.loc[finals_idx, "loser"]}

    # Conference Finals: series cuyo ganador está en las Finales (distintas a Finals)
    cf_teams: set[str] = set()
    for i, row in df.iterrows():
        if rounds[i]:
            continue
        if row["winner"] in finals_teams:
            rounds[i] = "Conference Finals"
            cf_teams.update([row["winner"], row["loser"]])

    # Conference Semifinals: series cuyo ganador llegó a Conference Finals
    cs_teams: set[str] = set()
    for i, row in df.iterrows():
        if rounds[i]:
            continue
        if row["winner"] in cf_teams:
            rounds[i] = "Conference Semifinals"
            cs_teams.update([row["winner"], row["loser"]])

    # Resto = First Round (o ronda previa en eras antiguas)
    for i in range(len(df)):
        if not rounds[i]:
            rounds[i] = "First Round"

    df["round"] = rounds
    return df


def attach_seeds(series_df: pd.DataFrame) -> pd.DataFrame:
    standings_path = OUT_DIR / "regular_season_standings_seeds_1997_2026.parquet"
    if not standings_path.exists():
        return series_df

    st = pd.read_parquet(standings_path)
    # Normalizamos nombre/abreviatura si está TeamSlug o TeamName o TeamID; usamos TeamName/City o mapeo por nba_api static_teams
    teams_static_path = BRONZE_DIR / "nba_api" / "static_teams.parquet"
    if not teams_static_path.exists() or "TeamID" not in st.columns:
        return series_df

    t_static = pd.read_parquet(teams_static_path)[["id", "abbreviation"]]
    st = st.merge(t_static, left_on="TeamID", right_on="id", how="left")

    seed_col = "PlayoffRank" if "PlayoffRank" in st.columns else None
    conf_col = "Conference" if "Conference" in st.columns else None
    if not seed_col:
        return series_df

    lookup = (
        st[["SEASON_END_YEAR", "abbreviation", seed_col, conf_col]]
        .dropna(subset=["abbreviation"])
        .drop_duplicates(subset=["SEASON_END_YEAR", "abbreviation"])
    )
    # En temporadas antiguas algunos equipos tenían abreviaturas históricas (NJN, SEA, NOH, NOK, CHH, VAN, WSB)
    # Cruzamos directamente donde coincida la abreviatura moderna
    series_df = series_df.merge(
        lookup.rename(
            columns={
                "SEASON_END_YEAR": "season_end_year",
                "abbreviation": "winner",
                seed_col: "winner_seed",
                conf_col: "winner_conf",
            }
        ),
        on=["season_end_year", "winner"],
        how="left",
    )
    series_df = series_df.merge(
        lookup.rename(
            columns={
                "SEASON_END_YEAR": "season_end_year",
                "abbreviation": "loser",
                seed_col: "loser_seed",
                conf_col: "loser_conf",
            }
        ),
        on=["season_end_year", "loser"],
        how="left",
    )
    return series_df


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df_old = load_sqlite_playoff_games(1993)
    df_new = load_hoopr_playoff_games(1994)
    games = pd.concat([df_old, df_new], ignore_index=True)

    # Identificador único de serie por (temporada, par ordenado de equipos)
    games["team_pair"] = games.apply(
        lambda r: tuple(sorted([str(r["home_team"]), str(r["away_team"])])), axis=1
    )

    series_rows = []
    for (season, pair), grp in games.groupby(["season_end_year", "team_pair"]):
        t1, t2 = pair
        w1 = int((grp["winner"] == t1).sum())
        w2 = int((grp["winner"] == t2).sum())
        if w1 >= w2:
            winner, loser, w_wins, l_wins = t1, t2, w1, w2
        else:
            winner, loser, w_wins, l_wins = t2, t1, w2, w1
        series_rows.append(
            {
                "season_end_year": int(season),
                "winner": winner,
                "loser": loser,
                "winner_wins": w_wins,
                "loser_wins": l_wins,
                "series_result": f"{w_wins}-{l_wins}",
                "total_games": len(grp),
                "start_date": str(grp["game_date"].min()),
                "end_date": str(grp["game_date"].max()),
                "source": grp["source"].iloc[0],
            }
        )

    series_df = pd.DataFrame(series_rows)
    labeled_frames = []
    for _, grp in series_df.groupby("season_end_year", sort=True):
        labeled_frames.append(assign_rounds_for_season(grp))
    series_df = pd.concat(labeled_frames, ignore_index=True)
    series_df = attach_seeds(series_df)

    # Orden limpio
    round_order = {"First Round": 1, "Conference Semifinals": 2, "Conference Finals": 3, "NBA Finals": 4}
    series_df["round_num"] = series_df["round"].map(round_order).fillna(0).astype(int)
    series_df = series_df.sort_values(["season_end_year", "round_num", "end_date"]).reset_index(drop=True)

    series_df.to_parquet(OUT_DIR / "playoffs_series_1947_2026.parquet", index=False)
    series_df.to_csv(OUT_DIR / "playoffs_series_1947_2026.csv", index=False)

    champs = (
        series_df[series_df["round"] == "NBA Finals"][
            [
                "season_end_year",
                "winner",
                "loser",
                "series_result",
                "total_games",
                "end_date",
                *(c for c in ("winner_seed", "loser_seed") if c in series_df.columns),
            ]
        ]
        .rename(columns={"winner": "champion", "loser": "runner_up", "end_date": "finals_end_date"})
        .sort_values("season_end_year")
        .reset_index(drop=True)
    )
    champs.to_parquet(OUT_DIR / "nba_champions_1947_2026.parquet", index=False)
    champs.to_csv(OUT_DIR / "nba_champions_1947_2026.csv", index=False)

    print(f"OK: {len(series_df):,} series de Playoffs (1947-2026) guardadas.")
    print(f"OK: {len(champs)} campeones de la NBA guardados. Últimos 10 campeones:")
    print(champs.tail(10).to_string(index=False))


if __name__ == "__main__":
    main()
