"""Silver · estadísticas de equipo por temporada (regular y playoffs) en una única tabla con season_type.

- Regular: Sumitro Team Summaries + Team Totals + Opponent Totals (se descartan las filas 'League Average').
- Playoffs: agregadas desde silver.team_games (no hay tabla de equipo de playoffs completa 1947-2026 en Bronze;
  la de nba_api solo cubre 1997-2026). Los huecos y los robos/tapones se completan con la suma de los totales de
  jugador de BBRef (ver fill_from_player_totals).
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
               -- (que IND 1994 tenga un partido dudoso no debe borrar las estadísticas completas de su rival ATL).
               -- Un total completado con sus jugadores (filled_from_players) cuenta como hueco: así lo rellena BBRef,
               -- que manda, y no se suma a otro partido en el que la fuente no coincide con sus jugadores (LAL 1982:
               -- 13 triples intentados en vez de los 12 de BBRef). Un 0 sí se suma: no puede dar de más
               {', '.join(f"COUNT(*) FILTER (WHERE g.{c} = 0 OR NOT list_contains(g.filled_from_players, '{c}') AND g.{c} IS NOT NULL) = COUNT(*) AS _ok_{c}, "
                          f"COUNT(*) FILTER (WHERE o.{c} = 0 OR NOT list_contains(o.filled_from_players, '{c}') AND o.{c} IS NOT NULL) = COUNT(*) AS _ok_opp_{c}"
                          for c in BOX)}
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
    df = fill_from_player_totals(df, _player_playoff_totals(con))
    df["mov"] = (df["pts"] - df["opp_pts"]) / df["g"]
    df = _four_factors(df)
    df["poss"] = _possessions(df)
    df["off_rtg"] = 100 * df["pts"] / df["poss"]
    df["def_rtg"] = 100 * df["opp_pts"] / df["poss"]
    df["net_rtg"] = df["off_rtg"] - df["def_rtg"]
    df["pace"] = 48 * df["poss"] / (df["g"] * df["game_minutes"])
    return _finish(df, "playoffs")


# Totales de playoffs que se completan con la suma de los totales de jugador de BBRef (8ª revisión). Las pérdidas no:
# el total de equipo incluye pérdidas no atribuidas a ningún jugador, así que la suma de jugadores no es el dato real.
FILL_FROM_PLAYERS = [c for c in BOX if c not in ("tov", "pts")]
# Robos y tapones: BBRef manda aunque haya suma de partidos, porque los box de 1982-85 tienen ceros no registrados
PLAYERS_WIN = ["stl", "blk"]


def _player_playoff_totals(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Suma por equipo de los totales de jugador de BBRef en playoffs. Una columna solo vale si TODOS los jugadores del
    equipo tienen el dato (si no, la suma se quedaría corta). En playoffs no hay traspasos: una fila por jugador."""
    return con.execute(
        f"""
        SELECT season, team_abbr,
               {', '.join(f'CASE WHEN COUNT({c}) = COUNT(*) THEN SUM({c}) END AS {c}' for c in FILL_FROM_PLAYERS)}
        FROM silver_player_seasons
        WHERE season_type = 'playoffs' AND NOT (is_season_total AND n_teams > 1)
        GROUP BY ALL
        """
    ).df()


SHOOTING = ["fg", "fga", "fg3", "fg3a", "ft", "fta"]
REBOUNDS = ["orb", "drb", "trb"]
FILL_GROUPS = [SHOOTING, REBOUNDS, ["ast"], ["pf"], ["stl"], ["blk"]]


def group_is_consistent(df: pd.DataFrame, group: list[str]) -> pd.Series:
    """Las mismas invariantes que exige Gold (schemas.BOX_CONSISTENT): aciertos ≤ intentos, triples ≤ tiros de campo
    (anotados e intentados), puntos = 2·FG + 3P + FT y orb + drb = trb. Sin línea de triples (antes de 1980) un triple
    desconocido cuenta como 0. También la usa el relleno de los partidos de equipo (games.fill_from_players)."""
    def never(cond: pd.Series) -> pd.Series:   # con un dato desconocido la invariante no se puede incumplir
        return ~cond.fillna(False).astype(bool)

    ok = pd.Series(True, index=df.index)
    if group == SHOOTING:
        fg3 = df["fg3"].where(df["fg3"].notna() | (df["season"] >= 1980), 0)
        for made, att in (("fg", "fga"), ("fg3", "fg3a"), ("ft", "fta")):
            ok &= never(df[made] > df[att])
        ok &= never(df["fg3"] > df["fg"])
        ok &= never(df["fg3a"] > df["fga"])   # con fg desconocido, la regla de los tiros de 2 no lo ve
        ok &= never(df["fg"] - df["fg3"] > df["fga"] - df["fg3a"])
        ok &= never(2 * df["fg"] + fg3 + df["ft"] != df["pts"])
    elif group == REBOUNDS:
        ok &= never(df["orb"] + df["drb"] != df["trb"])
        ok &= never((df["orb"] > df["trb"]) | (df["drb"] > df["trb"]))
    return ok


def fill_from_player_totals(df: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Completa los totales de playoffs con la suma de los totales de jugador de BBRef (8ª revisión):

    - Robos y tapones: BBRef manda (ceros no registrados en los box de 1982-85: 1984, 191 robos en vez de 1.224).
    - Resto: solo donde la suma de partidos tiene huecos (box incompleto, 1947-1984). Cada grupo (tiro, rebotes) se
      toma ENTERO de BBRef para no mezclar fuentes en una fila, y solo si cuadra con el marcador (puntos de los
      partidos) y las invariantes; si no, se deja como estaba. Los valores ya completos no se tocan."""
    p = df[["season", "team_abbr"]].merge(players, on=["season", "team_abbr"], how="left")
    p.index = df.index
    for group in FILL_GROUPS:
        bbref = p[group].apply(pd.to_numeric, errors="coerce").astype("Float64")
        usable = bbref.notna()
        if group[0] in PLAYERS_WIN:
            take = usable[group[0]]
        else:
            # hay huecos en el grupo que BBRef puede rellenar (lo que BBRef no tiene, p. ej. orb/drb antes de 1974,
            # se queda como estaba)
            take = (df[group].isna() & usable).any(axis=1)
        candidate = df.copy()
        for c in group:
            candidate.loc[take & usable[c], c] = bbref.loc[take & usable[c], c]
        take &= group_is_consistent(candidate, group)
        df.loc[take, group] = candidate.loc[take, group]
    return df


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
