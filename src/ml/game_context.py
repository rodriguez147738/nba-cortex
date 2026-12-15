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


def schedule_strength(games: pd.DataFrame) -> pd.DataFrame:
    """SRS regularizado y margen reciente en cada fecha, incluso durante los playoffs.

    Resolvemos el mismo sistema de rivales que en team_strength con diez partidos
    ficticios de margen cero ante un rival medio para estabilizar calendarios cortos.
    """
    output = pd.DataFrame(0.0, index=games.index, columns=["srs", "recent_margin"])
    for _, season in games.groupby("season"):
        season = season.sort_values("game_date", kind="stable")
        _, day = np.unique(season.game_date, return_inverse=True)
        pairs = season[["home_franchise_id", "away_franchise_id"]].to_numpy()
        ids, teams = np.unique(pairs.ravel(), return_inverse=True)
        home, away = teams.reshape(-1, 2).T
        regular = season.season_type.eq("regular").to_numpy()
        margin = (season.home_pts - season.away_pts).to_numpy(dtype=float)
        # Cada encuentro modifica el sistema a partir del día siguiente.
        shape = (day.max() + 2, len(ids))
        meetings = np.zeros((*shape, len(ids)))
        points = np.zeros(shape)
        next_day = day[regular] + 1
        for team, rival, sign in [(home, away, 1), (away, home, -1)]:
            np.add.at(meetings, (next_day, team[regular], rival[regular]), 1)
            np.add.at(points, (next_day, team[regular]), sign * margin[regular])
        meetings = meetings.cumsum(axis=0)
        matrix = -meetings
        diagonal = np.arange(len(ids))
        matrix[:, diagonal, diagonal] = meetings.sum(axis=2) + 10
        srs = np.linalg.solve(matrix, points.cumsum(axis=0)[..., None])[..., 0]
        output.loc[season.index, "srs"] = srs[day, home] - srs[day, away]

        recent = np.zeros(len(season))
        for team in diagonal:
            side = (home == team).astype(int) - (away == team)
            played = regular & (side != 0)
            # game_features ordena por fecha e ID. El corte excluye toda la jornada.
            end = np.searchsorted(day[played], day, side="left")
            start = np.maximum(end - 10, 0)
            total = np.r_[0, (side[played] * margin[played]).cumsum()]
            recent += side * (total[end] - total[start]) / np.maximum(end - start, 1)
        output.loc[season.index, "recent_margin"] = recent
    return output


# La lista observada al cierre de un partido solo se usa en el siguiente.
# Un traspaso cambia el equipo de la lista, pero el historial sigue al jugador.
_ROTATION = """
WITH roster AS (
    SELECT p.season, p.game_id, p.franchise_id, p.nba_person_id, false AS missing,
           CASE WHEN p.season_type = 'regular' THEN
               p.pts + p.trb + p.ast + p.stl + p.blk - (p.fga - p.fg) - (p.fta - p.ft) - p.tov
           END AS efficiency
    FROM fact_player_game p JOIN dim_season d USING (season)
    WHERE d.era >= 3
    UNION ALL
    SELECT t.season, a.game_id, a.franchise_id, a.nba_person_id,
           a.category IN (SELECT unnest(?)), NULL
    FROM fact_player_game_absence a
    JOIN fact_team_game t USING (game_id, franchise_id)
    JOIN dim_season d ON d.season = t.season
    WHERE d.era >= 3
), contributions AS (
    SELECT r.game_id, r.franchise_id, r.missing,
           greatest(0, sum(efficiency) OVER w / (count(efficiency) OVER w + 5)) AS value
    FROM roster r JOIN fact_game g USING (game_id)
    WINDOW w AS (PARTITION BY r.season, nba_person_id ORDER BY g.game_date
                 RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
)
SELECT game_id, franchise_id,
       coalesce(sum(value) FILTER (WHERE missing), 0) AS missing_impact,
       list_sum(max(value, 8) FILTER (WHERE NOT missing)) AS rotation
FROM contributions GROUP BY game_id, franchise_id
"""


def rotation_snapshots(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Eficiencia por partido suavizada con cinco partidos de producción cero.

    La rotación se aproxima con los ocho mayores aportes disponibles. Se mantienen
    los jugadores con descanso, decisión técnica o motivo desconocido.
    """
    return con.execute(_ROTATION, [ABSENCES]).df()
