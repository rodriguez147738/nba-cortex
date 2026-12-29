"""Silver · partidos (temporada regular, playoffs y play-in) a nivel partido, equipo-partido y jugador-partido.

Fuente principal: Eoin Moore (1946-2026, la más completa y actual). Para los partidos que Eoin no tiene
(huecos en temporada regular 1947-1954 y playoffs 1947-1953) se completa con Wyatt Walsh (nba.sqlite).
Se deduplica por el ID oficial de partido NBA. Temporada y tipo salen del ID (no de la fecha), lo que
resuelve la burbuja de 2020 y excluye pretemporada, All-Star y la final de la NBA Cup.

Reglas de limpieza (ver docs/arquitectura_datos.md):
- Marcador: el de Eoin, salvo que sea un empate o que Wyatt y la suma de puntos de los jugadores coincidan
  entre sí y no con Eoin (corroboración independiente); entonces se usa Wyatt.
- Victoria, localía y rival de equipos y jugadores se derivan siempre del partido consolidado.
- Valores imposibles (más aciertos que intentos, rebotes que no suman) pasan a NULL: son datos no registrados.
- Equipo-partido: los totales que la fuente no trae, o que sus jugadores contradicen, se completan con la suma
  comprobada de sus jugadores (`fill_from_players`), el único sitio en que se toman valores de los jugadores.
- Jugador-partido: se quitan las filas que contradicen los partidos por temporada de Basketball-Reference
  (`drop_contradicted_by_bbref`) y se corrigen los errores de jugador, las marcas imposibles y los ceros sin apuntar de
  los box scores antiguos (box_scores.py).
Requiere las vistas `xref_teams` (silver.team_seasons_xref), `silver_player_seasons` y, para jugador-partido,
`silver_player_game_evidence` y `xref_players`; equipo-partido, además, `silver_player_games`. `played_rows_ctes` (qué
filas son partidos jugados) la usan también el cruce de jugadores (players.py) y `game_player_sums` (esta, sin la
evidencia de participación: solo lo registrado en el box).
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from src.common import bronze, paths
from src.silver.box_scores import (
    INCOMPLETE_LINE_ZEROS,
    UNRECORDED_IF_WHOLE_TEAM_ZERO,
    WHOLE_TEAM_ZERO_IS_REAL_SINCE,
    add_missing_lines,
    apply_corrections,
    bbref_team_sums_sql,
    correct_scores,
    drop_copied_lines,
    load_corrections,
    load_missing_lines,
    load_score_corrections,
    null_impossible_fouls,
    null_unrecorded_minutes,
    null_unrecorded_zeros,
    null_zeros_in_incomplete_lines,
    recover_minutes,
    swap_side,
)
from src.silver.team_seasons import REBOUNDS, SHOOTING, group_is_consistent

TEAM_ABBR_JOIN = "LEFT JOIN xref_teams {a} ON {a}.season = {t}.season AND {a}.franchise_id = {t}.{col}"


def build_games(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    games = con.execute(
        f"""
        WITH e AS (
            SELECT {bronze.gid('gameId')} AS game_id, {bronze.season_sql('gameId')} AS season,
                   {bronze.type_sql('gameId')} AS season_type, CAST(gameDateTimeEst AS DATE) AS game_date,
                   CAST(hometeamId AS BIGINT) AS home_franchise_id, CAST(awayteamId AS BIGINT) AS away_franchise_id,
                   CAST(homeScore AS INTEGER) AS home_pts, CAST(awayScore AS INTEGER) AS away_pts,
                   gameLabel AS game_label, TRY_CAST(seriesGameNumber AS INTEGER) AS series_game_number,
                   TRY_CAST(attendance AS INTEGER) AS attendance, 'eoin' AS source
            FROM {bronze.eoin('Games')}
        ), w AS (
            SELECT {bronze.gid('game_id')}, {bronze.season_sql('game_id')}, {bronze.type_sql('game_id')},
                   CAST(game_date AS DATE), CAST(team_id_home AS BIGINT), CAST(team_id_away AS BIGINT),
                   CAST(pts_home AS INTEGER), CAST(pts_away AS INTEGER), NULL, NULL, NULL, 'wyatt'
            FROM {bronze.wyatt('game')}
            WHERE {bronze.gid('game_id')} NOT IN (SELECT game_id FROM e)
        ), wfix AS (
            SELECT {bronze.gid('game_id')} AS game_id, CAST(team_id_home AS BIGINT) AS hf, CAST(team_id_away AS BIGINT) AS af,
                   CAST(pts_home AS INTEGER) AS hp, CAST(pts_away AS INTEGER) AS ap
            FROM {bronze.wyatt('game')}
            QUALIFY ROW_NUMBER() OVER (PARTITION BY {bronze.gid('game_id')}) = 1
        ), box AS (
            -- suma de puntos de los jugadores por lado (el equipo del jugador; si falta, su localía)
            SELECT b.game_id,
                   SUM(b.pts) FILTER (WHERE COALESCE(b.tid, CASE WHEN b.is_home THEN e.home_franchise_id ELSE e.away_franchise_id END)
                                      = e.home_franchise_id) AS box_home,
                   SUM(b.pts) FILTER (WHERE COALESCE(b.tid, CASE WHEN b.is_home THEN e.home_franchise_id ELSE e.away_franchise_id END)
                                      = e.away_franchise_id) AS box_away
            FROM (SELECT {bronze.gid('gameId')} AS game_id, CAST(playerteamId AS BIGINT) AS tid, home = 1 AS is_home,
                         CAST(points AS INTEGER) AS pts
                  FROM {bronze.eoin('PlayerStatistics')}) b
            JOIN e USING (game_id)
            GROUP BY b.game_id
        ), cand AS (
            SELECT e.*,
                   -- Wyatt orientado a la localía de Eoin (algunos partidos tienen local y visitante intercambiados)
                   CASE WHEN f.hf = e.away_franchise_id AND f.af = e.home_franchise_id THEN f.ap ELSE f.hp END AS w_home,
                   CASE WHEN f.hf = e.away_franchise_id AND f.af = e.home_franchise_id THEN f.hp ELSE f.ap END AS w_away,
                   x.box_home, x.box_away
            FROM e LEFT JOIN wfix f USING (game_id) LEFT JOIN box x USING (game_id)
        ), e_fixed AS (
            SELECT * EXCLUDE (w_home, w_away, box_home, box_away, use_w) REPLACE (
                       CASE WHEN use_w THEN w_home ELSE home_pts END AS home_pts,
                       CASE WHEN use_w THEN w_away ELSE away_pts END AS away_pts,
                       CASE WHEN use_w THEN 'eoin+wyatt_fix' ELSE source END AS source)
            FROM (
                SELECT *, w_home IS NOT NULL AND w_away IS NOT NULL AND w_home <> w_away AND (
                              home_pts = away_pts  -- empate: imposible en la NBA
                              OR ((home_pts <> w_home OR away_pts <> w_away) AND box_home = w_home AND box_away = w_away)
                          ) AS use_w
                FROM cand
            )
        ), u AS (SELECT * FROM e_fixed UNION ALL SELECT * FROM w)
        SELECT u.game_id, u.season, u.season_type, u.game_date,
               u.home_franchise_id, h.team_abbr AS home_team_abbr,
               u.away_franchise_id, a.team_abbr AS away_team_abbr,
               u.home_pts, u.away_pts, u.home_pts > u.away_pts AS home_win,
               u.game_label, u.series_game_number, u.attendance, u.source
        FROM u
        {TEAM_ABBR_JOIN.format(a='h', t='u', col='home_franchise_id')}
        {TEAM_ABBR_JOIN.format(a='a', t='u', col='away_franchise_id')}
        WHERE u.season_type IS NOT NULL AND u.home_pts IS NOT NULL
        ORDER BY u.game_date, u.game_id
        """
    ).df()
    return correct_scores(games, load_score_corrections())


_BOX = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]
_MADE_ATTEMPTED = [("fg", "fga"), ("fg3", "fg3a"), ("ft", "fta")]


def _wyatt_side(side: str, opp: str) -> str:
    """Wyatt guarda local y visitante en una fila ancha: esta consulta saca un lado en formato largo."""
    return f"""
        SELECT {bronze.gid('game_id')} AS game_id, CAST(team_id_{side} AS BIGINT) AS franchise_id,
               CAST(team_id_{opp} AS BIGINT) AS opp_franchise_id, {'TRUE' if side == 'home' else 'FALSE'} AS is_home,
               CAST(pts_{side} AS INTEGER) AS pts, CAST(pts_{opp} AS INTEGER) AS opp_pts,
               CAST("min" AS DOUBLE) AS team_minutes,
               fgm_{side} AS fg, fga_{side} AS fga, fg3m_{side} AS fg3, fg3a_{side} AS fg3a, ftm_{side} AS ft,
               fta_{side} AS fta, oreb_{side} AS orb, dreb_{side} AS drb, reb_{side} AS trb, ast_{side} AS ast,
               stl_{side} AS stl, blk_{side} AS blk, tov_{side} AS tov, pf_{side} AS pf, 'wyatt' AS source
        FROM {bronze.wyatt('game')}"""


def build_team_games(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        WITH e AS (
            SELECT {bronze.gid('gameId')} AS game_id, CAST(teamId AS BIGINT) AS franchise_id,
                   CAST(opponentTeamId AS BIGINT) AS opp_franchise_id, home = 1 AS is_home,
                   CAST(teamScore AS INTEGER) AS pts, CAST(opponentScore AS INTEGER) AS opp_pts,
                   CAST(numMinutes AS DOUBLE) AS team_minutes,
                   fieldGoalsMade AS fg, fieldGoalsAttempted AS fga, threePointersMade AS fg3,
                   threePointersAttempted AS fg3a, freeThrowsMade AS ft, freeThrowsAttempted AS fta,
                   reboundsOffensive AS orb, reboundsDefensive AS drb, reboundsTotal AS trb, assists AS ast,
                   steals AS stl, blocks AS blk, turnovers AS tov, foulsPersonal AS pf, 'eoin' AS source
            FROM {bronze.eoin('TeamStatistics')}
            WHERE teamId > 0  -- Eoin trae filas fantasma con teamId = 0
        ), w AS (
            {_wyatt_side('home', 'away')}
            UNION ALL
            {_wyatt_side('away', 'home')}
        ), u AS (
            SELECT * FROM e
            UNION ALL
            SELECT * FROM w WHERE game_id NOT IN (SELECT game_id FROM e)
        ), g AS (SELECT game_id, season, season_type, game_date, home_franchise_id, home_pts, away_pts FROM silver_games),
        pm AS (  -- sumas de los jugadores: respaldo para la duración y para decidir qué dato del equipo es erróneo
                 -- (los totales que se toman de los jugadores salen de silver.player_games: fill_from_players)
            SELECT {bronze.gid('gameId')} AS game_id, CAST(playerteamId AS BIGINT) AS franchise_id,
                   SUM(TRY_CAST(numMinutes AS DOUBLE)) AS player_minutes, SUM(threePointersAttempted) AS p_fg3a,
                   SUM(reboundsOffensive) AS p_orb, SUM(reboundsDefensive) AS p_drb
            FROM {bronze.eoin('PlayerStatistics')} GROUP BY ALL
        )
        -- el marcador y la victoria salen siempre de silver.games (ya corregido), no del box score de equipo
        SELECT u.game_id, g.season, g.season_type, g.game_date, u.franchise_id, t.team_abbr,
               u.opp_franchise_id, o.team_abbr AS opp_team_abbr, u.franchise_id = g.home_franchise_id AS is_home,
               CASE WHEN u.franchise_id = g.home_franchise_id THEN g.home_pts > g.away_pts ELSE g.away_pts > g.home_pts END AS win,
               CASE WHEN u.franchise_id = g.home_franchise_id THEN g.home_pts ELSE g.away_pts END AS pts,
               CASE WHEN u.franchise_id = g.home_franchise_id THEN g.away_pts ELSE g.home_pts END AS opp_pts,
               u.team_minutes, pm.player_minutes,
               {', '.join(f'CAST(u.{c} AS INTEGER) AS {c}' for c in _BOX)}, u.source,
               {', '.join(f'CAST(pm.{c} AS INTEGER) AS {c}' for c in _PLAYER_SUMS)}
        FROM u JOIN g USING (game_id)
        LEFT JOIN pm ON pm.game_id = u.game_id AND pm.franchise_id = u.franchise_id
        LEFT JOIN xref_teams t ON t.season = g.season AND t.franchise_id = u.franchise_id
        LEFT JOIN xref_teams o ON o.season = g.season AND o.franchise_id = u.opp_franchise_id
        ORDER BY g.game_date, u.game_id, u.is_home
        """
    ).df()
    df["game_minutes"] = resolve_game_minutes(df)
    df = null_unrecorded_team_zeros(reconcile_team_with_players(clean_box_zeros(df)))
    df = df.drop(columns=["team_minutes", "player_minutes", *_PLAYER_SUMS])
    cols = list(df.columns)
    cols.insert(cols.index("fg"), cols.pop(cols.index("game_minutes")))
    df = clean_impossible(clean_unrecorded_by_era(df[cols]))
    return complete_team_totals(df, game_player_sums(con), con.execute(PLAYER_SUMS_SQL).df(),
                                con.execute(BBREF_TEAM_SUMS_SQL).df())


