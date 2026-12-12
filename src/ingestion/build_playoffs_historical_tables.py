"""
OBSOLETO: sustituido por la capa Silver (src/silver/player_seasons.py usa los totales y avanzadas de playoffs
de Basketball-Reference, con IDs de BBRef y sin los huecos de box score anteriores a 1955). Además, este script
leía con ignore_errors=true, que descarta filas sin avisar. Se conserva solo como histórico.

Copia el dataset histórico de Kaggle 'eoinamoore/historical-nba-data-and-player-box-scores'
(1947-2026, con 102.249 box scores de jugadores en Playoffs) a data/bronze/kaggle_eoinamoore_historical/
y genera las 5 tablas espejo de Playoffs (1947-2026) en data/bronze/playoffs_historical_1947_2026/:
  1. Playoffs_Player_Totals.csv           (1947-2026)
  2. Playoffs_Player_Per_Game.csv         (1947-2026)
  3. Playoffs_Player_Per_36_Minutes.csv   (1952-2026)
  4. Playoffs_Player_Per_100_Poss.csv     (1974-2026)
  5. Playoffs_Player_Advanced.csv         (1947-2026, enriquecido con nba_api 1997-2026)
"""
from __future__ import annotations

import shutil
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
import kagglehub

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRONZE_DIR = PROJECT_ROOT / "data" / "bronze"
EOIN_DIR = BRONZE_DIR / "kaggle_eoinamoore_historical"
OUT_DIR = BRONZE_DIR / "playoffs_historical_1947_2026"


def sync_eoinamoore_to_bronze() -> Path:
    cached = Path(kagglehub.dataset_download("eoinamoore/historical-nba-data-and-player-box-scores"))
    EOIN_DIR.mkdir(parents=True, exist_ok=True)
    copied = 0
    for item in cached.rglob("*"):
        if item.is_file():
            target = EOIN_DIR / item.relative_to(cached)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists() or target.stat().st_size != item.stat().st_size:
                shutil.copy2(item, target)
            copied += 1
    print(f"OK: {copied} archivos listos en {EOIN_DIR}")
    return EOIN_DIR


