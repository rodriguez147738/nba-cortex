"""Errores de la fuente en las líneas de jugador de los box scores antiguos: se corrigen aquí, no en la API (T-54).

Eoin se equivoca de jugador (copia la línea de uno en otro que no jugó, o se la apunta a un compañero o al equipo rival),
trae marcas imposibles, guarda como 0 lo que en su día no se apuntó y se deja líneas. Nada se inventa: se quita lo que
sobra, se cambia de dueño o de valor o se añade lo que cuadra con otras cuentas (el equipo en ese partido y los totales
oficiales) y pasa a NULL lo que no se sabe. Los errores sueltos, uno a uno, en `data/reference/` (`load_corrections`,
`load_score_corrections` y `load_missing_lines`); los que siguen una regla, en las demás funciones.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import paths

CORRECTIONS_CSV = "box_score_corrections.csv"
SCORES_CSV = "game_score_corrections.csv"
MISSING_CSV = "box_score_missing_lines.csv"
FIXES = ("player", "team", "drop", "null", "set")
ALL_PLAYERS = "*"
PLAYER_SEASON = ["player_id", "season", "season_type", "team_abbr"]
MADE = ("pts", "fg", "ft")   # lo que la fuente copia: a una línea copiada le faltan casi siempre los minutos y el resto

# Hasta 1983 un equipo entero a 0 es un dato que no se apuntó. Desde 1984 hay partidos de verdad sin robos o sin tapones,
# y uno sin tiros libres (BOS, 0022301148)
WHOLE_TEAM_ZERO_IS_REAL_SINCE = 1984
UNRECORDED_IF_WHOLE_TEAM_ZERO = ("fga", "fta", "trb", "ast", "stl", "blk", "tov", "pf")
INCOMPLETE_LINE_ZEROS = (*UNRECORDED_IF_WHOLE_TEAM_ZERO, "fg3a")
THREE_POINT_LINE_SINCE = 1980
ATTEMPTED_MADE = {"fga": "fg", "fg3a": "fg3", "fta": "ft"}
# Desde 1997 hay jugada a jugada y quién jugó ya está comprobado (silver.player_game_evidence): un 0 en minutos son unos
# segundos en pista. Antes es que no se apuntaron (Kareem Abdul-Jabbar, 53 puntos en 0 minutos, 0027100532)
PLAY_BY_PLAY_SINCE = 1997
# El récord son 8 (Don Otten, 1949, cuando a su equipo no le quedaban jugadores); más es otro dato en la columna de faltas
MAX_FOULS = 8


def load_corrections() -> pd.DataFrame:
    """Errores sueltos comprobados con el marcador y con los totales oficiales de la temporada. Por partido y jugador
    (`*`: todos los del partido, solo con `null`), `fix` dice qué se hace y `value`, con qué:

    - `player`: la línea es de ese otro jugador, un compañero;
    - `team`: el jugador jugó con el equipo rival;
    - `drop`: no jugó;
    - `null`: esas columnas son falsas y su valor no se conoce;
    - `set` (`pts=18 fg=8 fta`): son falsas y su valor es el que cuadra con las canastas y tiros libres de todo el equipo
      en el partido y, casi siempre, con los totales oficiales del jugador (si no, lo dice `reason`); sin número, no se
      conoce."""
    df = pd.read_csv(paths.REFERENCE_DIR / CORRECTIONS_CSV, dtype=str, keep_default_na=False)
    if not set(df["fix"]) <= set(FIXES) or df.duplicated(["game_id", "player_id"]).any():
        raise ValueError(f"{CORRECTIONS_CSV}: arreglo desconocido o dos para el mismo jugador y partido")
    if ((df["player_id"] == ALL_PLAYERS) & (df["fix"] != "null")).any() or ((df["value"] == "") != (df["fix"] == "drop")).any():
        raise ValueError(f"{CORRECTIONS_CSV}: `{ALL_PLAYERS}` solo va con `null`, y `value` falta solo en `drop`")
    return df


def apply_corrections(df: pd.DataFrame, corrections: pd.DataFrame, persons: pd.DataFrame) -> pd.DataFrame:
    """Aplica los errores sueltos de `load_corrections`. `persons`: player_id y nba_person_id principal (player_xref).
    Una corrección cuya línea ya no está no hace nada: la fuente la habrá arreglado."""
    df = df.copy()
    by_line = corrections.set_index(["game_id", "player_id"])
    keys = pd.MultiIndex.from_frame(df[["game_id", "player_id"]])
    for fix in ("player", "team", "drop"):
        value = by_line.loc[by_line["fix"] == fix, "value"].reindex(keys)
        rows = value.notna().to_numpy()
        if fix == "team":   # si ya está en ese equipo (la fuente lo ha arreglado), no se le cambia otra vez
            rows = rows & (value.to_numpy() != df["team_abbr"].to_numpy())
        if not rows.any():
            continue
        value = value.to_numpy()[rows]
        if fix == "player":
            if unknown := set(value) - set(persons["player_id"]):
                raise ValueError(f"{CORRECTIONS_CSV}: jugadores que no están en player_xref: {sorted(unknown)}")
            person = persons.set_index("player_id")["nba_person_id"].loc[value].to_numpy()
            names = df.drop_duplicates("nba_person_id").set_index("nba_person_id")["player_name"]
            df.loc[rows, "player_name"] = names.loc[person].to_numpy()
            df.loc[rows, "nba_person_id"], df.loc[rows, "player_id"] = person, value
        elif fix == "team":
            rival = df.drop_duplicates(["game_id", "franchise_id"]).set_index(["game_id", "franchise_id"])["team_abbr"]
            if (rival.reindex(pd.MultiIndex.from_frame(df.loc[rows, ["game_id", "opp_franchise_id"]])).to_numpy() != value).any():
                raise ValueError(f"{CORRECTIONS_CSV}: `team` solo puede ser el rival de ese partido")
            df = swap_side(df, rows.nonzero()[0], value)
        else:
            df = df[~rows]
            keys = pd.MultiIndex.from_frame(df[["game_id", "player_id"]])
    for game, player, columns in corrections.loc[corrections["fix"].isin(["null", "set"]),
                                                 ["game_id", "player_id", "value"]].itertuples(index=False):
        rows = df["game_id"].eq(game) & (player == ALL_PLAYERS or df["player_id"].eq(player))
        for column in columns.split():
            name, _, number = column.partition("=")
            df.loc[rows, name] = int(number) if number else pd.NA
    return df.reset_index(drop=True)


def load_score_corrections() -> pd.DataFrame:
    """Marcadores que contradicen a la vez las canastas del equipo, la suma de sus cuartos y la de sus jugadores (de los
    cuartos no hay datos en 1951), y también sus totales oficiales: el Lakers-Hawks de los playoffs de 1969 (80 puntos de
    los Lakers en vez de 86) o los dos Lakers-Celtics de enero de 1964, uno con el marcador del otro."""
    df = pd.read_csv(paths.REFERENCE_DIR / SCORES_CSV, dtype={"game_id": str})
    if df["game_id"].duplicated().any():
        raise ValueError(f"{SCORES_CSV}: dos marcadores para el mismo partido")
    return df


def correct_scores(games: pd.DataFrame, scores: pd.DataFrame) -> pd.DataFrame:
    """Pone los marcadores de `load_score_corrections` y lo marca en `source`. Ninguno cambia el ganador."""
    games = games.copy()
    new = scores.set_index("game_id").reindex(games["game_id"])
    for side in ("home_pts", "away_pts"):
        games[side] = new[side].reset_index(drop=True).set_axis(games.index).fillna(games[side]).astype(int)
    games["home_win"] = games["home_pts"] > games["away_pts"]
    games["source"] = games["source"].mask(games["game_id"].isin(scores["game_id"]), "eoin+reference_fix")
    return games


def swap_side(df: pd.DataFrame, idx, team_abbr) -> pd.DataFrame:
    """Pasa al equipo rival las filas de las posiciones `idx`; `team_abbr`, la abreviatura del rival en cada una."""
    df = df.copy()
    own, opp = df["franchise_id"].iloc[idx].to_numpy(), df["opp_franchise_id"].iloc[idx].to_numpy()
    pos = {c: df.columns.get_loc(c) for c in ("franchise_id", "opp_franchise_id", "team_abbr", "is_home", "win")}
    df.iloc[idx, pos["franchise_id"]] = opp
    df.iloc[idx, pos["opp_franchise_id"]] = own
    df.iloc[idx, pos["team_abbr"]] = team_abbr
    for col in ("is_home", "win"):
        values = df[col].iloc[idx]
        df.iloc[idx, pos[col]] = (~values.to_numpy() if df[col].dtype == bool
                                  else values.map(lambda v: v if pd.isna(v) else not v).to_numpy())
    return df


def drop_copied_lines(df: pd.DataFrame, games: pd.DataFrame, bbref: pd.DataFrame) -> pd.DataFrame:
    """Quita las líneas de jugadores que no jugaron, casi siempre la de un compañero copiada: los 32 puntos de Magic
    Johnson, también en Clay Johnson, el 26 de noviembre de 1982 (0028200159). Hay casi 300, hasta 1984.

    La delatan dos cuentas independientes: los jugadores del equipo suman justo esos puntos más que el marcador, y al
    jugador le sobran esa temporada, sobre sus totales oficiales con ese equipo (0 si no tiene: Frank Radovich, BOS 1961),
    al menos los puntos, canastas y tiros libres de la línea. Además, le sobra algún partido o la línea es la de un
    compañero, sin minutos ni rebotes (la fuente casi nunca los copia) o idéntica en todo: en los años a los que les
    faltan partidos, el sobrante solo puede ser de otra fecha (Tom Meschery, 0026300102: 23 minutos y 3 rebotes). Si
    cumplen varias, sobra la que no tiene minutos; si no, la que no tiene rebotes; y si tampoco, la de a quien le sobran
    más puntos.

    `games`: silver.games (el marcador); `bbref`: silver.player_seasons. Desde 1997 no se toca nada: un equipo suma 4
    puntos de más (0029800661), pero el jugador que cumple las dos cuentas sale en el jugada a jugada."""
    con = duckdb.connect()
    con.register("pg", df[["game_id", "season", "season_type", "player_id", "franchise_id", "team_abbr", "minutes", "fga",
                           "fta", "trb", "ast", "pf", *MADE]].assign(_row=range(len(df))))
    con.register("games", games)
    con.register("bbref", bbref)
    drop = con.execute(
        f"""
        WITH score AS (SELECT game_id, home_franchise_id AS franchise_id, home_pts AS pts FROM games
                       UNION ALL SELECT game_id, away_franchise_id, away_pts FROM games),
        extra AS (SELECT game_id, franchise_id, SUM(pg.pts) - ANY_VALUE(score.pts) AS pts
                  FROM pg JOIN score USING (game_id, franchise_id) GROUP BY ALL HAVING SUM(pg.pts) > ANY_VALUE(score.pts)),
        own AS (SELECT player_id, season, season_type, team_abbr, COUNT(*) AS g,
                       {', '.join(f'SUM(COALESCE({c}, 0)) AS {c}' for c in MADE)}
                FROM pg WHERE player_id IS NOT NULL GROUP BY ALL),
        surplus AS (SELECT player_id, season, season_type, team_abbr,
                           {', '.join(f'own.{c} - COALESCE(b.{c}, 0) AS {c}' for c in ('g', *MADE))}
                    FROM own LEFT JOIN bbref b USING (player_id, season, season_type, team_abbr))
        SELECT _row FROM pg JOIN extra e USING (game_id, franchise_id)
        JOIN surplus s USING (player_id, season, season_type, team_abbr)
        WHERE pg.season < {PLAY_BY_PLAY_SINCE} AND pg.pts = e.pts
          AND s.pts >= pg.pts AND s.fg >= COALESCE(pg.fg, 0) AND s.ft >= COALESCE(pg.ft, 0)
          AND (s.g > 0 OR EXISTS (
              FROM pg AS mate WHERE mate.game_id = pg.game_id AND mate.franchise_id = pg.franchise_id AND mate._row <> pg._row
              AND (mate.pts, mate.fg, mate.ft) = (pg.pts, pg.fg, pg.ft) AND COALESCE(pg.minutes, 0) = 0
              AND (COALESCE(pg.trb, 0) = 0 OR (mate.fga, mate.fta, mate.trb, mate.ast, mate.pf)
                                              = (pg.fga, pg.fta, pg.trb, pg.ast, pg.pf))))
        QUALIFY ROW_NUMBER() OVER (PARTITION BY game_id, franchise_id ORDER BY COALESCE(pg.minutes, 0) > 0,
                                   COALESCE(pg.trb, 0) > 0, s.pts DESC, pg.player_id) = 1
        """
    ).df()["_row"]
    con.close()
    return df.drop(index=df.index[drop]).reset_index(drop=True)


def load_missing_lines() -> pd.DataFrame:
    """Líneas de jugadores que jugaron y no salen en la fuente (Isaac Austin en Utah, 1992 y 1993) o salen a cero. Cada
    una es el total de su equipo en ese partido menos lo de sus compañeros, y solo está si eso cuadra con lo que le falta
    al jugador en sus totales oficiales de la temporada: todas las columnas que cuadran, y las demás vacías. Si del equipo
    solo constan los puntos y los tiros, el resto sale de los totales oficiales (Cedric Maxwell, 0028400043)."""
    df = pd.read_csv(paths.REFERENCE_DIR / MISSING_CSV, dtype={"game_id": str})
    if df.duplicated(["game_id", "player_id"]).any():
        raise ValueError(f"{MISSING_CSV}: dos líneas del mismo jugador en un partido")
    return df


def add_missing_lines(df: pd.DataFrame, lines: pd.DataFrame, persons: pd.DataFrame) -> pd.DataFrame:
    """Añade las líneas de `load_missing_lines` a los partidos en los que el jugador no está (si está, la fuente ya la
    trae). La fecha, el rival y el resultado son los de sus compañeros. `persons`: como en `apply_corrections`."""
    lines = lines[~pd.MultiIndex.from_frame(lines[["game_id", "player_id"]])
                  .isin(pd.MultiIndex.from_frame(df[["game_id", "player_id"]]))]
    team_game = ["season", "season_type", "game_date", "game_id", "team_abbr", "franchise_id", "opp_franchise_id",
                 "is_home", "win"]
    names = df.drop_duplicates("nba_person_id")[["nba_person_id", "player_name"]]
    new = (lines.merge(df[df["game_id"].isin(lines["game_id"])][team_game].drop_duplicates(), on=["game_id", "team_abbr"])
           .merge(persons, on="player_id").merge(names, on="nba_person_id"))
    if len(new) != len(lines):
        raise ValueError(f"{MISSING_CSV}: hay partidos, equipos o jugadores que no se encuentran")
    if new.empty:
        return df
    df = pd.concat([df, new.reindex(columns=df.columns)], ignore_index=True)
    return df.assign(starter=df["starter"].astype("boolean"))   # quién fue titular tampoco se sabe


def bbref_team_sums_sql(columns) -> str:
    """Totales de temporada de BBRef de los jugadores de cada equipo (sin la fila TOT de los traspasados); NULL si a
    alguno le falta el dato. Requiere la vista `silver_player_seasons`."""
    return f"""
    SELECT season, season_type, team_abbr,
           {', '.join(f'CASE WHEN COUNT({c}) = COUNT(*) THEN SUM({c}) END AS {c}' for c in columns)}
    FROM silver_player_seasons
    WHERE season_type IN ('regular', 'playoffs') AND NOT (is_season_total AND n_teams > 1)
    GROUP BY ALL"""


def null_unrecorded_zeros(df: pd.DataFrame, bbref: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Un 0 en todos los jugadores de un equipo, antes de 1984, es un dato que no se apuntó: NULL (los robos de 1974 a
    1983 en un tercio de los partidos). Se conserva si los partidos del equipo suman al menos su total oficial de esa
    temporada (`bbref`, bbref_team_sums_sql) o, jugador a jugador, si los suyos suman justo el suyo (`players`, silver.player_seasons):
    entonces no falta nada y el 0 es real (Tiny Archibald, 0 tapones en los playoffs de 1981). Si falta algo, no se sabe en
    cuál de los partidos a 0, y alguno puede ser real, sobre todo sin tapones. Sin rebotes, tampoco se conocen los
    ofensivos ni los defensivos."""
    df = df.copy()
    team_game = [df["game_id"], df["franchise_id"]]
    team_season = [df[k] for k in ("season", "season_type", "team_abbr")]
    official = df[["season", "season_type", "team_abbr"]].merge(bbref, on=["season", "season_type", "team_abbr"], how="left")
    official.index = df.index
    old = df["season"] < WHOLE_TEAM_ZERO_IS_REAL_SINCE
    for col in UNRECORDED_IF_WHOLE_TEAM_ZERO:
        values = df[col].astype("Int64")
        whole_team_zero = values.groupby(team_game, dropna=False).transform("sum").eq(0)
        all_recorded = values.groupby(team_season, dropna=False).transform("sum").ge(official[col].astype("Int64")).fillna(False)
        rows = (old & whole_team_zero & ~all_recorded).astype(bool) & ~_all_recorded(df, col, players)
        df.loc[rows, ["trb", "orb", "drb"] if col == "trb" else col] = pd.NA
    return df


