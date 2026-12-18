"""Diagnóstico de T-11b. Sensibilidad de la serie a retirar un jugador antes de J1."""

from dataclasses import replace

import numpy as np
import pandas as pd

from src.ml.game_context import ABSENCES
from src.ml.game_v5_features import PLAYER, PLAYER_LISTS
from src.ml.matchups import COLUMN
from src.ml.playoff_rosters import PlayoffCut
from src.ml.playoff_series import forecast

# Jugadores y series fijados antes de comparar los ajustes de v5.1.
CASES = (
    (1998, "CHI", 0, "jordami01"),
    (2016, "CLE", 0, "jamesle01"),
    (2018, "HOU", 1, "paulch01"),
    (2023, "DEN", 0, "jokicni01"),
    (2024, "BOS", 0, "tatumja01"),
)

# Las mismas dos listas que recibe el simulador, antes de limitar a ocho.
_SAMPLE = PLAYER_LISTS + """, targets AS (
    SELECT unnest(?) AS season, unnest(?) AS team_abbr, unnest(?)::DATE AS day
), previous_list AS (
    SELECT t.*, g.game_id, g.franchise_id
    FROM targets t JOIN fact_team_game g USING (season, team_abbr)
    WHERE g.game_date::DATE < t.day
    QUALIFY row_number() OVER (
        PARTITION BY t.season, t.team_abbr ORDER BY g.game_date DESC, g.game_id DESC
    ) = 1
)
SELECT l.season, t.team_abbr, l.cutoff IS NOT NULL AS future, d.player_id, d.player_name,
       l.value, m.net, m.game_score, m.bpm, m.inactive
FROM lists l JOIN metrics m USING (game_id, franchise_id, nba_person_id)
JOIN previous_list t USING (season, franchise_id)
LEFT JOIN dim_player d USING (nba_person_id)
WHERE (l.cutoff IS NULL AND l.list_id = t.game_id) OR l.cutoff = t.day
ORDER BY l.season, future, l.value DESC, l.nba_person_id
"""


def sample_lists(con, draws):
    cases = {}
    for year, team, depth, star in CASES:
        tie = next(t for t in draws[year] if t.depth == depth and team in (t.first.home, t.first.away))
        cases[year, team, star] = tie
    params = [ABSENCES, [y for y, _, _ in cases], [t for _, t, _ in cases],
              [str(t.first.day) for t in cases.values()]]
    return cases, con.execute(_SAMPLE, params).df()


def _remove(state, team, roster, player):
    """Entra el noveno por EFF. La fuerza histórica del equipo queda fija."""
    if player not in roster.player_id.values:
        return state
    eight = roster.loc[roster.player_id.ne(player)].head(8)
    i = state.teams.index(team)
    values = state.base.state.copy()
    values[i, COLUMN["absences"]] += 1
    values[i, COLUMN["rotation"]] = eight.value.sum()
    weights = eight.value.clip(lower=0)
    net = np.average(eight.net, weights=weights) if weights.sum() else 0
    extra = state.extra.copy()
    extra[i, -len(PLAYER):] = net, eight.game_score.nlargest(2).sum(), eight.bpm.max(), eight.inactive.sum()
    return replace(state, base=replace(state.base, state=values), extra=extra)


def _win(cut, tie, team):
    f = forecast(cut, tie.first.home, tie.first.away, tie.depth)
    return f.closed_form if team == f.home else 1 - f.closed_form


def sensitivity(cases, lists, models):
    rows = []
    for (year, team, star), tie in cases.items():
        sample = lists.loc[lists.season.eq(year) & lists.team_abbr.eq(team)]
        current = sample.loc[~sample.future]
        later = sample.loc[sample.future]
        if star not in current.head(8).player_id.values or star not in later.head(8).player_id.values:
            raise ValueError(f"{star} fuera de la rotación al corte de {year}")
        for player in [star, current.iloc[7].player_id]:
            row = {"Año": year, "Equipo": team, "Jugador": current.loc[current.player_id.eq(player), "player_name"].item()}
            for name, history in models.items():
                cut = history.at(year, tie.first.day)
                changed = PlayoffCut(_remove(cut.current, team, current, player),
                                     _remove(cut.expected, team, later, player))
                base, missing = _win(cut, tie, team), _win(changed, tie, team)
                if name == "v5.1":
                    row["Con jugador"] = base
                    row["Sin jugador"] = missing
                row[f"Δ pp {name}"] = 100 * (missing - base)
            rows.append(row)
    return pd.DataFrame(rows).set_index(["Año", "Equipo", "Jugador"]).round(4)
