"""Silver · premios, quintetos, All-Star y draft (solo NBA/BAA).

Sumitro llega hasta 2025 en votaciones de premios y quintetos; la temporada 2026 sale de
Basketball-Reference (src/ingestion/scrape_bbref.py).
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze, paths
from src.common.text import normalize_name

BBREF_AWARD = {"nba mvp": "mvp", "nba roy": "roy", "dpoy": "dpoy", "smoy": "smoy", "mip": "mip", "clutch_poy": "clutch_poy"}
TEAM_NUMBER = {"1st": 1, "2nd": 2, "3rd": 3, "1T": 1, "2T": 2, "3T": 3}


def fill_missing_player_ids(con: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> pd.DataFrame:
    """Algunas filas de origen no traen player_id (p. ej. Bobby Jones, SMOY 1983): se busca por nombre
    normalizado entre los jugadores de esa temporada, solo si el resultado es único."""
    missing = df["player_id"].isna()
    if not missing.any():
        return df
    roster = con.execute(
        f"SELECT DISTINCT season, player_id, player FROM {bronze.sumitro('Player Totals')} WHERE lg IN ('NBA','BAA')"
    ).df()
    roster["norm"] = roster["player"].map(normalize_name)
    roster = roster.drop_duplicates(["season", "norm", "player_id"])
    roster = roster[~roster.duplicated(["season", "norm"], keep=False)].set_index(["season", "norm"])["player_id"]
    df = df.copy()
    df.loc[missing, "player_id"] = [
        roster.get((s, normalize_name(n))) for s, n in zip(df.loc[missing, "season"], df.loc[missing, "player_name"])
    ]
    return df


def build_award_votes(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    sumi = con.execute(
        f"""
        SELECT season, REGEXP_REPLACE(award, '^(nba|baa) ', '') AS award, player_id, player AS player_name, age,
               CAST("first" AS DOUBLE) AS first_place_votes, pts_won AS points_won, pts_max AS points_max,
               share AS award_share, winner
        FROM {bronze.sumitro('Player Award Shares')}
        WHERE award LIKE 'nba %' OR award LIKE 'baa %'
        """
    ).df()
    frames = [sumi]
    bb_files = sorted((paths.BBREF / "awards").glob("award_shares_*.csv"))
    if bb_files:
        bb = pd.concat([pd.read_csv(f) for f in bb_files], ignore_index=True)
        bb = bb[~bb["season"].isin(sumi["season"].unique())]
        bb = pd.DataFrame({
            "season": bb["season"], "award": bb["award"].map(BBREF_AWARD), "player_id": bb["player_id"],
            "player_name": bb["player"], "age": bb["age"], "first_place_votes": bb["votes_first"],
            "points_won": bb["points_won"], "points_max": bb["points_max"], "award_share": bb["award_share"],
            "winner": bb["rank"].astype(str).str.fullmatch(r"1T?"),
        })
        frames.append(bb)
    df = pd.concat(frames, ignore_index=True)
    df = fill_missing_player_ids(con, df)
    df["winner"] = df["winner"].astype(bool)
    for col in ("first_place_votes", "points_won", "points_max", "award_share", "age"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df.sort_values(["season", "award", "points_won"], ascending=[True, True, False]).reset_index(drop=True)


def season_from_label(labels: pd.Series) -> pd.Series:
    """'1968-69' -> 1969 (año de cierre; '1999-00' -> 2000). Falla con cualquier otra forma."""
    parts = labels.str.extract(r"^(\d{4})-(\d{2})$").astype("float64")
    season = parts[0] + 1
    bad = parts.isna().any(axis=1) | (season % 100 != parts[1])
    if bad.any():
        raise ValueError(f"Temporadas con un formato inesperado: {labels[bad].tolist()[:3]}")
    return season.astype("int64")


def build_finals_mvp(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """MVP de las Finales (BBRef, desde 1969): una fila por temporada. `team_abbr` es el equipo con el que jugó la
    final: el campeón, salvo Jerry West en 1969 (sus Lakers la perdieron con Boston). Se comprueba contra
    silver_champions: un equipo que no jugó la final de esa temporada es un error de la descarga y para el build."""
    file = paths.BBREF / "awards" / "finals_mvp.csv"
    if not file.exists():
        raise FileNotFoundError(f"Falta {file}: python -m src.ingestion.scrape_bbref --only finals_mvp")
    bb = pd.read_csv(file, dtype=str)
    bb = bb[bb["lg_id"] == "NBA"]
    df = pd.DataFrame({
        "season": season_from_label(bb["season"]), "player_id": bb["player_id"], "player_name": bb["player"],
        "team_abbr": bb["team_abbr_link"].fillna(bb["team_id"]),
    })
    finals = con.execute("SELECT season, champion_abbr, runner_up_abbr FROM silver_champions").df()
    checked = df.merge(finals, on="season", how="left")
    bad = checked[(checked["team_abbr"] != checked["champion_abbr"]) & (checked["team_abbr"] != checked["runner_up_abbr"])]
    if not bad.empty:
        raise ValueError("MVP de las Finales de un equipo que no jugó la final: "
                         + ", ".join(f"{r.season} {r.player_id} ({r.team_abbr})" for r in bad.itertuples()))
    return df.sort_values("season").reset_index(drop=True)


def build_all_league_teams(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    sumi = con.execute(
        f"""
        SELECT season, type AS selection_type, number_tm, player_id, player AS player_name, position
        FROM {bronze.sumitro('End of Season Teams')}
        WHERE lg IN ('NBA', 'BAA')
        """
    ).df()
    frames = [sumi]
    bb_files = sorted((paths.BBREF / "awards").glob("end_of_season_teams_*.csv"))
    if bb_files:
        bb = pd.concat([pd.read_csv(f) for f in bb_files], ignore_index=True)
        bb = bb[~bb["season"].isin(sumi["season"].unique())]
        number = bb["all_nba_team"].fillna(bb["all_defense_team"]).fillna(bb["all_rookie_team"])
        bb = pd.DataFrame({
            "season": bb["season"], "selection_type": bb["type"], "number_tm": number,
            "player_id": bb["player_id"], "player_name": bb["player"], "position": bb["pos"],
        })
        frames.append(bb[bb["number_tm"].isin(TEAM_NUMBER)])  # 'ORV' = otros votados, no seleccionados
    df = pd.concat(frames, ignore_index=True)
    df["team_number"] = df.pop("number_tm").map(TEAM_NUMBER).astype("int64")
    return df.sort_values(["season", "selection_type", "team_number", "player_id"]).reset_index(drop=True)


def all_star_dates_sql() -> str:
    """Día del All-Star de cada temporada: Wyatt hasta 2023, el calendario de 2024-25 y, desde 2026, los partidos de Eoin.
    Falta 2024, en la que ningún elegido cambió de equipo."""
    return f"""
        SELECT season, max(day) AS day FROM (
            SELECT CAST(substr(CAST(season_id AS VARCHAR), 2) AS BIGINT) + 1 AS season, CAST(game_date AS DATE) AS day
            FROM {bronze.wyatt('game')} WHERE season_type IN ('All Star', 'All-Star')
            UNION ALL
            SELECT 2025, CAST(substr(CAST(gameDateTimeEst AS VARCHAR), 1, 10) AS DATE)
            FROM {bronze.eoin('LeagueSchedule24_25')} WHERE gameLabel = 'All-Star Game'
            UNION ALL
            SELECT {bronze.season_sql('gameId')}, CAST(gameDateTimeEst AS DATE)
            FROM {bronze.eoin('Games')} WHERE gameType = 'All-Star Game'
        ) GROUP BY season"""


def build_all_star(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Elegidos para el All-Star. `team_abbr` es el equipo con el que estaba cada uno ese día. Un traspasado, el del último
    partido antes del All-Star que jugó o en el que consta como ausente (Gary Payton, 2003: SEA, y no MIL, adonde llegó
    después; Kevin Durant, 2023: PHO, con el que aún no había debutado por una lesión); si no constan sus partidos, el primero
    de la temporada si jugó con él más de los que ese equipo llevaba entonces (Fred Scolari, 1953). Quien no jugó esa
    temporada, el último que tuvo (Magic Johnson, 1992: LAL). Si no se puede saber el de alguno, para el build."""
    df = con.execute(
        f"""
        WITH stars AS (
            SELECT season, player_id, player AS player_name, team AS all_star_team, COALESCE(replaced, FALSE) AS replaced
            FROM {bronze.sumitro('All-Star Selections')} WHERE lg = 'NBA'
        ), dates AS ({all_star_dates_sql()}), stints AS (
            SELECT season, player_id, team_abbr, stint, g, count(*) OVER (PARTITION BY season, player_id) AS n_teams
            FROM silver_player_seasons WHERE season_type = 'regular' AND NOT (is_season_total AND n_teams > 1)
        ), only_team AS (SELECT season, player_id, team_abbr FROM stints WHERE n_teams = 1
        ), last_game AS (
            SELECT g.season, g.player_id, arg_max(g.team_abbr, g.game_date) AS team_abbr
            FROM (SELECT season, season_type, player_id, team_abbr, game_date FROM silver_player_games
                  UNION ALL SELECT season, season_type, player_id, team_abbr, game_date FROM silver_player_game_absences) g
            JOIN dates d ON d.season = g.season AND g.game_date < d.day
            WHERE g.season_type = 'regular' GROUP BY g.season, g.player_id
        ), first_team AS (
            SELECT s.season, s.player_id, s.team_abbr FROM stints s JOIN dates d ON d.season = s.season
            WHERE s.n_teams > 1 AND s.stint = 1
              AND s.g > (SELECT count(*) FROM silver_team_games t WHERE t.season = s.season AND t.team_abbr = s.team_abbr
                         AND t.season_type = 'regular' AND t.game_date < d.day)
        ), before AS (
            SELECT a.season, a.player_id, arg_max(s.team_abbr, s.season * 100 + s.stint) AS team_abbr
            FROM stars a JOIN stints s ON s.player_id = a.player_id AND s.season < a.season
            WHERE NOT EXISTS (SELECT 1 FROM stints x WHERE x.season = a.season AND x.player_id = a.player_id)
            GROUP BY a.season, a.player_id
        )
        SELECT a.season, a.player_id, a.player_name, a.all_star_team, a.replaced,
               COALESCE(o.team_abbr, l.team_abbr, f.team_abbr, b.team_abbr) AS team_abbr
        FROM stars a
        LEFT JOIN only_team o USING (season, player_id) LEFT JOIN last_game l USING (season, player_id)
        LEFT JOIN first_team f USING (season, player_id) LEFT JOIN before b USING (season, player_id)
        ORDER BY a.season, a.player_id
        """
    ).df()
    unknown = df[df["team_abbr"].isna()]
    if not unknown.empty:
        raise ValueError("All-Star sin equipo: " + ", ".join(f"{r.season} {r.player_id}" for r in unknown.itertuples()))
    return df


def build_draft_picks(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(
        f"""
        SELECT season, round, overall_pick, tm AS team_abbr, player_id, player AS player_name, college
        FROM {bronze.sumitro('Draft Pick History')}
        WHERE lg IN ('NBA', 'BAA')
        ORDER BY season, overall_pick
        """
    ).df()
