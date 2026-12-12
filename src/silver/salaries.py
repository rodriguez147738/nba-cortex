"""Silver · salarios de jugadores y nóminas de equipo (1991-2026).

- 1991-2022: dataset de Kaggle 'loganlauton' (seasonStartYear 1990-2021; solo nombre de jugador, sin equipo).
- 2023-2026: Basketball-Reference, tabla de salarios de cada plantilla (con ID BBRef y equipo).
El nombre del dataset antiguo se cruza con el ID BBRef usando los jugadores que jugaron esa temporada.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze, paths
from src.common.text import normalize_name

# Nombres de ciudad del dataset de nóminas -> abreviatura BBRef según temporada
PAYROLL_CITY_FIXES = {"LA Lakers": "Los Angeles Lakers", "LA Clippers": "Los Angeles Clippers"}


def _money(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(r"[$,\s]", "", regex=True), errors="coerce")


def build_player_salaries(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    old = con.execute(
        f"SELECT playerName AS player_name, seasonStartYear + 1 AS season, salary, inflationAdjSalary "
        f"FROM {bronze.salaries('NBA Salaries(1990-2023)')}"
    ).df()
    # la temporada 2021-22 viene duplicada en origen (igual que en las nóminas). En el resto de temporadas no hay
    # filas idénticas, así que quitar duplicados exactos no borra contratos legítimos.
    old = old.drop_duplicates()
    old["salary"] = _money(old["salary"])
    old["salary_infl_adj"] = _money(old.pop("inflationAdjSalary"))
    # cruce nombre -> player_id con los jugadores de esa temporada regular (sin ambigüedad)
    roster = con.execute(
        "SELECT DISTINCT season, player_id, player_name FROM silver_player_seasons WHERE season_type = 'regular'"
    ).df()
    roster["norm"] = roster["player_name"].map(normalize_name)
    roster = roster.drop_duplicates(["season", "norm", "player_id"])
    roster = roster[~roster.duplicated(["season", "norm"], keep=False)]
    old["norm"] = old["player_name"].map(normalize_name)
    old = old.merge(roster[["season", "norm", "player_id"]], on=["season", "norm"], how="left")
    old["team_abbr"] = pd.NA
    old["source"] = "kaggle_loganlauton"

    frames = [old]
    files = sorted((paths.BBREF / "salaries").glob("*.csv"))
    if files:
        new = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
        new = pd.DataFrame({
            "player_name": new["player"], "season": new["season"], "salary": _money(new["salary"]),
            "salary_infl_adj": pd.NA, "player_id": new["player_id"], "team_abbr": new["team"], "source": "bbref",
        })
        frames.append(new[~new["season"].isin(old["season"].unique())])
    df = pd.concat(frames, ignore_index=True).drop(columns=["norm"], errors="ignore")
    df = df.dropna(subset=["salary"])
    df["salary"] = df["salary"].astype("int64")
    df["salary_infl_adj"] = pd.to_numeric(df["salary_infl_adj"], errors="coerce").astype("Int64")
    return df[["season", "player_id", "player_name", "team_abbr", "salary", "salary_infl_adj", "source"]] \
        .sort_values(["season", "salary"], ascending=[True, False]).reset_index(drop=True)


def build_team_payrolls(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    old = con.execute(
        f"SELECT team AS city, seasonStartYear + 1 AS season, payroll, inflationAdjPayroll "
        f"FROM {bronze.salaries('NBA Payroll(1990-2023)')}"
    ).df()
    old = old.drop_duplicates(["city", "season"])  # la temporada 2021-22 viene duplicada en origen
    old["payroll"] = _money(old["payroll"])
    old["payroll_infl_adj"] = _money(old.pop("inflationAdjPayroll"))
    # El dataset usa la ciudad ACTUAL de la franquicia también para su historia (Brooklyn = New Jersey Nets en 1991):
    # ciudad -> franquicia por su nombre actual -> abreviatura de esa franquicia en cada temporada.
    teams = con.execute("SELECT season, team_abbr, team_name, franchise_id FROM xref_teams").df()
    # solo franquicias activas en la era de salarios (evita Chicago Stags, Toronto Huskies, Denver 1950...)
    active = teams.groupby("franchise_id")["season"].max().ge(1991)
    current = teams[teams["franchise_id"].isin(active[active].index)].sort_values("season").groupby("franchise_id")["team_name"].last()

    def franchise(city: str) -> int | None:
        target = PAYROLL_CITY_FIXES.get(city, city)
        cands = current[current.str.startswith(target)]
        return int(cands.index[0]) if len(cands) == 1 else None

    old["franchise_id"] = old["city"].map(franchise)
    old = old.merge(teams[["season", "franchise_id", "team_abbr"]], on=["season", "franchise_id"], how="left")
    old = old.drop(columns=["franchise_id"])
    old["source"] = "kaggle_loganlauton"
    frames = [old.drop(columns=["city"])]
    files = sorted((paths.BBREF / "salaries").glob("*.csv"))
    if files:
        new = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
        new["salary"] = _money(new["salary"])
        new = new.groupby(["season", "team"], as_index=False)["salary"].sum() \
            .rename(columns={"team": "team_abbr", "salary": "payroll"})
        new["payroll_infl_adj"] = pd.NA
        new["source"] = "bbref"
        frames.append(new[~new["season"].isin(old["season"].unique())])
    df = pd.concat(frames, ignore_index=True)
    df["payroll"] = df["payroll"].astype("int64")
    df["payroll_infl_adj"] = pd.to_numeric(df["payroll_infl_adj"], errors="coerce").astype("Int64")
    return df[["season", "team_abbr", "payroll", "payroll_infl_adj", "source"]].sort_values(["season", "team_abbr"]).reset_index(drop=True)
