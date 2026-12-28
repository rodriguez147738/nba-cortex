"""Plantillas de playoffs al corte. La primera predicción usa directamente el estado de v4."""

from dataclasses import dataclass, replace

import numpy as np

from src.ml.game_context import ABSENCES, PLAYER_VALUES
from src.ml.matchups import COLUMN, Matchups

# Cada jornada de playoffs es un corte común, incluso cuando un equipo no juega.
# Primero elegimos las cinco listas por franquicia. La aparición más reciente del
# jugador entre TODAS las franquicias decide tanto su equipo como su disponibilidad.
RECENT_LISTS = """,
cuts AS (
    SELECT DISTINCT season, game_date::DATE AS cutoff
    FROM fact_game JOIN dim_season USING (season)
    WHERE season_type = 'playoffs' AND era >= 3 AND season_complete
), recent AS (
    SELECT season, cutoff, game_id, franchise_id, team_abbr
    FROM cuts JOIN fact_team_game USING (season)
    WHERE game_date::DATE < cutoff
    QUALIFY row_number() OVER (
        PARTITION BY season, cutoff, franchise_id ORDER BY game_date DESC, game_id DESC
    ) <= 5
), appearances AS (
    SELECT c.*, lead(g.game_date::DATE) OVER (
        PARTITION BY c.season, c.nba_person_id ORDER BY g.game_date, g.game_id
    ) AS next_day
    FROM contributions c JOIN fact_game g USING (game_id)
), latest AS (
    SELECT season, cutoff, team_abbr, game_id, franchise_id, nba_person_id, value, missing
    FROM recent JOIN appearances USING (season, game_id, franchise_id)
    -- La aparición sigue vigente hasta el día de la siguiente, incluido el corte.
    WHERE next_day IS NULL OR next_day >= cutoff
)
"""

_EXPECTED = PLAYER_VALUES + RECENT_LISTS + """
SELECT season, cutoff, team_abbr,
       coalesce(list_sum(max(value, 8) FILTER (WHERE NOT missing)), 0) AS rotation,
       count(*) FILTER (WHERE missing) AS absences
FROM latest GROUP BY season, cutoff, team_abbr
"""


@dataclass(frozen=True)
class PlayoffCut[State]:
    current: State
    expected: State


def expected_rosters(con):
    rows = con.execute(_EXPECTED, [ABSENCES]).fetchall()
    result = {}
    for year, day, team, production, missing in rows:
        result.setdefault((year, np.datetime64(day)), {})[team] = (production, missing)
    return result


@dataclass
class PlayoffHistory:
    matchups: Matchups
    rosters: dict

    @classmethod
    def load(cls, con):
        return cls(Matchups.load(con), expected_rosters(con))

    def at(self, year, day):
        current = self.matchups.at(year, day)
        teams = self.rosters.get((year, current.date))
        if teams is None:
            return PlayoffCut(current, current)
        values = current.state.copy()
        for i, team in enumerate(current.teams):
            if team in teams:
                values[i, COLUMN["rotation"]], values[i, COLUMN["absences"]] = teams[team]
        return PlayoffCut(current, replace(current, state=values))
