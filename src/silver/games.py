"""Silver · partidos (temporada regular, playoffs y play-in) a nivel partido, equipo-partido y jugador-partido.

Fuente principal: Eoin Moore (1946-2026, la más completa y actual). Para los partidos que Eoin no tiene
(huecos en temporada regular 1947-1954 y playoffs 1947-1953) se completa con Wyatt Walsh (nba.sqlite).
Se deduplica por el ID oficial de partido NBA. Temporada y tipo salen del ID (no de la fecha), lo que
resuelve la burbuja de 2020 y excluye pretemporada, All-Star y la final de la NBA Cup.
Requiere la vista `xref_teams` (silver.team_seasons_xref) registrada en la conexión.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze

TEAM_ABBR_JOIN = "LEFT JOIN xref_teams {a} ON {a}.season = {t}.season AND {a}.franchise_id = {t}.{col}"


def build_games(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(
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
            -- Eoin tiene marcadores empatados erróneos (p. ej. 0020400090): se corrigen con Wyatt
            SELECT {bronze.gid('game_id')} AS game_id, CAST(pts_home AS INTEGER) AS home_pts, CAST(pts_away AS INTEGER) AS away_pts
            FROM {bronze.wyatt('game')}
        ), e_fixed AS (
            SELECT e.* REPLACE (
                       CASE WHEN e.home_pts = e.away_pts AND f.game_id IS NOT NULL THEN f.home_pts ELSE e.home_pts END AS home_pts,
                       CASE WHEN e.home_pts = e.away_pts AND f.game_id IS NOT NULL THEN f.away_pts ELSE e.away_pts END AS away_pts,
                       CASE WHEN e.home_pts = e.away_pts AND f.game_id IS NOT NULL THEN 'eoin+wyatt_fix' ELSE e.source END AS source)
            FROM e LEFT JOIN wfix f USING (game_id)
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


_BOX = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]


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
    wyatt_side = _wyatt_side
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
            {wyatt_side('home', 'away')}
            UNION ALL
            {wyatt_side('away', 'home')}
        ), u AS (
            SELECT * FROM e
            UNION ALL
            SELECT * FROM w WHERE game_id NOT IN (SELECT game_id FROM e)
        ), g AS (SELECT game_id, season, season_type, game_date, home_franchise_id, home_pts, away_pts FROM silver_games)
        -- el marcador sale siempre de silver.games (ya corregido), no del box score de equipo
        SELECT u.game_id, g.season, g.season_type, g.game_date, u.franchise_id, t.team_abbr,
               u.opp_franchise_id, o.team_abbr AS opp_team_abbr, u.franchise_id = g.home_franchise_id AS is_home,
               CASE WHEN u.franchise_id = g.home_franchise_id THEN g.home_pts > g.away_pts ELSE g.away_pts > g.home_pts END AS win,
               CASE WHEN u.franchise_id = g.home_franchise_id THEN g.home_pts ELSE g.away_pts END AS pts,
               CASE WHEN u.franchise_id = g.home_franchise_id THEN g.away_pts ELSE g.home_pts END AS opp_pts,
               -- minutos de partido (48 + prórrogas): las fuentes dan minutos-equipo (x5)
               -- (< 48 = dato ausente o erróneo en origen -> NULL)
               CASE WHEN u.team_minutes > 100 AND u.team_minutes / 5 >= 48 THEN u.team_minutes / 5
                    WHEN u.team_minutes BETWEEN 48 AND 100 THEN u.team_minutes END AS game_minutes,
               {', '.join(f'CAST(u.{c} AS INTEGER) AS {c}' for c in _BOX)}, u.source
        FROM u JOIN g USING (game_id)
        LEFT JOIN xref_teams t ON t.season = g.season AND t.franchise_id = u.franchise_id
        LEFT JOIN xref_teams o ON o.season = g.season AND o.franchise_id = u.opp_franchise_id
        ORDER BY g.game_date, u.game_id, u.is_home
        """
    ).df()
    return clean_box_zeros(df)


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


def build_player_games(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(
        f"""
        WITH p AS (
            SELECT {bronze.gid('gameId')} AS game_id, CAST(personId AS BIGINT) AS nba_person_id,
                   TRIM(COALESCE(firstName,'') || ' ' || COALESCE(lastName,'')) AS player_name,
                   CAST(playerteamId AS BIGINT) AS franchise_id, CAST(opponentteamId AS BIGINT) AS opp_franchise_id,
                   home = 1 AS is_home, win = 1 AS win, startingPosition IS NOT NULL AND startingPosition <> '' AS starter,
                   TRY_CAST(numMinutes AS DOUBLE) AS minutes, points AS pts, fieldGoalsMade AS fg,
                   fieldGoalsAttempted AS fga, threePointersMade AS fg3, threePointersAttempted AS fg3a,
                   freeThrowsMade AS ft, freeThrowsAttempted AS fta, reboundsOffensive AS orb,
                   reboundsDefensive AS drb, reboundsTotal AS trb, assists AS ast, steals AS stl, blocks AS blk,
                   turnovers AS tov, foulsPersonal AS pf, plusMinusPoints AS plus_minus
            FROM {bronze.eoin('PlayerStatistics')}
            WHERE {bronze.type_sql('gameId')} IS NOT NULL
        )
        SELECT p.game_id, g.season, g.season_type, g.game_date, p.nba_person_id, x.player_id, p.player_name,
               p.franchise_id, t.team_abbr, p.opp_franchise_id, p.is_home, p.win, p.starter, p.minutes,
               {', '.join(f'CAST(p.{c} AS INTEGER) AS {c}' for c in ['pts', *_BOX])},
               CAST(p.plus_minus AS INTEGER) AS plus_minus
        FROM p
        JOIN silver_games g USING (game_id)
        LEFT JOIN xref_players x ON x.nba_person_id = p.nba_person_id
        LEFT JOIN xref_teams t ON t.season = g.season AND t.franchise_id = p.franchise_id
        -- fuera los DNP: ni minutos ni ninguna estadística
        WHERE COALESCE(p.minutes, 0) > 0
           OR COALESCE(p.pts, 0) + COALESCE(p.fga, 0) + COALESCE(p.fta, 0) + COALESCE(p.trb, 0)
              + COALESCE(p.ast, 0) + COALESCE(p.pf, 0) > 0
        """
    ).df()
