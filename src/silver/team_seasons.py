"""Silver · estadísticas de equipo por temporada (regular y playoffs) en una única tabla con season_type.

- Regular: Sumitro Team Summaries + Team Totals + Opponent Totals (se descartan las filas 'League Average').
- Playoffs: agregadas desde silver.team_games (no hay tabla de equipo de playoffs completa 1947-2026 en Bronze;
  la de nba_api solo cubre 1997-2026).
Ratings por 100 posesiones con la fórmula de Basketball-Reference; requieren TOV y ORB, disponibles desde 1974.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze

BOX = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "pts"]
COLUMNS = [
    "season", "season_type", "lg", "team_abbr", "team_name", "franchise_id", "g", "w", "l", "win_pct",
    "mov", "srs", "off_rtg", "def_rtg", "net_rtg", "pace", "poss", "ts_pct", "efg_pct", "tov_pct", "orb_pct",
    "ft_per_fga", "opp_efg_pct", "opp_tov_pct", "drb_pct", "opp_ft_per_fga", "fg3a_rate", "fta_rate",
    "avg_age", "attendance", "game_minutes", *BOX, *[f"opp_{c}" for c in BOX],
]


def _possessions(df: pd.DataFrame) -> pd.Series:
    """Posesiones (BBRef): 0.5 * (equipo + rival), cada lado = FGA + 0.4·FTA − 1.07·ORB%·(FGA−FG) + TOV."""
    def side(p: str, o: str) -> pd.Series:
        orb_rate = df[f"{p}orb"] / (df[f"{p}orb"] + df[f"{o}drb"])
        return df[f"{p}fga"] + 0.4 * df[f"{p}fta"] - 1.07 * orb_rate * (df[f"{p}fga"] - df[f"{p}fg"]) + df[f"{p}tov"]
    return 0.5 * (side("", "opp_") + side("opp_", ""))


def _four_factors(df: pd.DataFrame) -> pd.DataFrame:
    df["efg_pct"] = (df["fg"] + 0.5 * df["fg3"]) / df["fga"]
    df["opp_efg_pct"] = (df["opp_fg"] + 0.5 * df["opp_fg3"]) / df["opp_fga"]
    df["tov_pct"] = df["tov"] / (df["fga"] + 0.44 * df["fta"] + df["tov"])
    df["opp_tov_pct"] = df["opp_tov"] / (df["opp_fga"] + 0.44 * df["opp_fta"] + df["opp_tov"])
    df["orb_pct"] = df["orb"] / (df["orb"] + df["opp_drb"])
    df["drb_pct"] = df["drb"] / (df["drb"] + df["opp_orb"])
    df["ft_per_fga"] = df["ft"] / df["fga"]
    df["opp_ft_per_fga"] = df["opp_ft"] / df["opp_fga"]
    df["ts_pct"] = df["pts"] / (2 * (df["fga"] + 0.44 * df["fta"]))
    df["fg3a_rate"] = df["fg3a"] / df["fga"]
    df["fta_rate"] = df["fta"] / df["fga"]
    return df


def build_regular(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT s.season, s.lg, s.abbreviation AS team_abbr, REPLACE(s.team, '*', '') AS team_name,
               x.franchise_id, t.g, s.w, s.l, s.mov, s.srs, s.o_rtg AS off_rtg, s.d_rtg AS def_rtg,
               s.n_rtg AS net_rtg, s.pace, s.ts_percent AS ts_pct, s.e_fg_percent AS efg_pct,
               s.tov_percent / 100 AS tov_pct, s.orb_percent / 100 AS orb_pct, s.ft_fga AS ft_per_fga,
               s.opp_e_fg_percent AS opp_efg_pct, s.opp_tov_percent / 100 AS opp_tov_pct,
               s.drb_percent / 100 AS drb_pct, s.opp_ft_fga AS opp_ft_per_fga, s.x3p_ar AS fg3a_rate,
               s.f_tr AS fta_rate, s.age AS avg_age, s.attend AS attendance,
               t.fg, t.fga, t.x3p AS fg3, t.x3pa AS fg3a, t.ft, t.fta, t.orb, t.drb, t.trb, t.ast, t.stl, t.blk,
               t.tov, t.pf, t.pts,
               o.opp_fg, o.opp_fga, o.opp_x3p AS opp_fg3, o.opp_x3pa AS opp_fg3a, o.opp_ft, o.opp_fta, o.opp_orb,
               o.opp_drb, o.opp_trb, o.opp_ast, o.opp_stl, o.opp_blk, o.opp_tov, o.opp_pf, o.opp_pts,
               t.mp / 5.0 / NULLIF(t.g, 0) AS game_minutes
        FROM {bronze.sumitro('Team Summaries')} s
        JOIN {bronze.sumitro('Team Totals')} t USING (season, lg, abbreviation)
        JOIN {bronze.sumitro('Opponent Totals')} o USING (season, lg, abbreviation)
        LEFT JOIN xref_teams x ON x.season = s.season AND x.team_abbr = s.abbreviation
        WHERE s.lg IN ('NBA', 'BAA') AND s.team <> 'League Average'
          -- 1955 Baltimore Bullets: desaparecieron en noviembre de 1954 y la liga anuló su balance
          AND s.w IS NOT NULL
        """
    ).df()
    df["poss"] = _possessions(df)
    return _finish(df, "regular")


