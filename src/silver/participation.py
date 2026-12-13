"""Silver · evidencia independiente de participación para las filas de Eoin sin estadísticas (1997+).

Eoin trae una fila por jugador convocado. Si no tiene minutos ni estadísticas, Silver no sabe si el jugador jugó unos
segundos sin registrar nada o no jugó (revisión de Codex de la PR #3: 1.993 "ausentes" con sustituciones en pista,
Lakers–Grizzlies 0042200151). Esta tabla reúne, para esas filas, dos fuentes independientes:

- `in_pbp`: el jugador aparece en un evento **de pista** del jugada a jugada de Wyatt en ese partido (tiro, tiro
  libre, rebote, pérdida, falta personal, violación, sustitución o salto entre dos), cruzando por ID NBA. Las técnicas
  (también se pitan al banquillo), los tiempos muertos y las expulsiones no cuentan (Giannis 0022000695: lesionado,
  solo una técnica). Nulo si Wyatt no tiene el jugada a jugada de ese partido (2013 casi entero, 2024+).
- `hoopr_played`: hoopR (box score de ESPN) dice que jugó: `did_not_play = false` **y** minutos conocidos (en
  2006-2012 ESPN deja `did_not_play = false` con minutos nulos a miles de DNP). hoopR usa IDs de ESPN, así que el
  partido se identifica por fecha, lado de la pista y marcador de los dos equipos (sin traducir abreviaturas de ESPN)
  y el jugador, por nombre normalizado. Nulo si no hay cruce.

Reglas que aplican las tablas siguientes (revisiones de Codex y Antigravity de la PR #3):
- `player_games`: la fila participa si `in_pbp`; o, si Wyatt no tiene ese partido (`in_pbp` nulo), si la fila no
  tiene comentario y `hoopr_played`. El jugada a jugada, que es por ID, manda sobre hoopR.
- `player_game_absences`: una fila sin comentario solo es ausencia si se confirma que no jugó: `in_pbp = false` o,
  sin jugada a jugada, `hoopr_played = false`.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze, paths
from src.common.bronze import sql_path
from src.silver.games import PLAYED_SQL

FIRST_EVIDENCE_SEASON = 1997
# Partidos con jugada a jugada utilizable: con menos eventos el registro está incompleto
MIN_PBP_EVENTS = 100
PBP_FILE = paths.WYATT / "csv" / "play_by_play.csv"
HOOPR_PLAYER_BOX = paths.BRONZE_DIR / "hoopr_parquet" / "player_box" / "player_box_*.parquet"
MAX_PERSON_ID = 1_600_000_000  # los IDs de equipo (1610612xxx) también aparecen como "jugador" en eventos de equipo
# Eventos que prueban estar en pista (EVENTMSGTYPE de stats.nba.com): 1 canasta, 2 fallo, 3 tiro libre, 4 rebote,
# 5 pérdida, 6 falta, 7 violación, 8 sustitución, 10 salto entre dos. Fuera: 9 tiempo muerto, 11 expulsión,
# 12-13 inicio y fin de periodo, 18 revisión.
COURT_EVENTS = ("1", "2", "3", "4", "5", "6", "7", "8", "10")
# Faltas (tipo 6) que no prueban estar en pista: 11 técnica, 12 técnica no antideportiva, 16 doble técnica,
# 17 técnica de defensa ilegal (de equipo), 18 falta de equipo, 19 provocación, 25 técnica por exceso de tiempos
# muertos, 30 técnica de banquillo.
TECHNICAL_FOULS = ("11", "12", "16", "17", "18", "19", "25", "30")


def norm_name_sql(col: str) -> str:
    """Nombre comparable entre NBA y ESPN: sin acentos, puntuación ni sufijos (Jr., III)."""
    base = f"regexp_replace(lower(strip_accents({col})), '[^a-z ]', '', 'g')"
    return f"trim(regexp_replace(regexp_replace({base}, ' (jr|sr|ii|iii|iv|v)$', ''), ' +', ' ', 'g'))"


def _in_list(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def build_participation_evidence(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        WITH p AS (
            SELECT {bronze.gid('gameId')} AS game_id, CAST(personId AS BIGINT) AS nba_person_id,
                   TRIM(COALESCE(firstName, '') || ' ' || COALESCE(lastName, '')) AS player_name,
                   home = 1 AS is_home, comment,
                   TRY_CAST(numMinutes AS DOUBLE) AS minutes, points AS pts, fieldGoalsAttempted AS fga,
                   freeThrowsAttempted AS fta, reboundsOffensive AS orb, reboundsDefensive AS drb,
                   reboundsTotal AS trb, assists AS ast, steals AS stl, blocks AS blk, turnovers AS tov,
                   foulsPersonal AS pf, plusMinusPoints AS plus_minus
            FROM {bronze.eoin('PlayerStatistics')}
        ), cand AS (
            SELECT p.game_id, p.nba_person_id, g.game_date, p.is_home, {norm_name_sql('p.player_name')} AS name_key,
                   CASE WHEN p.is_home THEN g.home_pts ELSE g.away_pts END AS team_pts,
                   CASE WHEN p.is_home THEN g.away_pts ELSE g.home_pts END AS opp_pts,
                   comment IS NULL OR TRIM(comment) = '' AS blank
            FROM p JOIN silver_games g USING (game_id)
            WHERE g.season >= ? AND NOT ({PLAYED_SQL})
        ), pbp_all AS (
            SELECT {bronze.gid('game_id')} AS game_id, eventmsgtype, eventmsgactiontype,
                   player1_id, player2_id, player3_id
            FROM read_csv({sql_path(PBP_FILE)}, header=true, all_varchar=true)
            WHERE game_id IN (SELECT game_id FROM cand)
        ), pbp_games AS (
            SELECT game_id FROM pbp_all GROUP BY 1 HAVING COUNT(*) >= ?
        ), pbp_court AS (
            SELECT * FROM pbp_all
            WHERE eventmsgtype IN {_in_list(COURT_EVENTS)}
              AND NOT (eventmsgtype = '6' AND eventmsgactiontype IN {_in_list(TECHNICAL_FOULS)})
        ), pbp_people AS (
            SELECT DISTINCT game_id, TRY_CAST(TRY_CAST(pid AS DOUBLE) AS BIGINT) AS nba_person_id
            FROM pbp_court UNPIVOT (pid FOR slot IN (player1_id, player2_id, player3_id))
        ), hoopr AS (
            SELECT game_date, home_away = 'home' AS is_home, team_score, opponent_team_score,
                   {norm_name_sql('athlete_display_name')} AS name_key,
                   BOOL_OR(NOT did_not_play AND minutes IS NOT NULL) AS hoopr_played
            FROM read_parquet({sql_path(HOOPR_PLAYER_BOX)}, union_by_name = true)
            WHERE did_not_play IS NOT NULL
            GROUP BY ALL
        )
        -- una fila por jugador y partido (Eoin repite muy pocas): si alguna fuente vio jugar, jugó
        SELECT c.game_id, c.nba_person_id, BOOL_AND(c.blank) AS blank,
               BOOL_OR(CASE WHEN pg.game_id IS NULL THEN NULL ELSE pp.nba_person_id IS NOT NULL END) AS in_pbp,
               BOOL_OR(h.hoopr_played) AS hoopr_played
        FROM cand c
        LEFT JOIN pbp_games pg ON pg.game_id = c.game_id
        LEFT JOIN pbp_people pp ON pp.game_id = c.game_id AND pp.nba_person_id = c.nba_person_id
                               AND pp.nba_person_id BETWEEN 1 AND ?
        LEFT JOIN hoopr h ON h.game_date = c.game_date AND h.is_home = c.is_home AND h.name_key = c.name_key
                         AND h.team_score = c.team_pts AND h.opponent_team_score = c.opp_pts
        GROUP BY 1, 2
        """,
        [FIRST_EVIDENCE_SEASON, MIN_PBP_EVENTS, MAX_PERSON_ID],
    ).df()
    for c in ("in_pbp", "hoopr_played"):
        df[c] = df[c].astype("boolean")
    return df
