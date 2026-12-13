"""Silver · clasificación final de temporada regular: conferencia, división, puestos y balance (1947-2026).

Fuente única: Basketball-Reference (`data/bronze/bbref/standings/`, `scrape_bbref.py --only standings`), con un
mismo criterio para todas las épocas.
- Hasta 1970 no había conferencias: la liga se dividía en "divisiones" (Eastern, Western y, en 1949-50, Central) que
  hacían su papel. `conference` es nula y `division` lleva ese grupo.
- `division_rank` = orden de BBRef dentro de la división, que ya aplica los desempates.
- `conference_rank` (1971+) y `league_rank` = puesto por % de victorias en la temporada regular, con los empates
  compartidos (1, 2, 2, 4…). **No es la cabeza de serie**: la cabeza de serie dependió de los campeones de división
  (2005: SEA, 3.º cabeza de serie con peor balance que DAL) y, desde 2021, del play-in. Para el cuadro, usar los
  emparejamientos reales de `playoff_series`.
- nba_api (`regular_season_standings_seeds_1997_2026.parquet`) no se usa: su `PlayoffRank` mezcla criterios (en 2021
  incluye el resultado del play-in: GSW 9.º con mejor balance que MEM; en 2005 ordena por balance). Revisión de Codex.
- La temporada en curso no está en la fuente: en Gold hereda la conferencia y la división de la anterior, nunca los
  puestos.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common.bronze import bbref

# Equipos que están en las páginas de BBRef pero no en Silver (ver docs/arquitectura_datos.md): 1955 Baltimore
# Bullets, que desapareció en noviembre de 1954 y cuyo balance anuló la liga.
EXCLUDED_TEAMS = {(1955, "BLB")}

COLUMNS = ["season", "team_abbr", "franchise_id", "conference", "division", "conference_rank", "division_rank",
           "league_rank", "w", "l", "win_pct"]


def competition_rank(win_pct: pd.Series, groups: list[pd.Series]) -> pd.Series:
    """1 + nº de equipos del grupo con mejor % de victorias (empates compartidos: 1, 2, 2, 4…)."""
    return win_pct.groupby(groups).rank(method="min", ascending=False).astype("Int64")


def build_team_standings(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT CAST(b.season AS INTEGER) AS season, b.team_abbr_link AS team_abbr, x.franchise_id,
               b.conference, b.division, CAST(b.division_order AS INTEGER) AS division_rank,
               CAST(b.wins AS INTEGER) AS w, CAST(b.losses AS INTEGER) AS l
        FROM {bbref("standings")} b
        LEFT JOIN xref_teams x ON x.season = CAST(b.season AS INTEGER) AND x.team_abbr = b.team_abbr_link
        """
    ).df()
    excluded = pd.Series([(int(s), t) in EXCLUDED_TEAMS for s, t in zip(df["season"], df["team_abbr"], strict=True)],
                         index=df.index)
    df = df[~excluded].copy()
    unmatched = df[df["franchise_id"].isna()]
    if not unmatched.empty:
        raise ValueError("equipos de la clasificación de BBRef sin cruce con xref_teams: "
                         f"{unmatched[['season', 'team_abbr']].values.tolist()[:5]}")
    df["win_pct"] = df["w"] / (df["w"] + df["l"])
    df["conference_rank"] = pd.Series(pd.NA, index=df.index, dtype="Int64")
    conf = df["conference"].notna()
    df.loc[conf, "conference_rank"] = competition_rank(df.loc[conf, "win_pct"],
                                                       [df.loc[conf, "season"], df.loc[conf, "conference"]])
    df["league_rank"] = competition_rank(df["win_pct"], [df["season"]])
    df["franchise_id"] = df["franchise_id"].astype("Int64")
    df["division_rank"] = df["division_rank"].astype("Int64")
    return df[COLUMNS].sort_values(["season", "league_rank", "team_abbr"]).reset_index(drop=True)
