"""Variables de temporada regular para F1–F3. Solo `team_strength` admite cortes históricos.

Los índices de jugador describen la temporada entera, nunca un partido de esa temporada.
Los z-scores usan la desviación poblacional de la liga en el año solicitado.
"""
from __future__ import annotations

from datetime import date

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml.game_context import TEAM_GAMES_AS_OF

_TEAM_STATS = ["win_pct", "srs", "off_rtg", "def_rtg", "pace"]
_PLAYER_KEY = ["season", "era", "player_id", "team_abbr"]


def _z(values: pd.DataFrame) -> pd.DataFrame:
    """Una columna constante aporta cero. Las ausencias de datos siguen siendo nulas."""
    values = values.astype(float)
    return (values - values.mean()) / values.std(ddof=0).replace(0, 1)


def _prior_strength(games: pd.DataFrame) -> pd.DataFrame:
    """Dos filas por partido. SRS = margen medio + SRS medio de los rivales."""
    key = ["season", "era", "franchise_id", "team_abbr"]
    if games.empty:
        return pd.DataFrame(columns=key + _TEAM_STATS)

    teams = games.groupby(key, sort=True)
    result = teams["win"].mean().rename("win_pct").reset_index()
    ids = result.franchise_id
    # Sistema del calendario. La solución de norma mínima centra cada componente
    # en cero incluso al principio de la temporada, con grupos aún desconectados.
    meetings = pd.crosstab(games.franchise_id, games.opp_franchise_id).loc[ids, ids].to_numpy()
    laplacian = np.diag(meetings.sum(axis=1)) - meetings
    margins = teams["pts"].sum() - teams["opp_pts"].sum()
    result["srs"] = np.linalg.lstsq(laplacian, margins.to_numpy(dtype=float), rcond=None)[0]

    # Una estimación compartida de posesiones por partido. Si falta un box score,
    # excluir también su marcador del numerador de ambos ratings.
    possessions = games.fga + 0.44 * games.fta - games.orb + games.tov
    shared = possessions.groupby(games.game_id).transform("sum", min_count=2) / 2
    valid = games.assign(poss=shared).loc[shared > 0]
    totals = valid.groupby("franchise_id")[["pts", "opp_pts", "poss"]].sum()
    result["off_rtg"] = ids.map(100 * totals.pts / totals.poss)
    result["def_rtg"] = ids.map(100 * totals.opp_pts / totals.poss)
    timed = valid.loc[valid.game_minutes > 0].groupby("franchise_id")[["poss", "game_minutes"]].sum()
    result["pace"] = ids.map(48 * timed.poss / timed.game_minutes)
    return result


def team_strength(season: int, as_of: date | str | None = None) -> pd.DataFrame:
    """Fuerza por equipo en z-scores (def_rtg_z más bajo = mejor defensa).

    Sin fecha usa los valores de Gold al cierre o al último corte disponible.
    Con fecha recalcula solo para los equipos que ya jugaron antes de ese día.
    Ratings y ritmo quedan nulos donde no hay datos para estimar posesiones.
    """
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as db:
        if as_of is None:
            teams = db.execute(
                """SELECT season, era, franchise_id, team_abbr, win_pct, srs, off_rtg, def_rtg, pace
                   FROM obt_team_season JOIN dim_season USING (season)
                   WHERE season = ? ORDER BY franchise_id""",
                [season],
            ).df()
        else:
            games = db.execute(
                f"""SELECT season, era, franchise_id, team_abbr, game_id, opp_franchise_id,
                          win, pts, opp_pts, fga, fta, orb, tov, game_minutes
                   FROM ({TEAM_GAMES_AS_OF}) JOIN dim_season USING (season)
                   WHERE season = ? AND season_type = 'regular' AND game_date < ?""",
                [season, pd.Timestamp(as_of).date()],
            ).df()
            teams = _prior_strength(games)

    return teams.drop(columns=_TEAM_STATS).join(_z(teams[_TEAM_STATS]).add_suffix("_z"))


def _player_index(players: pd.DataFrame, stats: list[str], name: str) -> pd.DataFrame:
    """Media de variables tipificadas disponibles, con el mismo peso para cada una."""
    index = _z(players[stats]).mean(axis=1)
    # Atenuar muestras pequeñas sin excluir jugadores. En años sin minutos
    # registrados se conserva el índice basado en estadísticas por partido.
    reliability = (players.mp / 500).clip(0, 1).fillna(1)
    score = _z((index * reliability).to_frame(name))
    return players[_PLAYER_KEY].join(score)


def player_impact(season: int) -> pd.DataFrame:
    """Impacto individual regular. Usa la fila total también para el on/off."""
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as db:
        players = db.execute(
            """SELECT season, era, player_id, team_abbr, mp, per, ts_pct, ws, ws_per_48,
                      pts / g AS pts_per_g, trb / g AS trb_per_g, ast / g AS ast_per_g,
                      bpm, vorp, usg_pct, pts_per100, trb_per100, ast_per100, fg3_per100,
                      net_plus_minus_per_100_poss
               FROM fact_player_season
               JOIN dim_season USING (season)
               LEFT JOIN fact_player_season_pbp USING (season, player_id, team_abbr)
               WHERE season = ? AND season_type = 'regular' AND is_season_total
               ORDER BY player_id""",
            [season],
        ).df()
    stats = ["per", "ts_pct", "ws_per_48"]
    era = players.era.max()
    if era == 0:
        stats += ["ws", "pts_per_g", "trb_per_g", "ast_per_g"]
    else:
        stats += ["bpm", "vorp", "usg_pct", "pts_per100", "trb_per100", "ast_per100"]
    if era >= 2:
        stats.append("fg3_per100")
    if era >= 3:
        stats.append("net_plus_minus_per_100_poss")
    return _player_index(players, stats, "impact")


def player_defense(season: int) -> pd.DataFrame:
    """Índice defensivo desde E1. Para E0 devuelve una tabla vacía.

    El rating defensivo del equipo entra con signo negativo y se pondera por
    partidos en cada destino. Las estadísticas individuales salen del total.
    """
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as db:
        players = db.execute(
            """WITH team_context AS (
                   SELECT p.season, p.player_id, -weighted_avg(t.def_rtg, p.g) AS team_defense
                   FROM fact_player_season p
                   JOIN fact_team_season t USING (season, season_type, team_abbr)
                   WHERE p.season = $season AND p.season_type = 'regular'
                   GROUP BY p.season, p.player_id
               )
               SELECT season, era, player_id, team_abbr, mp, dbpm, dws, stl_per100,
                      blk_per100, drb_pct, team_defense
               FROM fact_player_season
               JOIN dim_season USING (season)
               LEFT JOIN team_context USING (season, player_id)
               WHERE season = $season AND season_type = 'regular' AND is_season_total AND era >= 1
               ORDER BY player_id""",
            {"season": season},
        ).df()
    stats = ["dbpm", "dws", "stl_per100", "blk_per100", "drb_pct", "team_defense"]
    return _player_index(players, stats, "defense")