def _snap_minutes(m: pd.Series, tolerance: float) -> pd.Series:
    """Ajusta a la duración reglamentaria 48 + 5·n (prórrogas); NULL si se aleja más de `tolerance`."""
    n = ((m - 48) / 5).round()
    snapped = 48 + 5 * n
    ok = (n >= 0) & ((m - snapped).abs() <= tolerance)
    return snapped.where(ok)


def resolve_game_minutes(df: pd.DataFrame) -> pd.Series:
    """Duración del partido en minutos (48 + 5·prórrogas), igual para los dos equipos.

    df: game_id, team_minutes (minutos-equipo de origen: ×5, o ya en minutos de partido si ≤ 100),
        player_minutes (suma de minutos de sus jugadores, respaldo). Un valor que no encaja en 48 + 5·n es un error
        de origen y se descarta; si ninguna fuente es válida, NULL."""
    tm = pd.to_numeric(df["team_minutes"], errors="coerce").astype(float)
    from_team = _snap_minutes(tm.where(tm <= 100, tm / 5), tolerance=0.05)
    pm = pd.to_numeric(df["player_minutes"], errors="coerce").astype(float)
    from_players = _snap_minutes(pm / 5, tolerance=0.5)
    per_team = from_team.fillna(from_players)
    return per_team.groupby(df["game_id"]).transform("max")