def build_playoffs_tables() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p_stats = (EOIN_DIR / "PlayerStatistics.csv").as_posix()
    t_stats = (EOIN_DIR / "TeamStatistics.csv").as_posix()

    # 1. Agregación de jugadores en Playoffs (1947-2026) por (season, personId, team)
    # Nota: en NBA Playoffs el año de cierre de temporada es siempre el año calendario de abril-junio
    # (excepto la burbuja de 2020 que terminó en octubre de 2020 -> mismo año calendario!).
    player_agg = duckdb.sql(
        f"""
        WITH raw AS (
            SELECT
                YEAR(CAST(gameDateTimeEst AS TIMESTAMP)) AS season,
                personId AS player_id,
                TRIM(COALESCE(firstName, '') || ' ' || COALESCE(lastName, '')) AS player,
                TRIM(COALESCE(playerteamCity, '') || ' ' || COALESCE(playerteamName, '')) AS team,
                COALESCE(TRY_CAST(numMinutes AS DOUBLE), 0.0) AS mp,
                COALESCE(TRY_CAST(points AS DOUBLE), 0.0) AS pts,
                COALESCE(TRY_CAST(fieldGoalsMade AS DOUBLE), 0.0) AS fg,
                COALESCE(TRY_CAST(fieldGoalsAttempted AS DOUBLE), 0.0) AS fga,
                COALESCE(TRY_CAST(threePointersMade AS DOUBLE), 0.0) AS x3p,
                COALESCE(TRY_CAST(threePointersAttempted AS DOUBLE), 0.0) AS x3pa,
                COALESCE(TRY_CAST(freeThrowsMade AS DOUBLE), 0.0) AS ft,
                COALESCE(TRY_CAST(freeThrowsAttempted AS DOUBLE), 0.0) AS fta,
                COALESCE(TRY_CAST(reboundsOffensive AS DOUBLE), 0.0) AS orb,
                COALESCE(TRY_CAST(reboundsDefensive AS DOUBLE), 0.0) AS drb,
                COALESCE(TRY_CAST(reboundsTotal AS DOUBLE), 0.0) AS trb,
                COALESCE(TRY_CAST(assists AS DOUBLE), 0.0) AS ast,
                COALESCE(TRY_CAST(steals AS DOUBLE), 0.0) AS stl,
                COALESCE(TRY_CAST(blocks AS DOUBLE), 0.0) AS blk,
                COALESCE(TRY_CAST(turnovers AS DOUBLE), 0.0) AS tov,
                COALESCE(TRY_CAST(foulsPersonal AS DOUBLE), 0.0) AS pf,
                TRY_CAST(plusMinusPoints AS DOUBLE) AS plus_minus,
                CASE WHEN COALESCE(TRY_CAST(numMinutes AS DOUBLE), 0.0) > 0
                          OR COALESCE(TRY_CAST(points AS DOUBLE), 0.0) > 0
                          OR COALESCE(TRY_CAST(fieldGoalsAttempted AS DOUBLE), 0.0) > 0
                     THEN 1 ELSE 0 END AS played
            FROM read_csv_auto('{p_stats}', ignore_errors=true)
            WHERE gameType = 'Playoffs'
              AND gameDateTimeEst IS NOT NULL
        )
        SELECT
            season,
            player_id,
            ANY_VALUE(player) AS player,
            team,
            SUM(played) AS g,
            ROUND(SUM(mp), 1) AS mp,
            SUM(fg) AS fg,
            SUM(fga) AS fga,
            SUM(x3p) AS x3p,
            SUM(x3pa) AS x3pa,
            SUM(fg - x3p) AS x2p,
            SUM(fga - x3pa) AS x2pa,
            SUM(ft) AS ft,
            SUM(fta) AS fta,
            SUM(orb) AS orb,
            SUM(drb) AS drb,
            SUM(trb) AS trb,
            SUM(ast) AS ast,
            SUM(stl) AS stl,
            SUM(blk) AS blk,
            SUM(tov) AS tov,
            SUM(pf) AS pf,
            SUM(pts) AS pts,
            SUM(plus_minus) AS plus_minus
        FROM raw
        WHERE played = 1
        GROUP BY season, player_id, team
        ORDER BY season DESC, pts DESC
        """
    ).df()

    # 2. Agregación de equipos en Playoffs para estimar posesiones, USG%, TRB%, AST%...
    team_agg = duckdb.sql(
        f"""
        SELECT
            YEAR(CAST(gameDateTimeEst AS TIMESTAMP)) AS season,
            TRIM(COALESCE(teamCity, '') || ' ' || COALESCE(teamName, '')) AS team,
            COUNT(*) AS tm_g,
            SUM(COALESCE(TRY_CAST(numMinutes AS DOUBLE), 240.0)) AS tm_mp,
            SUM(COALESCE(TRY_CAST(fieldGoalsMade AS DOUBLE), 0.0)) AS tm_fg,
            SUM(COALESCE(TRY_CAST(fieldGoalsAttempted AS DOUBLE), 0.0)) AS tm_fga,
            SUM(COALESCE(TRY_CAST(freeThrowsAttempted AS DOUBLE), 0.0)) AS tm_fta,
            SUM(COALESCE(TRY_CAST(reboundsOffensive AS DOUBLE), 0.0)) AS tm_orb,
            SUM(COALESCE(TRY_CAST(reboundsDefensive AS DOUBLE), 0.0)) AS tm_drb,
            SUM(COALESCE(TRY_CAST(reboundsTotal AS DOUBLE), 0.0)) AS tm_trb,
            SUM(COALESCE(TRY_CAST(turnovers AS DOUBLE), 0.0)) AS tm_tov,
            SUM(COALESCE(TRY_CAST(teamScore AS DOUBLE), 0.0)) AS tm_pts,
            SUM(COALESCE(TRY_CAST(opponentScore AS DOUBLE), 0.0)) AS opp_pts
        FROM read_csv_auto('{t_stats}', ignore_errors=true)
        WHERE gameType = 'Playoffs'
          AND gameDateTimeEst IS NOT NULL
        GROUP BY season, team
        """
    ).df()

    # Fórmula estándar de posesiones de equipo: FGA + 0.44*FTA - ORB + TOV
    team_agg["tm_poss"] = (
        team_agg["tm_fga"] + 0.44 * team_agg["tm_fta"] - team_agg["tm_orb"] + team_agg["tm_tov"]
    ).clip(lower=1.0)
    # Si tm_mp viene a 0 o raro en años antiguos, estimar 240 * partidos
    team_agg["tm_mp"] = np.where(team_agg["tm_mp"] < team_agg["tm_g"] * 200, team_agg["tm_g"] * 240.0, team_agg["tm_mp"])

    df = player_agg.merge(team_agg, on=["season", "team"], how="left")

    # Porcentajes de tiro comunes
    def safe_div(a, b):
        return np.where(b > 0, a / b, np.nan)

    df["fg_percent"] = np.round(safe_div(df["fg"], df["fga"]), 3)
    df["x3p_percent"] = np.round(np.where(df["season"] >= 1980, safe_div(df["x3p"], df["x3pa"]), np.nan), 3)
    df["x2p_percent"] = np.round(safe_div(df["x2p"], df["x2pa"]), 3)
    df["e_fg_percent"] = np.round(safe_div(df["fg"] + 0.5 * df["x3p"], df["fga"]), 3)
    df["ft_percent"] = np.round(safe_div(df["ft"], df["fta"]), 3)

    # ---- TABLA 1: Playoffs_Player_Totals.csv (1947-2026) ----
    totals_cols = [
        "season", "player_id", "player", "team", "g", "mp",
        "fg", "fga", "fg_percent", "x3p", "x3pa", "x3p_percent",
        "x2p", "x2pa", "x2p_percent", "e_fg_percent",
        "ft", "fta", "ft_percent",
        "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "pts", "plus_minus",
    ]
    df_totals = df[totals_cols].copy()
    df_totals.to_csv(OUT_DIR / "Playoffs_Player_Totals.csv", index=False)
    df_totals.to_parquet(OUT_DIR / "Playoffs_Player_Totals.parquet", index=False)

    # ---- TABLA 2: Playoffs_Player_Per_Game.csv (1947-2026) ----
    stat_cols = ["mp", "fg", "fga", "x3p", "x3pa", "x2p", "x2pa", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "pts"]
    df_pg = df[["season", "player_id", "player", "team", "g"]].copy()
    for c in stat_cols:
        df_pg[f"{c}_per_game"] = np.round(safe_div(df[c], df["g"]), 2)
    for c in ["fg_percent", "x3p_percent", "x2p_percent", "e_fg_percent", "ft_percent"]:
        df_pg[c] = df[c]
    df_pg.to_csv(OUT_DIR / "Playoffs_Player_Per_Game.csv", index=False)
    df_pg.to_parquet(OUT_DIR / "Playoffs_Player_Per_Game.parquet", index=False)

    # ---- TABLA 3: Playoffs_Player_Per_36_Minutes.csv (1952-2026) ----
    df_m36 = df[(df["season"] >= 1952) & (df["mp"] > 0)].copy()
    df_p36 = df_m36[["season", "player_id", "player", "team", "g", "mp"]].copy()
    for c in [x for x in stat_cols if x != "mp"]:
        df_p36[f"{c}_per_36_min"] = np.round(36.0 * safe_div(df_m36[c], df_m36["mp"]), 2)
    for c in ["fg_percent", "x3p_percent", "x2p_percent", "e_fg_percent", "ft_percent"]:
        df_p36[c] = df_m36[c]
    df_p36.to_csv(OUT_DIR / "Playoffs_Player_Per_36_Minutes.csv", index=False)
    df_p36.to_parquet(OUT_DIR / "Playoffs_Player_Per_36_Minutes.parquet", index=False)

    # ---- TABLA 4: Playoffs_Player_Per_100_Poss.csv (1974-2026) ----
    df_m100 = df[(df["season"] >= 1974) & (df["mp"] > 0) & (df["tm_poss"] > 0)].copy()
    # Posesiones jugadas por el jugador = tm_poss * (mp / (tm_mp / 5))
    df_m100["player_poss"] = df_m100["tm_poss"] * (df_m100["mp"] / (df_m100["tm_mp"] / 5.0))
    df_p100 = df_m100[["season", "player_id", "player", "team", "g", "mp"]].copy()
    for c in [x for x in stat_cols if x != "mp"]:
        df_p100[f"{c}_per_100_poss"] = np.round(100.0 * safe_div(df_m100[c], df_m100["player_poss"]), 2)
    for c in ["fg_percent", "x3p_percent", "x2p_percent", "e_fg_percent", "ft_percent"]:
        df_p100[c] = df_m100[c]
    df_p100.to_csv(OUT_DIR / "Playoffs_Player_Per_100_Poss.csv", index=False)
    df_p100.to_parquet(OUT_DIR / "Playoffs_Player_Per_100_Poss.parquet", index=False)

    # ---- TABLA 5: Playoffs_Player_Advanced.csv (1947-2026 + enriquecido nba_api 1997-2026) ----
    adv = df[["season", "player_id", "player", "team", "g", "mp"]].copy()
    tsa = df["fga"] + 0.44 * df["fta"]
    adv["ts_percent"] = np.round(safe_div(df["pts"], 2.0 * tsa), 3)
    adv["e_fg_percent"] = df["e_fg_percent"]
    adv["x3p_ar"] = np.round(np.where(df["season"] >= 1980, safe_div(df["x3pa"], df["fga"]), np.nan), 3)
    adv["f_tr"] = np.round(safe_div(df["fta"], df["fga"]), 3)
    adv["tov_percent"] = np.round(np.where(df["season"] >= 1978, 100.0 * safe_div(df["tov"], tsa + df["tov"]), np.nan), 1)
    # USG% = 100 * ((FGA + 0.44*FTA + TOV) * (Tm_MP / 5)) / (MP * (Tm_FGA + 0.44*Tm_FTA + Tm_TOV))
    tm_usage_denom = df["tm_fga"] + 0.44 * df["tm_fta"] + df["tm_tov"]
    adv["usg_percent"] = np.round(
        np.where(
            (df["season"] >= 1978) & (df["mp"] > 0) & (tm_usage_denom > 0),
            100.0 * ((df["fga"] + 0.44 * df["fta"] + df["tov"]) * (df["tm_mp"] / 5.0)) / (df["mp"] * tm_usage_denom),
            np.nan,
        ),
        1,
    )
    # GameScore promedio de John Hollinger (disponible en todas las eras)
    gmsc_total = (
        df["pts"]
        + 0.4 * df["fg"]
        - 0.7 * df["fga"]
        - 0.4 * (df["fta"] - df["ft"])
        + 0.7 * df["orb"]
        + 0.3 * df["drb"]
        + df["stl"]
        + 0.7 * df["ast"]
        + 0.7 * df["blk"]
        - 0.4 * df["pf"]
        - df["tov"]
    )
    adv["game_score_per_game"] = np.round(safe_div(gmsc_total, df["g"]), 2)

    # Enriquecer con métricas avanzadas oficiales de nba_api (1997-2026: OFF_RATING, DEF_RATING, NET_RATING, PIE, PACE, AST_PCT, REB_PCT)
    nba_adv_path = BRONZE_DIR / "playoffs_nba_api" / "playoffs_players_advanced_1997_2026.parquet"
    if nba_adv_path.exists():
        nba_adv = pd.read_parquet(nba_adv_path)[
            [
                "SEASON_END_YEAR", "PLAYER_ID", "OFF_RATING", "DEF_RATING", "NET_RATING",
                "AST_PCT", "OREB_PCT", "DREB_PCT", "REB_PCT", "USG_PCT", "PIE", "PACE",
            ]
        ].rename(
            columns={
                "SEASON_END_YEAR": "season",
                "PLAYER_ID": "player_id",
                "OFF_RATING": "nba_off_rating",
                "DEF_RATING": "nba_def_rating",
                "NET_RATING": "nba_net_rating",
                "AST_PCT": "nba_ast_pct",
                "OREB_PCT": "nba_oreb_pct",
                "DREB_PCT": "nba_dreb_pct",
                "REB_PCT": "nba_reb_pct",
                "USG_PCT": "nba_usg_pct",
                "PIE": "nba_pie",
                "PACE": "nba_pace",
            }
        ).drop_duplicates(subset=["season", "player_id"])
        adv = adv.merge(nba_adv, on=["season", "player_id"], how="left")

    adv.to_csv(OUT_DIR / "Playoffs_Player_Advanced.csv", index=False)
    adv.to_parquet(OUT_DIR / "Playoffs_Player_Advanced.parquet", index=False)

    for fname, frame in [
        ("Playoffs_Player_Totals.csv", df_totals),
        ("Playoffs_Player_Per_Game.csv", df_pg),
        ("Playoffs_Player_Per_36_Minutes.csv", df_p36),
        ("Playoffs_Player_Per_100_Poss.csv", df_p100),
        ("Playoffs_Player_Advanced.csv", adv),
    ]:
        print(f"  OK {fname:<38} | {len(frame):>6,} filas | años: {int(frame['season'].min())} -> {int(frame['season'].max())}")


if __name__ == "__main__":
    sync_eoinamoore_to_bronze()
    build_playoffs_tables()