def null_unrecorded_minutes(df: pd.DataFrame) -> pd.Series:
    """Minutos sin apuntar -> NULL: los 0 de antes de 1997 y los de un equipo que los tiene todos a 0 (Baylor 1960, 64
    puntos con 0 minutos). Desde 1997 un 0 suelto son unos segundos en pista (Prosper, 53 s) y se conserva."""
    minutes = pd.to_numeric(df["minutes"], errors="coerce").astype(float)
    zero = minutes.fillna(0).eq(0)
    whole_team = zero.groupby([df["game_id"], df["franchise_id"]], dropna=False).transform("all").astype(bool)
    return minutes.mask(whole_team | (zero & (df["season"] < PLAY_BY_PLAY_SINCE)))


def recover_minutes(df: pd.DataFrame, team_minutes: pd.Series, bbref: pd.DataFrame) -> pd.Series:
    """Minutos de antes de 1997 que la fuente trae a 0 o no trae y se pueden demostrar: los del equipo en ese partido
    (`team_minutes`, por `game_id`: 240 y 25 más por prórroga) menos los de sus compañeros, si a nadie más le faltan o si
    ellos ya los suman todos (entonces son 0). Solo si con ellos los partidos del jugador suman justo sus minutos
    oficiales con ese equipo (`bbref`): los 60 partidos sin minutos de George Johnson en 1985, o los 0 de Anthony Jones en
    `0028800623`."""
    minutes, team = df["minutes"], [df["game_id"], df["franchise_id"]]
    total = df["game_id"].map(team_minutes).astype(float)
    known = minutes.groupby(team, dropna=False).transform("sum")
    alone = minutes.isna().groupby(team, dropna=False).transform("sum") == 1
    gap = (total - known).where((total >= 240) & ((total - 240) % 25 == 0) & (alone | (total == known)))
    filled = minutes.fillna(gap.where((df["season"] < PLAY_BY_PLAY_SINCE) & gap.between(0, total / 5)))
    of_player = filled.groupby([df[k] for k in PLAYER_SEASON], dropna=False)
    exact = of_player.transform("sum").eq(_official(df, bbref, "mp")) & (of_player.transform("count") == of_player.transform("size"))
    return minutes.where(minutes.notna() | ~exact.fillna(False).astype(bool), filled)


