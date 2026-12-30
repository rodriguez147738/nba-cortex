"""Silver · estadísticas de jugador por temporada, en una única tabla con season_type.

- Temporada regular: Sumitro (Basketball-Reference), tablas Totals + Advanced + Per 100 Poss + Season Info.
- Playoffs: Basketball-Reference (src/ingestion/scrape_bbref.py), Totals + Advanced + Per Poss.
Ambas comparten IDs de BBRef y nombres de columna. Se descartan las tablas espejo derivadas
(playoffs_historical_1947_2026, nba_salaries/NBA Player Stats, nba_api per100) porque duplican esta información.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze
from src.common.numbers import to_number

TEXT_COLUMNS = ("season_type", "lg", "player_id", "player_name", "team_abbr", "pos", "is_season_total")
COUNTING = ["fg", "fga", "fg3", "fg3a", "fg2", "fg2a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "pts"]
SHOOTING_PCT = ["fg_pct", "fg3_pct", "fg2_pct", "efg_pct", "ft_pct"]
ADVANCED = [
    "per", "ts_pct", "fg3a_rate", "fta_rate", "orb_pct", "drb_pct", "trb_pct", "ast_pct", "stl_pct", "blk_pct",
    "tov_pct", "usg_pct", "ows", "dws", "ws", "ws_per_48", "obpm", "dbpm", "bpm", "vorp",
]
# porcentajes que BBRef publica en escala 0-100 y aquí se pasan a 0-1
PCT_0_100 = ["orb_pct", "drb_pct", "trb_pct", "ast_pct", "stl_pct", "blk_pct", "tov_pct", "usg_pct"]
PER100 = [f"{c}_per100" for c in COUNTING if c not in ("trb",)] + ["trb_per100", "off_rtg", "def_rtg"]
COLUMNS = [
    "season", "season_type", "lg", "player_id", "player_name", "team_abbr", "is_season_total", "n_teams", "stint",
    "age", "pos", "experience", "g", "gs", "mp", *COUNTING, "triple_doubles", *SHOOTING_PCT, *ADVANCED, *PER100,
]

SUMITRO_RENAME = {
    "x3p": "fg3", "x3pa": "fg3a", "x2p": "fg2", "x2pa": "fg2a",
    "fg_percent": "fg_pct", "x3p_percent": "fg3_pct", "x2p_percent": "fg2_pct", "e_fg_percent": "efg_pct",
    "ft_percent": "ft_pct", "ts_percent": "ts_pct", "x3p_ar": "fg3a_rate", "f_tr": "fta_rate",
    "orb_percent": "orb_pct", "drb_percent": "drb_pct", "trb_percent": "trb_pct", "ast_percent": "ast_pct",
    "stl_percent": "stl_pct", "blk_percent": "blk_pct", "tov_percent": "tov_pct", "usg_percent": "usg_pct",
    "ws_48": "ws_per_48", "o_rtg": "off_rtg", "d_rtg": "def_rtg", "trp_dbl": "triple_doubles",
}
BBREF_RENAME = {
    "player": "player_name", "team_id": "team_abbr", "efg_pct": "efg_pct",
    "fg3a_per_fga_pct": "fg3a_rate", "fta_per_fga_pct": "fta_rate", "ws_per_48": "ws_per_48",
}


def _per100_rename(col: str) -> str:
    """'x3p_per_100_poss' -> 'fg3_per100'; 'fg3_per_poss' -> 'fg3_per100'."""
    base = col.replace("_per_100_poss", "").replace("_per_poss", "")
    base = SUMITRO_RENAME.get(base, base)
    return f"{base}_per100"


def finalize(df: pd.DataFrame, season_type: str) -> pd.DataFrame:
    df = df.copy()
    df["season_type"] = season_type
    for col in PCT_0_100:
        df[col] = to_number(df[col]) / 100.0
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    numeric = [c for c in COLUMNS if c not in TEXT_COLUMNS]
    for col in numeric:
        df[col] = to_number(df[col])  # misma conversión que el control de sustitución de Bronze
    for col in ("season", "n_teams", "stint"):
        df[col] = df[col].astype("int64")
    counts = ("g", "gs", "age", "experience", *COUNTING, "triple_doubles")
    int_cols = ("season", "n_teams", "stint", *counts)
    for col in counts:
        df[col] = df[col].round().astype("Int64")
    for col in (c for c in numeric if c not in int_cols):
        df[col] = df[col].astype("float64")
    df["triple_doubles"] = df["triple_doubles"].mask(df["trb"].isna())  # sin rebotes (hasta 1950), la fuente pone 0
    df["is_season_total"] = df["is_season_total"].astype(bool)
    return df[COLUMNS]


def build_regular(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    # en el orden del fichero: de él sale `stint` (orden de los equipos de un traspasado)
    tot = bronze.in_file_order(con, f"SELECT * FROM {bronze.sumitro('Player Totals')} WHERE lg IN ('NBA','BAA')")
    adv = con.execute(f"SELECT * FROM {bronze.sumitro('Advanced')} WHERE lg IN ('NBA','BAA')").df()
    p100 = con.execute(f"SELECT * FROM {bronze.sumitro('Per 100 Poss')} WHERE lg IN ('NBA','BAA')").df()
    info = con.execute(f"SELECT season, lg, player_id, team, experience FROM {bronze.sumitro('Player Season Info')} WHERE lg IN ('NBA','BAA')").df()
    key = ["season", "lg", "player_id", "team"]
    adv = adv.drop(columns=["player", "age", "pos", "g", "gs", "mp"])
    p100 = p100[key + [c for c in p100.columns if c.endswith("_per_100_poss") or c in ("o_rtg", "d_rtg")]]
    # los ratings no son "por 100" en el nombre de origen: se renombran aparte (antes se perdían como o_rtg_per100)
    p100 = p100.rename(columns={c: _per100_rename(c) for c in p100.columns if c.endswith("_per_100_poss")})
    p100 = p100.rename(columns={"o_rtg": "off_rtg", "d_rtg": "def_rtg"})
    # merge izquierdo: conserva el orden de las filas de Totals, del que sale `stint`
    df = tot.merge(adv, on=key, how="left").merge(p100, on=key, how="left").merge(info, on=key, how="left")
    df = df.rename(columns={**SUMITRO_RENAME, "player": "player_name"})
    return finalize(mark_season_totals(df), "regular")


def mark_season_totals(df: pd.DataFrame) -> pd.DataFrame:
    """Fila total y orden de los equipos de cada jugador y temporada (`df` en el orden de filas de BBRef).

    Sumitro usa 'TOT' (antiguo) o '2TM'/'3TM'... (nuevo) para la fila total de un traspasado. Después vienen sus
    equipos, una fila por equipo, en orden cronológico (Scolari 1951: WSC y luego SYR): `stint` guarda ese orden de
    filas (1, 2…) y vale 0 en la fila total. Si volvió a un equipo, BBRef junta sus etapas en una sola fila (Pepe
    Sánchez 2001 jugó en PHI, ATL y otra vez PHI; BBRef: ATL, PHI). Es la única fuente del orden que cubre 1947-1960,
    donde faltan box scores de jugador.
    """
    df = df.copy()
    multi = df["team"].eq("TOT") | df["team"].str.fullmatch(r"\dTM")
    df["team_abbr"] = df["team"].where(~multi, "TOT")
    by_player = [df["season"], df["player_id"]]
    rows_per_player = df.groupby(by_player)["team"].transform("size")
    df["is_season_total"] = multi | (rows_per_player == 1)
    df["n_teams"] = df.groupby(by_player)["team"].transform(lambda s: max(1, len(s) - 1) if len(s) > 1 else 1)
    df.loc[~df["is_season_total"], "n_teams"] = 1
    df["stint"] = (~multi).astype("int64").groupby(by_player).cumsum().where(~multi, 0)
    return df


def build_playoffs(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    tot = con.execute(f"SELECT * FROM {bronze.bbref('playoffs_totals')}").df()
    adv = con.execute(f"SELECT * FROM {bronze.bbref('playoffs_advanced')}").df()
    pp = con.execute(f"SELECT * FROM {bronze.bbref('playoffs_per_poss')}").df()
    key = ["season", "player_id", "team_id"]
    for frame in (tot, adv, pp):
        frame.dropna(subset=["player_id"], inplace=True)
        frame.drop(columns=[c for c in ("ranker", "DUMMY", "team_abbr_link") if c in frame.columns], inplace=True)
    adv = adv.drop(columns=[c for c in ("player", "pos", "age", "g", "gs", "mp") if c in adv.columns])
    pp = pp[key + [c for c in pp.columns if c.endswith("_per_poss") or c in ("off_rtg", "def_rtg")]]
    pp = pp.rename(columns={c: _per100_rename(c) for c in pp.columns if c.endswith("_per_poss")})
    df = tot.merge(adv, on=key, how="left").merge(pp, on=key, how="left")
    df = df.rename(columns=BBREF_RENAME)
    df["player_name"] = df["player_name"].str.replace("*", "", regex=False)  # BBRef marca con * al Hall of Fame
    lg = df["season"].map(lambda s: "BAA" if s <= 1949 else "NBA")
    df["lg"] = lg
    df["is_season_total"] = True  # en playoffs no hay traspasos: una fila por jugador
    df["n_teams"] = 1
    df["stint"] = 1
    return finalize(df, "playoffs")


def build_player_seasons(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return pd.concat([build_regular(con), build_playoffs(con)], ignore_index=True)


def build_player_season_shooting(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Distribución de tiro por distancia (temporada regular, 1997+; antes BBRef no la publica)."""
    df = con.execute(f"SELECT * FROM {bronze.sumitro('Player Shooting')} WHERE lg IN ('NBA','BAA')").df()
    return _rs_detail(df)


def build_player_season_pbp(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Reparto de minutos por posición e impacto on/off (temporada regular, 1997+)."""
    df = con.execute(f"SELECT * FROM {bronze.sumitro('Player Play By Play')} WHERE lg IN ('NBA','BAA')").df()
    for col in ("pg_percent", "sg_percent", "sf_percent", "pf_percent", "c_percent"):
        df[col] = df[col] / 100.0
    return _rs_detail(df)


def _rs_detail(df: pd.DataFrame) -> pd.DataFrame:
    multi = df["team"].eq("TOT") | df["team"].str.fullmatch(r"\dTM")
    df = df.assign(team_abbr=df["team"].where(~multi, "TOT"), player_name=df["player"])
    df = df.drop(columns=["team", "player", "age", "pos", "g", "gs", "mp"])
    df = df.rename(columns={c: c.replace("_percent", "_pct") for c in df.columns})
    lead = ["season", "lg", "player_id", "player_name", "team_abbr"]
    return df[lead + [c for c in df.columns if c not in lead]].reset_index(drop=True)
