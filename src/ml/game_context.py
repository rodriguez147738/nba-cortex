"""Fuerza previa al partido. Todos los acumulados de rendimiento son de liga regular."""

import duckdb
import numpy as np
import pandas as pd

ABSENCES = ["injury_illness", "suspension", "personal", "not_with_team"]

# Contrato Gold, fact_team_game. Solo estos rellenos dependen del cierre de la
# temporada. Anulados antes de agregar también para play-in y playoffs del año.
# Los anotados (fg, fg3, ft) se validan en el partido y siguen disponibles.
SEASON_CHECKED = ("fga", "fg3a", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "pf")
_MASKED_COLUMNS = ", ".join(
    f"CASE WHEN NOT list_contains(filled_from_players, '{col}') THEN {col} END AS {col}"
    for col in SEASON_CHECKED
)
TEAM_GAMES_AS_OF = f"SELECT * REPLACE ({_MASKED_COLUMNS}) FROM fact_team_game"


def daily_strength(day, home, away, regular, margin, n_teams):
    """SRS, margen de diez partidos y partidos jugados después de cada jornada, con origen vacío."""
    shape = (day.max() + 2, n_teams)
    meetings = np.zeros((*shape, n_teams))
    points = np.zeros(shape)
    next_day = day[regular] + 1
    for team, rival, sign in [(home, away, 1), (away, home, -1)]:
        np.add.at(meetings, (next_day, team[regular], rival[regular]), 1)
        np.add.at(points, (next_day, team[regular]), sign * margin[regular])
    meetings = meetings.cumsum(axis=0)
    played = meetings.sum(axis=2)
    matrix = -meetings
    diagonal = np.arange(n_teams)
    matrix[:, diagonal, diagonal] = played + 10
    srs = np.linalg.solve(matrix, points.cumsum(axis=0)[..., None])[..., 0]
    recent = np.zeros(shape)
    for team in diagonal:
        side = (home == team).astype(int) - (away == team)
        mask = regular & (side != 0)
        total = np.r_[0, np.cumsum(margin[mask] * side[mask])]
        stop = played[:, team].astype(int)
        start = np.maximum(0, stop - 10)
        recent[:, team] = (total[stop] - total[start]) / np.maximum(stop - start, 1)
    return srs, recent, played


def schedule_strength(games: pd.DataFrame) -> pd.DataFrame:
    """SRS regularizado y margen reciente en cada fecha, incluso durante los playoffs.

    Resolvemos el mismo sistema de rivales que en team_strength con diez partidos
    ficticios de margen cero ante un rival medio para estabilizar calendarios cortos.
    """
    output = pd.DataFrame(0.0, index=games.index, columns=["srs", "recent_margin"])
    for _, season in games.groupby("season"):
        season = season.sort_values("game_date", kind="stable")
        _, day = np.unique(pd.to_datetime(season.game_date).dt.normalize(), return_inverse=True)
        pairs = season[["home_franchise_id", "away_franchise_id"]].to_numpy()
        ids, teams = np.unique(pairs.ravel(), return_inverse=True)
        home, away = teams.reshape(-1, 2).T
        regular = season.season_type.eq("regular").to_numpy()
        margin = (season.home_pts - season.away_pts).to_numpy(dtype=float)
        srs, recent, _ = daily_strength(day, home, away, regular, margin, len(ids))
        output.loc[season.index, "srs"] = srs[day, home] - srs[day, away]
        output.loc[season.index, "recent_margin"] = np.where(regular, recent[day, home] - recent[day, away], 0)
    return output


# La lista observada al cierre de un partido solo se usa en el siguiente.
# Un traspaso cambia el equipo de la lista, pero el historial sigue al jugador.
PLAYER_VALUES = """
WITH production AS (
    SELECT p.season, p.game_id, p.franchise_id, p.nba_person_id, d.era, d.season_complete,
           CASE WHEN p.season_type = 'regular' THEN
               p.pts + p.trb + p.ast + p.stl + p.blk - (p.fga - p.fg) - (p.fta - p.ft) - p.tov
           END AS eff
    FROM fact_player_game p JOIN dim_season d USING (season)
    WHERE d.era >= 2
), previous AS (
    SELECT season + 1 AS season, nba_person_id, avg(eff) AS prior_eff
    FROM production WHERE season_complete AND eff IS NOT NULL
    GROUP BY season, nba_person_id
), roster AS (
    SELECT season, game_id, franchise_id, nba_person_id, false AS missing, eff
    FROM production WHERE era >= 3
    UNION ALL
    SELECT a.season, a.game_id, a.franchise_id, a.nba_person_id,
           a.category IN (SELECT unnest(?)), NULL
    FROM fact_player_game_absence a JOIN dim_season d USING (season)
    WHERE d.era >= 3
), contributions AS (
    SELECT r.season, r.game_id, r.franchise_id, r.nba_person_id, r.missing,
           (coalesce(sum(eff) OVER w, 0) + 10 * coalesce(prior_eff, 0))
             / (count(eff) OVER w + 10) AS value
    FROM roster r LEFT JOIN previous USING (season, nba_person_id)
    JOIN fact_game g USING (game_id)
    WINDOW w AS (PARTITION BY r.season, r.nba_person_id ORDER BY g.game_date::DATE
                 RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
)
"""

_ROTATION = PLAYER_VALUES + """
SELECT game_id, franchise_id, list_sum(max(value, 8) FILTER (WHERE NOT missing)) AS rotation
FROM contributions GROUP BY game_id, franchise_id
"""


def rotation_snapshots(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Ocho mayores EFF disponibles al cierre, con diez partidos de la regular anterior.

    Solo se excluyen las categorías de ABSENCES. Descanso, decisión técnica,
    motivo desconocido y la categoría `other` cuentan como disponibles.
    """
    return con.execute(_ROTATION, [ABSENCES]).df()