def null_zeros_in_incomplete_lines(df: pd.DataFrame, bbref: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    """Antes de 1997, una línea sin minutos en un equipo en el que los demás sí los tienen está a medias, y sus 0 no son
    fiables: NULL, salvo que en esa columna sus partidos sumen justo su total oficial con ese equipo (`bbref`), que los
    jugadores ya sumen el total del equipo en ese partido (`teams`, por `game_id` y `franchise_id`; ahí un 0 es que no
    consta) o, en los triples intentados, que no fallara ningún tiro ni anotara ninguno. Son sobre todo de 1985 (Eddie
    Johnson, en Kansas City: 35 puntos, 0 rebotes y 0 asistencias en `0028400126`)."""
    df = df.copy()
    team = df[["game_id", "franchise_id"]].merge(teams, on=["game_id", "franchise_id"], how="left").set_index(df.index)
    mates = df["minutes"].notna().groupby([df["game_id"], df["franchise_id"]], dropna=False).transform("sum")
    incomplete = (df["season"] < PLAY_BY_PLAY_SINCE) & df["minutes"].isna() & (mates >= 5)
    for col in INCOMPLETE_LINE_ZEROS:
        if col == "fg3a":   # el 0 es real sin línea de tres, y si todos sus tiros fueron canastas de dos
            only_twos = (df["fg3"].eq(0) & df["fga"].astype("Int64").eq(df["fg"])).fillna(False).astype(bool)
            incomplete = incomplete & (df["season"] >= THREE_POINT_LINE_SINCE) & ~only_twos
        total = df[col].astype("Int64").groupby([df["game_id"], df["franchise_id"]], dropna=False).transform("sum")
        confirmed = (team[col].gt(0) & total.eq(team[col].astype("Int64"))).fillna(False)
        rows = incomplete & df[col].eq(0).fillna(False) & ~_all_recorded(df, col, bbref) & ~confirmed
        df.loc[rows.astype(bool), ["trb", "orb", "drb"] if col == "trb" else col] = pd.NA
    return df


def _official(df: pd.DataFrame, bbref: pd.DataFrame, col: str) -> pd.Series:
    """El total oficial de la temporada del jugador de cada fila con ese equipo; NULL si no tiene."""
    return df[PLAYER_SEASON].merge(bbref[[*PLAYER_SEASON, col]], on=PLAYER_SEASON, how="left")[col].set_axis(df.index)


def _all_recorded(df: pd.DataFrame, col: str, bbref: pd.DataFrame) -> pd.Series:
    """Si los partidos del jugador suman justo su total oficial: no le falta nada, y sus 0 son reales. Si suman de más, hay
    otro error suyo que puede tapar lo que falta (Richie Guerin, 1960: 247 faltas de 242, y 4 partidos a 0 en los que no
    constan las de nadie). Si en algún partido no constan los intentos, cuentan al menos los anotados, siempre que los
    anotados también sumen justo los suyos (George Johnson, un triple de un intento en todo 1985)."""
    def adds_up(values: pd.Series, name: str) -> pd.Series:
        total = values.groupby([df[k] for k in PLAYER_SEASON], dropna=False).transform("sum")
        return total.eq(_official(df, bbref, name).astype("Int64")).fillna(False).astype(bool)

    known = df[col].astype("Int64")
    if col not in ATTEMPTED_MADE:
        return adds_up(known, col)
    made = df[ATTEMPTED_MADE[col]].astype("Int64")
    return adds_up(known, col) | (adds_up(known.fillna(made), col) & adds_up(made, ATTEMPTED_MADE[col]))


def null_impossible_fouls(df: pd.DataFrame) -> pd.DataFrame:
    """Más faltas de las que nadie ha hecho nunca -> NULL (Si Green, 20 en 7 minutos)."""
    return df.assign(pf=df["pf"].mask((df["pf"] > MAX_FOULS).fillna(False)))
