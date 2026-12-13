"""Silver · clasificación final de temporada regular: conferencia, división, puestos y balance (1947-2026).

Fuentes:
- 1947-1996: Basketball-Reference (`data/bronze/bbref/standings/`, `scrape_bbref.py --only standings`).
  - Hasta 1970 no había conferencias: la liga se dividía en "divisiones" (Eastern, Western y, en 1949-50, Central) que
    hacían su papel. `conference` es nula y `division` lleva ese grupo.
  - `division_rank` = orden de BBRef dentro del grupo, que ya aplica los desempates.
  - `conference_rank` (1971-1996) = puesto por % de victorias dentro de la conferencia, con los empates compartidos
    (1, 2, 2, 4…): BBRef no da la cabeza de serie oficial de esos años.
- 1997-2026: nba_api LeagueStandings (`regular_season_standings_seeds_1997_2026.parquet`).
  - `conference_rank` = PlayoffRank: el puesto al acabar la temporada regular. Es la cabeza de serie de los
    clasificados directos; en la época del play-in (2021+) los puestos 7-10 juegan el play-in y su cabeza de serie final
    sale de esos partidos. De 1997 a 2001 la fuente no deshace empates (1, 2, 2, 4…).
- `league_rank` (todas las temporadas) = puesto por % de victorias en toda la liga, empates compartidos. Es la
  variable comparable entre épocas.
- La temporada en curso no está en ninguna fuente: en Gold hereda la conferencia y la división de la anterior, nunca
  los puestos.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import paths
from src.common.bronze import bbref, sql_path

NBA_API_FILE = paths.NBA_API_PLAYOFFS / "regular_season_standings_seeds_1997_2026.parquet"
FIRST_NBA_API_SEASON = 1997
# Equipos que están en las páginas de BBRef pero no en Silver (ver docs/arquitectura_datos.md): 1955 Baltimore
# Bullets, que desapareció en noviembre de 1954 y cuyo balance anuló la liga.
EXCLUDED_TEAMS = {(1955, "BLB")}

COLUMNS = ["season", "team_abbr", "franchise_id", "conference", "division", "conference_rank", "division_rank",
           "league_rank", "w", "l", "win_pct", "source"]


def _competition_rank(win_pct: pd.Series, groups: list[pd.Series]) -> pd.Series:
    """1 + nº de equipos del grupo con mejor % de victorias (empates compartidos: 1, 2, 2, 4…)."""
    return win_pct.groupby(groups).rank(method="min", ascending=False).astype("Int64")


def _from_bbref(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT CAST(b.season AS INTEGER) AS season, b.team_abbr_link AS team_abbr, x.franchise_id,
               b.conference, b.division, CAST(b.division_order AS INTEGER) AS division_rank,
               CAST(b.wins AS INTEGER) AS w, CAST(b.losses AS INTEGER) AS l
        FROM {bbref("standings")} b
        LEFT JOIN xref_teams x ON x.season = CAST(b.season AS INTEGER) AND x.team_abbr = b.team_abbr_link
        WHERE CAST(b.season AS INTEGER) < ?
        """,
        [FIRST_NBA_API_SEASON],
    ).df()
    excluded = pd.Series([(int(s), t) in EXCLUDED_TEAMS for s, t in zip(df["season"], df["team_abbr"], strict=True)],
                         index=df.index)
    df = df[~excluded].copy()
    unmatched = df[df["franchise_id"].isna()]
    if not unmatched.empty:
        raise ValueError("equipos de la clasificación de BBRef sin cruce con xref_teams: "
                         f"{unmatched[['season', 'team_abbr']].values.tolist()[:5]}")
    df["win_pct"] = df["w"] / (df["w"] + df["l"])
    conf = df["conference"].notna()
    df["conference_rank"] = pd.Series(pd.NA, index=df.index, dtype="Int64")
    df.loc[conf, "conference_rank"] = _competition_rank(df.loc[conf, "win_pct"],
                                                        [df.loc[conf, "season"], df.loc[conf, "conference"]])
    df["source"] = "bbref"
    return df


def _from_nba_api(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT CAST(s.SEASON_END_YEAR AS INTEGER) AS season, x.team_abbr, s.TeamID AS nba_team_id,
               x.franchise_id, s.Conference AS conference, s.Division AS division,
               CAST(s.PlayoffRank AS INTEGER) AS conference_rank, CAST(s.DivisionRank AS INTEGER) AS division_rank,
               CAST(s.WINS AS INTEGER) AS w, CAST(s.LOSSES AS INTEGER) AS l
        FROM read_parquet({sql_path(NBA_API_FILE)}) s
        LEFT JOIN xref_teams x ON x.season = s.SEASON_END_YEAR AND x.franchise_id = s.TeamID
        """
    ).df()
    if df["team_abbr"].isna().any():
        missing = df.loc[df["team_abbr"].isna(), ["season", "nba_team_id"]].values.tolist()
        raise ValueError(f"equipos de nba_api sin cruce con xref_teams: {missing[:5]}")
    df["win_pct"] = df["w"] / (df["w"] + df["l"])
    df["source"] = "nba_api"
    return df.drop(columns="nba_team_id")


def build_team_standings(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = pd.concat([_from_bbref(con), _from_nba_api(con)], ignore_index=True)
    df["league_rank"] = _competition_rank(df["win_pct"], [df["season"]])
    df["franchise_id"] = df["franchise_id"].astype("Int64")
    for c in ("conference_rank", "division_rank"):
        df[c] = df[c].astype("Int64")
    return df[COLUMNS].sort_values(["season", "league_rank", "team_abbr"]).reset_index(drop=True)