def clean_box_zeros(df: pd.DataFrame) -> pd.DataFrame:
    """Las fuentes antiguas usan 0 como 'no registrado'. Valores imposibles en un partido NBA de un equipo:
    0 tiros de campo intentados (box score ausente), 0 pérdidas, 0 rebotes ofensivos y defensivos a la vez."""
    df = df.copy()
    for col in _BOX:
        df[col] = df[col].astype("Int64")
    no_box = df["fga"].fillna(0).eq(0)
    df.loc[no_box, _BOX] = pd.NA
    df.loc[df["tov"].eq(0).fillna(False), "tov"] = pd.NA
    no_reb = (df["orb"].eq(0) & df["drb"].eq(0)).fillna(False)
    df.loc[no_reb, ["orb", "drb"]] = pd.NA
    return df


def null_unrecorded_team_zeros(df: pd.DataFrame) -> pd.DataFrame:
    """Un equipo sin un solo rebote, asistencia o falta no existe, y sin robos o tapones antes de 1984 es casi siempre un
    dato que no se apuntó (314 equipos a 0 robos en 1982 y 1983; después, seis por temporada como mucho): NULL. Mira solo su
    partido: si los jugadores dicen que el 0 era real, lo repone fill_from_players, comprobado y marcado."""
    df = df.copy()
    for col in ("trb", "ast", "pf", "stl", "blk"):
        always = col not in ("stl", "blk")
        df.loc[_mask((df[col] == 0) & (always | (df["season"] < WHOLE_TEAM_ZERO_IS_REAL_SINCE))), col] = pd.NA
    return df


_PLAYER_SUMS = ["p_fg3a", "p_orb", "p_drb"]


def _mask(cond: pd.Series) -> pd.Series:
    return cond.fillna(False).astype(bool)


def reconcile_team_with_players(df: pd.DataFrame) -> pd.DataFrame:
    """Cuando el box de equipo es incoherente, la suma de sus jugadores (columnas p_*) dice qué dato es el erróneo.

    - Rebotes: si los jugadores corroboran ofensivos y defensivos, el total erróneo se recalcula (orb + drb).
    - Triples de 1982-85: 0 intentados en el equipo con intentos en sus jugadores = intento no registrado (NULL).
      Los anotados se conservan: cuadran con el marcador y con sus jugadores (UTA 1984: 21).
    - Puntos ≠ 2·FG + 3P + FT: las canastas son las erróneas (los puntos cuadran con el marcador) y pasan a NULL aquí,
      antes que clean_impossible, para que una canasta errónea no anule también su intento (STL 1960, 0025900170:
      más tiros libres anotados que los 33 intentados, que son buenos). Antes de 1980 los triples (0) se conservan.
    Aquí no se toma ningún valor de los jugadores: los ceros que sus jugadores contradicen (robos y tapones de
    1982-85…) los anula null_zeros_contradicted_by_players, y fill_from_players completa lo anulado, comprobado y
    marcado (revisión de la PR #8: antes las canastas, los robos y los tapones se tomaban aquí de los jugadores sin
    marca ni comprobación, y sus box de 1982-85 también tienen robos sin registrar: PHI 1982 suma 271 de 856)."""
    df = df.copy()
    split = df["orb"] + df["drb"]
    fix_trb = _mask((split > 0) & (split != df["trb"]) & (df["p_orb"] == df["orb"]) & (df["p_drb"] == df["drb"]))
    df.loc[fix_trb, "trb"] = split[fix_trb]
    unrecorded_3 = _mask((df["fg3a"] == 0) & (df["p_fg3a"] > 0))
    df.loc[unrecorded_3, "fg3a"] = pd.NA
    wrong_pts = _mask(2 * df["fg"] + df["fg3"] + df["ft"] != df["pts"])
    df.loc[wrong_pts, ["fg", "ft"]] = pd.NA
    # sin línea de tres el 0 es seguro (Antigravity, PR #8: si no, quedaba fg3 NULL con fg3a 0)
    df.loc[wrong_pts & (df["season"] >= 1980), "fg3"] = pd.NA
    return df