def build_playoffs(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT g.season, x.lg, g.team_abbr, x.team_name, g.franchise_id,
               COUNT(*) AS g, SUM(CASE WHEN g.win THEN 1 ELSE 0 END) AS w, SUM(CASE WHEN g.win THEN 0 ELSE 1 END) AS l,
               AVG(g.game_minutes) AS game_minutes,
               {', '.join(f'SUM(g.{c}) AS {c}' for c in BOX)},
               {', '.join(f'SUM(o.{c}) AS opp_{c}' for c in BOX)},
               -- un box score incompleto invalida la suma de esa columna, por separado para el equipo y el rival
               -- (que IND 1994 tenga un partido dudoso no debe borrar las estadísticas completas de su rival ATL)
               {', '.join(f'COUNT(g.{c}) = COUNT(*) AS _ok_{c}, COUNT(o.{c}) = COUNT(*) AS _ok_opp_{c}' for c in BOX)}
        FROM silver_team_games g
        JOIN silver_team_games o ON o.game_id = g.game_id AND o.franchise_id = g.opp_franchise_id
        LEFT JOIN xref_teams x ON x.season = g.season AND x.franchise_id = g.franchise_id
        WHERE g.season_type = 'playoffs'
        GROUP BY ALL
        """
    ).df()
    for c in BOX:
        df.loc[~df[f"_ok_{c}"].astype(bool), c] = pd.NA
        df.loc[~df[f"_ok_opp_{c}"].astype(bool), f"opp_{c}"] = pd.NA
    df = df.drop(columns=[c for c in df.columns if c.startswith("_ok_")])
    df[BOX + [f"opp_{c}" for c in BOX]] = df[BOX + [f"opp_{c}" for c in BOX]].astype("Float64")
    df["mov"] = (df["pts"] - df["opp_pts"]) / df["g"]
    df = _four_factors(df)
    df["poss"] = _possessions(df)
    df["off_rtg"] = 100 * df["pts"] / df["poss"]
    df["def_rtg"] = 100 * df["opp_pts"] / df["poss"]
    df["net_rtg"] = df["off_rtg"] - df["def_rtg"]
    df["pace"] = 48 * df["poss"] / (df["g"] * df["game_minutes"])
    return _finish(df, "playoffs")


def _finish(df: pd.DataFrame, season_type: str) -> pd.DataFrame:
    df["season_type"] = season_type
    df["win_pct"] = df["w"] / (df["w"] + df["l"])
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    df = df[COLUMNS].copy()
    float_cols = [c for c in COLUMNS if c not in ("season", "season_type", "lg", "team_abbr", "team_name", "franchise_id", "g", "w", "l")]
    df[float_cols] = df[float_cols].apply(pd.to_numeric, errors="coerce").astype("float64")
    for col in ("g", "w", "l"):
        df[col] = pd.to_numeric(df[col]).astype("Int64")
    df["franchise_id"] = df["franchise_id"].astype("Int64")
    return df


def build_team_seasons(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return pd.concat([build_regular(con), build_playoffs(con)], ignore_index=True)
