"""Panel de jugadores al cierre de cada partido de E3 y probabilidad de participación."""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Se prolonga cada observación hasta la siguiente aparición (también en otro
# equipo), como máximo veinte partidos. Los LEFT JOIN finales solo dan etiquetas.
_PANEL = """
WITH schedule AS (
    SELECT season, team_abbr, game_id, game_date::DATE AS day_played, season_type,
           row_number() OVER w AS n, lead(game_id) OVER w AS next_id,
           lead(season_type) OVER w AS next_phase, lead(game_id, 4) OVER w AS fourth_id
    FROM fact_team_game WHERE season = $year
    WINDOW w AS (PARTITION BY team_abbr ORDER BY game_date, game_id)
), prior AS (
    SELECT d.nba_person_id, s.mp / nullif(s.g, 0) AS mpg,
           s.bpm * s.mp / (s.mp + 500) AS bpm,
           p.net_plus_minus_per_100_poss * s.mp / (s.mp + 500) AS net
    FROM fact_player_season s JOIN dim_season USING (season)
    JOIN dim_player d USING (player_id)
    LEFT JOIN fact_player_season_pbp p USING (season, player_id, team_abbr)
    WHERE season_complete AND s.season_type = 'regular' AND s.is_season_total AND s.season = $year - 1
), boxes AS (
    SELECT p.season, p.game_id, p.team_abbr, p.nba_person_id, p.minutes,
           p.pts + p.trb + p.ast + p.stl + p.blk - (p.fga - p.fg) - (p.fta - p.ft) - p.tov AS eff,
           p.pts + .4*p.fg - .7*p.fga - .4*(p.fta-p.ft) + .7*p.orb + .3*p.drb
           + p.stl + .7*p.ast + .7*p.blk - .4*p.pf - p.tov AS score,
           p.ast, p.stl + p.blk AS stops,
           p.plus_minus - (t.pts-t.opp_pts)*p.minutes/48 AS relative_pm
    FROM fact_player_game p JOIN fact_team_game t USING (game_id, team_abbr)
    WHERE p.season BETWEEN $year - 1 AND $year AND p.season_type = 'regular'
), baseline AS (
    SELECT nba_person_id, avg(eff) AS old_eff, avg(score) AS old_score
    FROM boxes JOIN dim_season USING (season) WHERE season = $year - 1 AND season_complete GROUP BY ALL
), events AS (
    SELECT game_id, team_abbr, nba_person_id, minutes, 'played' AS reason
    FROM fact_player_game WHERE season = $year
    UNION ALL
    SELECT game_id, team_abbr, nba_person_id, NULL, category
    FROM fact_player_game_absence WHERE season = $year
), records AS (
    SELECT e.*, s.day_played, s.n, lead(s.day_played) OVER w AS until_day,
           max(s.n) FILTER (WHERE e.reason = 'played') OVER wt AS last_played,
           min(s.n) OVER wt AS first_seen, count(e.minutes) OVER wt AS appearances,
           sum(e.minutes) OVER wt AS team_minutes,
           (coalesce(sum(e.minutes) OVER w, 0) + 5*coalesce(mpg, 0))/(count(e.minutes) OVER w + 5) AS role_mp,
           (coalesce(sum(eff) OVER w, 0)+10*coalesce(old_eff, 0))/(count(eff) OVER w + 10) AS value,
           (coalesce(sum(score) OVER w, 0)+10*coalesce(old_score, 0))/(count(score) OVER w + 10) AS game_score,
           coalesce(bpm, 0) AS bpm, coalesce(net, 0) AS net,
           coalesce(sum(b.minutes) OVER w, 0) AS mp,
           coalesce(sum(score) OVER w, 0) AS production,
           coalesce(sum(ast) OVER w, 0) AS assists,
           coalesce(sum(stops) OVER w, 0) AS defensive,
           coalesce(sum(relative_pm) OVER w, 0) AS relative_pm
    FROM events e JOIN schedule s USING (game_id, team_abbr)
    LEFT JOIN boxes b USING (season, game_id, team_abbr, nba_person_id)
    LEFT JOIN baseline USING (nba_person_id) LEFT JOIN prior USING (nba_person_id)
    WINDOW w AS (PARTITION BY e.nba_person_id ORDER BY s.day_played, s.game_id),
           wt AS (PARTITION BY e.nba_person_id, e.team_abbr ORDER BY s.day_played, s.game_id)
), roster AS (
    SELECT s.*, r.nba_person_id, r.role_mp, r.value, r.game_score, r.bpm, r.net,
           r.mp, r.production, r.assists, r.defensive, r.relative_pm,
           IF(r.n = s.n, r.reason, 'unlisted') AS reason,
           s.n - coalesce(r.last_played, r.first_seen - 1) AS streak,
           coalesce(r.team_minutes, 0)/(s.n - r.first_seen + 1) AS usual,
           r.appearances/(s.n - r.first_seen + 1) AS attendance
    FROM records r JOIN schedule s ON s.team_abbr = r.team_abbr AND s.n BETWEEN r.n AND r.n + 19
    WHERE r.until_day IS NULL OR s.day_played < r.until_day
)
SELECT r.*, d.player_id, a.game_id IS NOT NULL AS next_played, f.game_id IS NOT NULL AS fourth_played
FROM roster r LEFT JOIN dim_player d USING (nba_person_id)
LEFT JOIN fact_player_game a ON (r.next_id, r.team_abbr, r.nba_person_id) = (a.game_id, a.team_abbr, a.nba_person_id)
LEFT JOIN fact_player_game f ON (r.fourth_id, r.team_abbr, r.nba_person_id) = (f.game_id, f.team_abbr, f.nba_person_id)
ORDER BY r.team_abbr, r.day_played, r.value DESC, r.nba_person_id
"""


def panel(con, year):
    return con.execute(_PANEL, {"year": int(year)}).df()

# Separar la transición liga → postemporada de una ausencia entre dos partidos
# de playoffs evita tratar el descanso del último día como baja indefinida.
_REASONS = ("played", "rest", "coach_decision", "suspension", "personal", "not_with_team",
            "injury_illness", "unlisted", "unknown", "other")


def groups(rows, postseason):
    role = np.digitize(rows.role_mp, [10, 20, 30])
    run = np.digitize(rows.streak, [1, 2, 3, 6])
    reason = pd.Categorical(rows.reason, categories=_REASONS).codes.astype(int)
    reason[reason < 0] = len(_REASONS) - 1
    phase = np.where(postseason, np.where(rows.season_type.eq("regular"), 1, 2), 0)
    # Cuando escasean las observaciones, compartir información primero entre
    # jugadores de rotación y después entre motivos con la misma racha.
    coarse = (phase * 2 + (role >= 2)) * 5 + run
    medium = coarse * len(_REASONS) + reason
    fine = (medium * 4 + role) * 2 + (rows.attendance.to_numpy() >= .65)
    return coarse, medium, fine


@dataclass
class Participation:
    """Frecuencias suavizadas, entrenadas únicamente al cerrar una temporada."""

    counts: dict = field(default_factory=dict)

    def estimate(self, rows, *, postseason, horizon=1):
        p = np.where(rows.streak.eq(0), .90, .35)
        for level, key in enumerate(groups(rows, postseason)):
            data = self.counts.get((horizon, level))
            if data is not None:
                successes, total = data[:, key]
                p = (successes + 10 * p) / (total + 10)
        return p

    def observe(self, rows):
        keys = groups(rows, rows.next_phase.ne("regular").fillna(False))
        # Para h=4 el destino tiene que existir. En los dos horizontes la
        # fase describe el próximo partido, no el destino de la simulación.
        for h, prefix in [(1, "next"), (4, "fourth")]:
            valid = rows[f"{prefix}_id"].notna().to_numpy()
            y = rows[f"{prefix}_played"].to_numpy()
            for level, key in enumerate(keys):
                size = 3 * 2 * 5 * len(_REASONS) * 4 * 2
                data = self.counts.setdefault((h, level), np.zeros((2, size)))
                data[0] += np.bincount(key[valid & y], minlength=size)
                data[1] += np.bincount(key[valid], minlength=size)