# Primera temporada en que cada estadística se registra en los box scores partido a partido (comprobado en las
# fuentes: antes, todas las filas valen 0). Antes de esa temporada el 0 significa "no se contaba": NULL.
# Los triples no están: antes de 1980 no había línea de tres y el 0 es real.
FIRST_RECORDED_SEASON = {
    "ast": 1948,          # 1946-47: los box de jugador de esa temporada no traen asistencias
    "trb": 1951,          # rebotes desde 1950-51
    "orb": 1974, "drb": 1974, "stl": 1974, "blk": 1974,   # desde 1973-74
    "tov": 1978,          # pérdidas desde 1977-78
    "plus_minus": 1997,   # +/- desde 1996-97
}

# Totales de equipo que se completan con la suma de sus jugadores y desde qué temporada: la primera en que el total de
# equipo de BBRef es exactamente esa suma (hasta 1967-68 el de rebotes incluye los rebotes de equipo), nunca antes de
# que se registrara (FIRST_RECORDED_SEASON) y, en los triples, la primera con línea de tres: antes de 1979-80 no se
# completan y siguen NULL donde la fuente no trae el box (las comprobaciones de tiro los cuentan como 0). Las pérdidas
# nunca: el total de equipo incluye las pérdidas de equipo, que no son de ningún jugador (en BBRef, de 20 a 37 por
# temporada más que la suma de sus jugadores).
FILL_FROM_PLAYERS_SINCE = {
    c: max({"fg3": 1980, "fg3a": 1980, "trb": 1969}.get(c, paths.FIRST_SEASON),
           FIRST_RECORDED_SEASON.get(c, paths.FIRST_SEASON))
    for c in _BOX if c != "tov"
}
# Los anotados se comprueban en el propio partido: los puntos de cada jugador son 2·FG + 3P + TL (clean_impossible) y
# los del equipo tienen que dar el marcador. El resto, con los totales de temporada de BBRef (fill_from_players): su
# relleno depende de la temporada completa, así que un modelo que predice antes de que acabe no debe usarlos.
MADE_SHOTS = ("fg", "fg3", "ft")
SEASON_CHECKED = tuple(c for c in FILL_FROM_PLAYERS_SINCE if c not in MADE_SHOTS)

# Suma por partido y equipo de silver.player_games: valores conocidos (<col>) y cuántos jugadores tienen el dato (n_<col>)
PLAYER_SUMS_SQL = f"""
    SELECT game_id, franchise_id, COUNT(*) AS n_players, CASE WHEN COUNT(pts) = COUNT(*) THEN SUM(pts) END AS pts,
           {', '.join(f'SUM({c}) AS {c}, COUNT({c}) AS n_{c}' for c in _BOX)}
    FROM silver_player_games
    GROUP BY ALL"""
BBREF_TEAM_SUMS_SQL = bbref_team_sums_sql(FILL_FROM_PLAYERS_SINCE)


def _align_players(df: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Las sumas de jugadores (PLAYER_SUMS_SQL) en el orden de las filas de equipo; NULL si no hay jugadores."""
    p = df[["game_id", "franchise_id"]].merge(players, on=["game_id", "franchise_id"], how="left")
    p.index = df.index
    return p


def _player_sums_for(df: pd.DataFrame, players: pd.DataFrame, game: pd.DataFrame | None) -> pd.DataFrame:
    """Sumas de jugadores alineadas con las filas de equipo: los anotados (y sus puntos) de `game`
    (game_player_sums, solo con el partido) y el resto de `players` (PLAYER_SUMS_SQL)."""
    p = _align_players(df, players)
    if game is not None:
        g = _align_players(df, game)
        for c in ["n_players", "pts", *MADE_SHOTS, *(f"n_{c}" for c in MADE_SHOTS)]:
            p[f"game_{c}" if c in ("n_players", "pts") else c] = g[c]
    else:
        p["game_n_players"], p["game_pts"] = p["n_players"], p["pts"]
    return p


def null_zeros_contradicted_by_players(df: pd.DataFrame, game: pd.DataFrame) -> pd.DataFrame:
    """Un 0 de equipo cuando sus jugadores suman más es un dato no registrado, no un cero real: NULL (201 partidos con
    0 rebotes y 293 con 0 asistencias en 1950-1985, 75 con 0 faltas…). `game`: game_player_sums, los jugadores tal
    como salen en el partido. Con los que deja drop_contradicted_by_bbref (la temporada completa), un partido
    posterior podía conservar un 0 que deshacía los anotados completados (0 tiros libres intentados con 2 anotados:
    revisión de Codex de la PR #8); así, lo que no se completa depende solo de su partido.

    Los anotados van juntos: si el 0 es de triples, los tiros de campo y libres del equipo tampoco son fiables (SAS
    1983, 0028200047: 39 + 0 + 27 cuadra con los 105 puntos, pero sus jugadores meten 38 + 2 triples + 27) y pasan a
    NULL; fill_from_players los toma de los jugadores si cuadran con el marcador."""
    p = _align_players(df, game)
    df = df.copy()
    made_lost = pd.Series(False, index=df.index)
    for c in _BOX:
        zero = _mask((df[c] == 0) & (p[c] > 0))
        df.loc[zero, c] = pd.NA
        if c in MADE_SHOTS:
            made_lost |= zero
    df.loc[made_lost, list(MADE_SHOTS)] = pd.NA
    return df


def complete_team_totals(df: pd.DataFrame, game: pd.DataFrame, players: pd.DataFrame,
                         bbref: pd.DataFrame) -> pd.DataFrame:
    """Los totales de equipo frente a sus jugadores: anula los ceros que contradicen y completa lo que falta.
    `game`: game_player_sums (solo el partido); `players`: PLAYER_SUMS_SQL (tras drop_contradicted_by_bbref, con la
    temporada completa); `bbref`: BBREF_TEAM_SUMS_SQL. Solo lo completado con la temporada (SEASON_CHECKED, marcado
    en `filled_from_players`) depende de `players` y `bbref`: el resto de la fila depende solo de su partido."""
    return fill_from_players(null_zeros_contradicted_by_players(df, game), players, bbref, game)


def fill_from_players(df: pd.DataFrame, players: pd.DataFrame, bbref: pd.DataFrame,
                      game: pd.DataFrame | None = None) -> pd.DataFrame:
    """Completa los totales de equipo que la fuente no trae o que no son fiables (box ausente en unos 17.000 partidos
    antiguos, 34.000 filas de equipo; triples intentados o desglose de rebotes sin registrar; ceros anulados por
    null_zeros_contradicted_by_players) con la suma de sus jugadores. Antes lo hacía la web al vuelo; aquí, sin
    inventar nada:

    - solo con el box de jugadores completo: sus puntos suman el marcador y todos tienen el dato;
    - anotados (TC, triples, TL): solo si 2·TC + 3P + TL de los jugadores da el marcador (sin línea de tres, un triple
      desconocido cuenta como 0), con los jugadores tal como salen en el partido (`game`, game_player_sums);
    - el resto, solo si la suma de TODOS los partidos de ese equipo y temporada (por tipo) es exactamente la de los
      totales de temporada de BBRef de sus jugadores (`bbref`, BBREF_TEAM_SUMS_SQL). Los box de jugador antiguos
      tienen ceros no registrados (rebotes de 1951-64; asistencias, robos y tapones de 1974-82…) y su suma se quedaría
      corta: MNL 1958 suma el 23 % de sus rebotes y BOS 1975, el 27 % de sus robos. Un 0 en robos o tapones
      vale también si suman de más: no falta nada (MIL 1983, 534 tapones frente a 532);
    - columnas y temporadas de FILL_FROM_PLAYERS_SINCE (sin pérdidas, sin rebotes antes de 1969 ni triples antes de
      1980, nada antes de que se registrara), y lo que trae la fuente no se toca;
    - si lo completado incumple una invariante del grupo (tiro o rebotes) con lo que trae la fuente, se deshace el
      relleno de ese grupo. Primero los anotados y después el resto (SEASON_CHECKED): una contradicción del resto no
      deshace los anotados, así que su relleno depende solo de su partido y nunca de partidos posteriores.

    `players`: PLAYER_SUMS_SQL; `game`: game_player_sums (si no se da, los anotados de `players`). Añade
    `filled_from_players`: las columnas completadas, en el orden del box."""
    cols = list(FILL_FROM_PLAYERS_SINCE)
    p = _player_sums_for(df, players, game)
    # suma de la columna solo si todos los jugadores la tienen
    sums = pd.DataFrame({c: p[c].where(_mask(p[f"n_{c}"] == p["game_n_players" if c in MADE_SHOTS else "n_players"]))
                         for c in cols}).astype("Int64")
    box_complete = {MADE_SHOTS: _mask(p["game_pts"] == df["pts"]), SEASON_CHECKED: _mask(p["pts"] == df["pts"])}
    keys = [df[k] for k in ("season", "season_type", "team_abbr")]
    season_total = sums.groupby(keys, dropna=False).transform("sum")
    season_known = sums.notna().groupby(keys, dropna=False).transform("all")
    b = df[["season", "season_type", "team_abbr"]].merge(bbref, on=["season", "season_type", "team_abbr"], how="left")
    b.index = df.index
    fg3 = sums["fg3"].where(sums["fg3"].notna() | (df["season"] >= 1980), 0)   # como group_is_consistent
    score_ok = _mask(2 * sums["fg"] + fg3 + sums["ft"] == df["pts"])

    out = df.copy()
    filled = pd.DataFrame(False, index=df.index, columns=cols)
    for stage in (MADE_SHOTS, SEASON_CHECKED):
        for c in stage:
            checked = score_ok if c in MADE_SHOTS else _mask(season_known[c] & (season_total[c] == b[c]))
            if c in ("stl", "blk"):   # si suman de más, no falta nada: el 0 es real (box_scores.null_unrecorded_zeros)
                checked |= _mask(season_known[c] & (sums[c] == 0) & (season_total[c] > b[c]))
            since = FILL_FROM_PLAYERS_SINCE[c]
            take = _mask(out[c].isna() & sums[c].notna() & (out["season"] >= since)) & box_complete[stage] & checked
            out.loc[take, c] = sums.loc[take, c]
            filled[c] = take
        for group in (SHOOTING, REBOUNDS):
            mine = [c for c in group if c in stage]
            if not mine:
                continue
            undo = filled[mine].any(axis=1) & ~group_is_consistent(out, group)
            for c in mine:
                out.loc[undo & filled[c], c] = pd.NA
                filled.loc[undo, c] = False
    out["filled_from_players"] = [[c for c, f in zip(cols, row) if f] for row in filled.to_numpy()]
    return out


def clean_unrecorded_by_era(df: pd.DataFrame) -> pd.DataFrame:
    """Estadísticas anteriores a su primera temporada registrada (FIRST_RECORDED_SEASON) -> NULL: las fuentes las
    guardan como 0 (robos de Wilt Chamberlain, +/- de Michael Jordan) y sesgarían cualquier media."""
    df = df.copy()
    for col, first in FIRST_RECORDED_SEASON.items():
        if col in df.columns:
            df[col] = df[col].astype("Int64")
            df.loc[df["season"] < first, col] = pd.NA
    return df


PLAYER_SEASON_KEY = ["nba_person_id", "season", "season_type"]
MIN_GAMES_SYSTEMATIC = 5


def clean_player_rebounds(df: pd.DataFrame) -> pd.DataFrame:
    """Rebotes de jugador con total menor que su desglose (orb + drb > trb): el total es seguro erróneo, pero no se
    sabe qué componente es fiable. Se distingue (2ª/3ª revisión de Codex):

    - Anomalía sistemática: en la temporada del jugador (≥ 5 partidos) una columna vale 0 en TODOS sus partidos y hay
      filas incoherentes -> esa columna no se registró: NULL en toda la temporada, también en los partidos 0/0/0
      (O'Bannon 1996: drb y trb a 0 en los 64 partidos; sus 65 ofensivos, que sí cuadran, se conservan).
    - Fila aislada: sin corroboración no se puede conservar ningún componente -> orb, drb y trb NULL
      (3 ofensivos, 0 defensivos y 0 en total)."""
    df = df.copy()
    for col in ("orb", "drb", "trb"):
        df[col] = df[col].astype("Int64")
    low = _mask((df["orb"] + df["drb"] > 0) & (df["trb"] < df["orb"] + df["drb"]))
    if not low.any():
        return df
    keys = [df[k] for k in PLAYER_SEASON_KEY]
    has_low = low.groupby(keys, dropna=False).transform("any").astype(bool)
    big_enough = low.groupby(keys, dropna=False).transform("size") >= MIN_GAMES_SYSTEMATIC
    explained = pd.Series(False, index=df.index)
    for col in ("orb", "drb", "trb"):
        nonzero = (df[col].fillna(0) != 0).astype(int)
        all_zero = nonzero.groupby(keys, dropna=False).transform("sum") == 0
        systematic = has_low & big_enough & all_zero
        df.loc[systematic, col] = pd.NA
        explained |= systematic
    # Tras anular la columna sistemática, la fila puede seguir siendo imposible con lo que queda (4ª revisión:
    # orb 2, drb sistemático, trb 1 -> 2 ofensivos no caben en 1 total). Entonces es también una fila aislada.
    still_impossible = _mask((df["orb"] > df["trb"]) | (df["drb"] > df["trb"]))
    df.loc[low & (~explained | still_impossible), ["orb", "drb", "trb"]] = pd.NA
    return df


def clean_impossible(df: pd.DataFrame) -> pd.DataFrame:
    """Vale para equipos y jugadores: lo matemáticamente imposible es un dato no registrado (NULL).

    - más aciertos que intentos (p. ej. 21 triples de 0 intentados): el intento no se registró;
    - más triples que canastas, más canastas de 2 que intentos de 2 o más triples intentados que tiros de campo
      intentados: el desglose de tiro es erróneo;
    - puntos ≠ 2·FG + 3P + FT: las canastas son erróneas (los puntos cuadran con el marcador). Si no se conocen los
      triples, cuando los puntos no caben entre 2·FG + FT y 3·FG + FT (Michael Adams, 0028700330: 1 punto sin anotar);
    - rebotes 0 + 0 con total conocido = desglose no registrado (antes de 1974). Cualquier otra incoherencia que
      quede (equipos ya reconciliados con sus jugadores; jugadores ya tratados en clean_player_rebounds) anula el
      desglose y conserva el total."""
    df = df.copy()
    for col in [*_BOX, "pts"]:
        if col in df.columns:
            df[col] = df[col].astype("Int64")
    for made, att in _MADE_ATTEMPTED:
        df.loc[_mask(df[made] > df[att]), att] = pd.NA
    df.loc[_mask(df["fg3"] > df["fg"]), ["fg3", "fg3a"]] = pd.NA
    df.loc[_mask(df["fg"] - df["fg3"] > df["fga"] - df["fg3a"]), ["fga", "fg3a"]] = pd.NA
    # también con las canastas desconocidas (revisión de Codex de la PR #8)
    df.loc[_mask(df["fg3a"] > df["fga"]), ["fga", "fg3a"]] = pd.NA
    if "pts" in df.columns:
        df.loc[_mask(2 * df["fg"] + df["fg3"] + df["ft"] != df["pts"]), ["fg", "fg3", "ft"]] = pd.NA
        twos = 2 * df["fg"] + df["ft"]
        df.loc[_mask(df["fg3"].isna() & ((df["pts"] < twos) | (df["pts"] > twos + df["fg"]))), ["fg", "ft"]] = pd.NA
    split = df["orb"] + df["drb"]
    no_split = _mask((split == 0) & (df["trb"] > 0))
    df.loc[no_split, ["orb", "drb"]] = pd.NA
    df.loc[_mask((split > 0) & (split != df["trb"])), ["orb", "drb"]] = pd.NA
    # un componente conocido nunca puede superar al total, aunque el otro sea NULL
    df.loc[_mask((df["orb"] > df["trb"]) | (df["drb"] > df["trb"])), ["orb", "drb"]] = pd.NA
    return df


# Ha jugado si tiene minutos, cualquier estadística o un +/- distinto de 0 (hay minutos redondeados a 0 con un robo,
# un tapón o solo unos segundos en pista: Prosper, 0042300171, 53 s y +/- −2)
PLAYED_SQL = (
    "COALESCE(minutes, 0) > 0 OR COALESCE(plus_minus, 0) <> 0 OR "
    + " + ".join(f"COALESCE({c}, 0)" for c in ["pts", "fga", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"])
    + " > 0"
)
# Sin nada registrado, jugó según las otras fuentes (`e` = silver.player_game_evidence; ver participation.py): el
# jugada a jugada (por ID) manda, pero un comentario de ausencia ("DNP - Coach's Decision") solo cede si hoopR no dice
# que no jugó (sustituciones anuladas de 1997-98: Shane Heal 0029600280). Sin jugada a jugada, en una fila sin
# comentario decide hoopR y, si no dice nada, los 0 minutos de Eoin (unos segundos en pista: Eddie House 0040700306).
EVIDENCE_PLAYED_SQL = (
    "((COALESCE(e.in_pbp, FALSE) AND (COALESCE(e.blank, FALSE) OR COALESCE(e.hoopr_played, TRUE)))"
    " OR (e.in_pbp IS NULL AND COALESCE(e.blank, FALSE) AND COALESCE(e.hoopr_played, e.zero_minutes, FALSE)))"
)


def played_rows_ctes() -> str:
    """CTE `p` (filas de Eoin) y `j` (las que jugó, con su equipo y el partido consolidado). La comparten
    `build_player_games` y el cruce de jugadores por equipo y temporada (players.py), que se construye antes.
    Requiere las vistas `silver_games` y `silver_player_game_evidence`."""
    return f"""
        p AS (
            SELECT {bronze.gid('gameId')} AS game_id, CAST(personId AS BIGINT) AS nba_person_id,
                   TRIM(COALESCE(firstName,'') || ' ' || COALESCE(lastName,'')) AS player_name,
                   CAST(playerteamId AS BIGINT) AS src_franchise_id, home = 1 AS src_is_home,
                   startingPosition IS NOT NULL AND startingPosition <> '' AS starter,
                   TRY_CAST(numMinutes AS DOUBLE) AS minutes, points AS pts, fieldGoalsMade AS fg,
                   fieldGoalsAttempted AS fga, threePointersMade AS fg3, threePointersAttempted AS fg3a,
                   freeThrowsMade AS ft, freeThrowsAttempted AS fta, reboundsOffensive AS orb,
                   reboundsDefensive AS drb, reboundsTotal AS trb, assists AS ast, steals AS stl, blocks AS blk,
                   turnovers AS tov, foulsPersonal AS pf, plusMinusPoints AS plus_minus
            FROM {bronze.eoin('PlayerStatistics')}
            WHERE {bronze.type_sql('gameId')} IS NOT NULL
        ), j AS (
            -- equipo del jugador: el de origen o, si falta (2001, 2022...), el de su lado de la pista
            SELECT p.*, g.season, g.season_type, g.game_date, g.home_franchise_id, g.away_franchise_id, g.home_pts, g.away_pts,
                   COALESCE(p.src_franchise_id,
                            CASE WHEN p.src_is_home THEN g.home_franchise_id ELSE g.away_franchise_id END) AS franchise_id
            FROM p JOIN silver_games g USING (game_id)
            -- sin estadísticas también jugó si otra fuente lo vio en pista (silver.player_game_evidence): unos
            -- segundos sin registrar nada (Lakers–Grizzlies 0042200151, revisión de Codex de la PR #3)
            LEFT JOIN silver_player_game_evidence e USING (game_id, nba_person_id)
            WHERE ({PLAYED_SQL}) OR {EVIDENCE_PLAYED_SQL}
        )"""


def game_player_sums(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Suma por partido y equipo de sus jugadores tal como salen en el partido, antes de drop_contradicted_by_bbref.
    Esa corrección decide con la temporada completa de BBRef qué jugadores cuentan, y lo decidido con ella dependería
    de partidos posteriores (revisiones de Codex de la PR #8: CLE 0027600038, 1976, cuadraba con el marcador solo con
    la temporada completa; CIN 0026000288, 1961, perdía sus anotados por quitarle una fila de 0 puntos). Con ella se
    anulan los ceros contradichos y se completan los anotados.

    Solo cuentan las filas con algo registrado en el box (PLAYED_SQL), sin la evidencia de participación
    (silver.player_game_evidence): hoopR mira la temporada (si el jugador jugó otro partido, si su nombre cruza con
    ESPN) y un jugador sin nada registrado pero con un dato nulo dejaba incompleta la suma de anotados según hubiera o
    no partidos posteriores (confirmación de Codex de la PR #8). Esas filas no suman nada, y el marcador sigue
    comprobando lo completado. Cada fila pasa por clean_impossible, como en silver.player_games, y nada de esto mira
    otros partidos ni BBRef."""
    rows = con.execute(f"""WITH {played_rows_ctes()}
                           SELECT game_id, franchise_id, pts, {', '.join(_BOX)} FROM j WHERE {PLAYED_SQL}""").df()
    return player_sums(clean_impossible(rows))


def player_sums(rows: pd.DataFrame) -> pd.DataFrame:
    """Como PLAYER_SUMS_SQL: los puntos (NULL si a algún jugador le faltan) y, por columna del box, la suma de lo
    conocido (<col>) y cuántos jugadores tienen el dato (n_<col>)."""
    g = rows.groupby(["game_id", "franchise_id"])
    out = g.size().rename("n_players").to_frame()
    out["pts"] = g["pts"].sum().where(g["pts"].count() == out["n_players"])
    for c in _BOX:
        out[c], out[f"n_{c}"] = g[c].sum(), g[c].count()
    return out.reset_index()


def build_player_games(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        WITH {played_rows_ctes()}
        SELECT j.game_id, j.season, j.season_type, j.game_date, j.nba_person_id, x.player_id, j.player_name,
               j.franchise_id, t.team_abbr,
               CASE j.franchise_id WHEN j.home_franchise_id THEN j.away_franchise_id
                                   WHEN j.away_franchise_id THEN j.home_franchise_id END AS opp_franchise_id,
               CASE j.franchise_id WHEN j.home_franchise_id THEN TRUE WHEN j.away_franchise_id THEN FALSE END AS is_home,
               CASE j.franchise_id WHEN j.home_franchise_id THEN j.home_pts > j.away_pts
                                   WHEN j.away_franchise_id THEN j.away_pts > j.home_pts END AS win,
               j.starter, j.minutes,
               {', '.join(f'CAST(j.{c} AS INTEGER) AS {c}' for c in ['pts', *_BOX])},
               CAST(j.plus_minus AS INTEGER) AS plus_minus
        FROM j
        LEFT JOIN xref_players x ON x.nba_person_id = j.nba_person_id
        LEFT JOIN xref_teams t ON t.season = j.season AND t.franchise_id = j.franchise_id
        """
    ).df()
    bbref = con.execute(f"""SELECT season, season_type, player_id, team_abbr, g, mp, pts, fg, fg3, ft,
                                   {', '.join(INCOMPLETE_LINE_ZEROS)} FROM silver_player_seasons""").df()
    persons = con.execute("SELECT player_id, nba_person_id FROM xref_players WHERE match_method <> 'alias'").df()
    df = apply_corrections(df, load_corrections(), persons)   # antes: un partido apuntado a otro no es uno de más
    df = drop_contradicted_by_bbref(df, bbref)
    df = drop_copied_lines(df, con.execute("SELECT * FROM silver_games").df(), bbref)
    df["starter"] = validate_starters(df)
    df = add_missing_lines(df, load_missing_lines(), persons)
    df["minutes"] = null_unrecorded_minutes(df)
    df = null_impossible_fouls(clean_impossible(clean_player_rebounds(clean_unrecorded_by_era(df))))
    teams = con.execute(f"""
        SELECT {bronze.gid('gameId')} AS game_id, CAST(teamId AS BIGINT) AS franchise_id, TRY_CAST(numMinutes AS DOUBLE) AS minutes,
               fieldGoalsAttempted AS fga, freeThrowsAttempted AS fta, reboundsTotal AS trb, assists AS ast, steals AS stl,
               blocks AS blk, turnovers AS tov, foulsPersonal AS pf, threePointersAttempted AS fg3a
        FROM {bronze.eoin('TeamStatistics')} QUALIFY ROW_NUMBER() OVER (PARTITION BY gameId, teamId) = 1""").df()
    df = null_zeros_in_incomplete_lines(df, bbref, teams)   # antes de completar los minutos: dicen qué línea está a medias
    df["minutes"] = recover_minutes(df, teams.groupby("game_id")["minutes"].max(), bbref)
    return null_unrecorded_zeros(df, con.execute(bbref_team_sums_sql(UNRECORDED_IF_WHOLE_TEAM_ZERO)).df(), bbref)


def drop_contradicted_by_bbref(df: pd.DataFrame, bbref: pd.DataFrame,
                               last_complete: int = paths.LAST_COMPLETE_SEASON) -> pd.DataFrame:
    """Corrige o quita las filas de partido que Basketball-Reference contradice (revisiones de Codex de la PR #3).

    Antes de 1997 Eoin confunde a veces dos jugadores con el mismo ID: el "Greg Smith" de HOU en 1974 (73 partidos;
    BBRef solo lo tiene en POR) o el "Dwight Jones" de HOU en 1980 (69 partidos; BBRef, 21). Con una temporada completa
    y el jugador presente en BBRef en ese tipo de temporada:
    0) si BBRef no tiene al jugador en el equipo de la fila pero sí en el rival de ese partido, la fila está en el lado
       equivocado y se pasa al rival (Marciulionis, DEN en 0029600070: Eoin lo pone en CLE);
    1) si no, se quita la fila si BBRef no tiene al jugador en ese equipo esa temporada;
    2) si el jugador sale con dos equipos el mismo día, se quita la fila del equipo con más partidos de los que da
       BBRef, siempre que el otro tenga menos exceso (Shawn Marion, 2007-12-19 con PHO y MIA, cuadra en los dos: es el
       partido Hawks–Heat repetido y se quedan ambos).
    Sin player_id, sin BBRef (play-in) o en la temporada en curso no se toca nada.
    """
    df = _move_to_bbref_side(df, bbref, last_complete)
    rows = df.assign(_row=range(len(df)))
    con = duckdb.connect()
    con.register("pg", rows[["_row", "season", "season_type", "player_id", "team_abbr", "nba_person_id",
                             "game_date", "franchise_id"]])
    con.register("bbref", bbref)
    drop = con.execute(
        """
        WITH bb AS (SELECT season, season_type, player_id, team_abbr, g FROM bbref WHERE team_abbr <> 'TOT'),
        seen AS (SELECT DISTINCT season, season_type, player_id FROM bb),
        n AS (SELECT season, season_type, player_id, team_abbr, COUNT(*) AS n FROM pg
              WHERE player_id IS NOT NULL GROUP BY ALL),
        x AS (SELECT n.season, n.season_type, n.player_id, n.team_abbr, n.n - COALESCE(bb.g, 0) AS excess,
                     bb.g IS NULL AS team_unknown
              FROM n JOIN seen USING (season, season_type, player_id)
              LEFT JOIN bb USING (season, season_type, player_id, team_abbr)),
        r AS (SELECT pg._row, pg.season, pg.nba_person_id, pg.game_date, pg.franchise_id, x.excess, x.team_unknown
              FROM pg LEFT JOIN x USING (season, season_type, player_id, team_abbr))
        SELECT _row FROM r
        WHERE season <= ? AND excess IS NOT NULL
          AND (team_unknown
               OR (excess > 0 AND EXISTS (SELECT 1 FROM r o
                                          WHERE o.nba_person_id = r.nba_person_id AND o.game_date = r.game_date
                                            AND o.franchise_id <> r.franchise_id
                                            AND COALESCE(o.excess, 0) < r.excess)))
        """,
        [last_complete],
    ).df()["_row"]
    con.close()
    return df[~rows["_row"].isin(set(drop))].reset_index(drop=True)


def _move_to_bbref_side(df: pd.DataFrame, bbref: pd.DataFrame, last_complete: int) -> pd.DataFrame:
    """Pasa al equipo rival las filas que BBRef pone en el otro lado del partido (paso 0 de drop_contradicted_by_bbref)."""
    rows = df.assign(_row=range(len(df)))
    con = duckdb.connect()
    con.register("pg", rows[["_row", "game_id", "season", "season_type", "player_id", "team_abbr", "franchise_id",
                             "opp_franchise_id"]])
    con.register("bbref", bbref)
    moves = con.execute(
        """
        WITH bb AS (SELECT season, season_type, player_id, team_abbr FROM bbref WHERE team_abbr <> 'TOT'),
        side AS (SELECT DISTINCT game_id, franchise_id, team_abbr FROM pg WHERE team_abbr IS NOT NULL)
        SELECT pg._row, s.team_abbr AS new_abbr FROM pg
        JOIN side s ON s.game_id = pg.game_id AND s.franchise_id = pg.opp_franchise_id
        WHERE pg.player_id IS NOT NULL AND pg.season <= ?
          AND NOT EXISTS (SELECT 1 FROM bb WHERE bb.season = pg.season AND bb.season_type = pg.season_type
                            AND bb.player_id = pg.player_id AND bb.team_abbr = pg.team_abbr)
          AND EXISTS (SELECT 1 FROM bb WHERE bb.season = pg.season AND bb.season_type = pg.season_type
                        AND bb.player_id = pg.player_id AND bb.team_abbr = s.team_abbr)
        """,
        [last_complete],
    ).df()
    con.close()
    if moves.empty:
        return df
    return swap_side(df, moves["_row"].to_numpy(), moves["new_abbr"].to_numpy())


def validate_starters(df: pd.DataFrame) -> pd.Series:
    """La marca de titular solo es fiable si el equipo tiene exactamente 5 titulares en ese partido.
    Si no (fuentes antiguas, 2022 casi sin marcas, 13 'titulares' en algunos partidos...), NULL."""
    n = df["starter"].astype(bool).groupby([df["game_id"], df["franchise_id"]]).transform("sum")
    return df["starter"].astype("boolean").where(np.asarray(n == 5), pd.NA)
