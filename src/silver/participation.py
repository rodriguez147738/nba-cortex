"""Silver · evidencia independiente de participación para las filas de Eoin sin estadísticas (1997+).

Eoin trae una fila por jugador convocado. Si no tiene minutos ni estadísticas, Silver no sabe si el jugador jugó unos
segundos sin registrar nada o no jugó (revisión de Codex de la PR #3: 1.993 "ausentes" con sustituciones en pista,
Lakers–Grizzlies 0042200151). Esta tabla reúne, para esas filas, dos fuentes independientes:

- `in_pbp`: el jugador aparece en un evento **de pista** del jugada a jugada de Wyatt en ese partido (tiro, tiro
  libre, rebote, pérdida, falta personal, violación, sustitución o salto entre dos), cruzando por ID NBA. Las técnicas
  (también se pitan al banquillo), los tiempos muertos y las expulsiones no cuentan (Giannis 0022000695: lesionado,
  solo una técnica). Nulo si Wyatt no tiene el jugada a jugada de ese partido (2013 casi entero, 2024+).
- `zero_minutes`: Eoin anota 0 minutos (en vez de dejarlos vacíos). Hasta 2023, en las 9.336 filas sin comentario
  con jugada a jugada, todas las que tienen 0 minutos aparecen en pista y ninguna con minutos vacíos (revisión de
  Antigravity de la ronda 3): son los que jugaron unos segundos (Eddie House, 0040700306: 2 s). En 2026 Eoin pone
  también 0 minutos a 128 que no jugaron (hoopR y Basketball-Reference lo confirman): solo vale si hoopR no dice nada.
- `hoopr_played`: hoopR (box score de ESPN), en tres estados. `false` si `did_not_play` o si el jugador no sale en un
  box score de ESPN que deja fuera a los inactivos (todos los años salvo 2006-2012; si el nombre no
  cruza esa temporada, solo cuando el jugador no jugó ningún partido en ella); `true` si no es DNP y tiene minutos; nulo si no es DNP
  pero los minutos faltan (en 2006-2012 ESPN deja así tanto a DNP como a quien jugó menos de 30 s: no dice nada) o si
  no hay cruce. hoopR usa IDs de ESPN, así que el partido se identifica por fecha, lado de la pista y marcador de los
  dos equipos (sin traducir abreviaturas de ESPN) y el jugador, por nombre normalizado.

Reglas que aplican las tablas siguientes (revisiones de Codex y Antigravity de la PR #3). Sus resultados cuadran con
los partidos por temporada de Basketball-Reference (tests de datos):
- `player_games`: la fila sin comentario participa si `in_pbp`; o, si Wyatt no tiene ese partido (`in_pbp` nulo),
  si `hoopr_played` o, cuando hoopR no dice nada, si `zero_minutes`. Una fila con comentario de ausencia ("DNP - Coach's Decision") solo pasa a
  participación si el jugada a jugada lo ve en pista y ninguna otra fuente dice que no jugó (Shane Heal, 0029600280:
  sustitución anulada en el jugada a jugada de 1997).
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
# Temporadas en que el box score de ESPN incluye a los inactivos (14,4 jugadores por equipo y partido; el resto de
# años, 12-13: solo los convocados activos). Fuera de ellas, no salir en el box score es no haber jugado.
ESPN_LISTS_INACTIVES = (2006, 2012)
# Jugadores que ESPN y la NBA escriben distinto (nombre normalizado -> canónico, aplicado a las dos fuentes; el cruce
# es además por fecha y marcador, así que Kenyon Martin padre e hijo no se confunden)
NAME_ALIASES = {"kj martin": "kenyon martin", "isaac austin": "ike austin"}


def norm_name_sql(col: str) -> str:
    """Nombre comparable entre NBA y ESPN: sin acentos, puntuación ni sufijos (Jr., III)."""
    base = f"regexp_replace(lower(strip_accents({col})), '[^a-z ]', '', 'g')"
    return f"trim(regexp_replace(regexp_replace({base}, ' (jr|sr|ii|iii|iv|v)$', ''), ' +', ' ', 'g'))"


def _in_list(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def build_participation_evidence(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    con.register("name_aliases", pd.DataFrame({"alias": list(NAME_ALIASES), "canonical": list(NAME_ALIASES.values())}))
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
            SELECT p.game_id, p.nba_person_id, g.season, g.game_date, p.is_home,
                   COALESCE(na.canonical, {norm_name_sql('p.player_name')}) AS name_key,
                   CASE WHEN p.is_home THEN g.home_pts ELSE g.away_pts END AS team_pts,
                   CASE WHEN p.is_home THEN g.away_pts ELSE g.home_pts END AS opp_pts,
                   comment IS NULL OR TRIM(comment) = '' AS blank, p.minutes IS NOT NULL AS zero_minutes
            FROM p JOIN silver_games g USING (game_id)
            LEFT JOIN name_aliases na ON na.alias = {norm_name_sql('p.player_name')}
            WHERE g.season >= ? AND NOT ({PLAYED_SQL})
        ), active AS (
            -- jugadores con algún partido con estadísticas esa temporada
            SELECT DISTINCT g.season, p.nba_person_id
            FROM p JOIN silver_games g USING (game_id)
            WHERE g.season >= ? AND ({PLAYED_SQL})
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
        ), hoopr_rows AS (
            SELECT season, game_date, home_away = 'home' AS is_home, team_score, opponent_team_score,
                   COALESCE(na.canonical, {norm_name_sql('athlete_display_name')}) AS name_key,
                   -- sin minutos y sin marca de DNP, ESPN no dice si jugó: nulo, no "no jugó"
                   CASE WHEN did_not_play THEN FALSE WHEN minutes IS NOT NULL THEN TRUE END AS played
            FROM read_parquet({sql_path(HOOPR_PLAYER_BOX)}, union_by_name = true) r
            LEFT JOIN name_aliases na ON na.alias = {norm_name_sql('r.athlete_display_name')}
            WHERE did_not_play IS NOT NULL
        ), hoopr AS (
            SELECT game_date, is_home, team_score, opponent_team_score, name_key, BOOL_OR(played) AS hoopr_played
            FROM hoopr_rows GROUP BY game_date, is_home, team_score, opponent_team_score, name_key
        ), hoopr_games AS (
            -- partidos cuyo box score de ESPN deja fuera a los inactivos: no salir en él es no haber jugado
            SELECT DISTINCT game_date, is_home, team_score, opponent_team_score FROM hoopr_rows
            WHERE season NOT BETWEEN ? AND ?
        ), hoopr_names AS (
            -- nombres que ESPN escribe igual que la NBA esa temporada ("KJ Martin" o "Luigi Datome" no cruzan)
            SELECT DISTINCT season, name_key FROM hoopr_rows
        )
        -- una fila por jugador y partido (Eoin repite muy pocas): si alguna fuente vio jugar, jugó
        SELECT c.game_id, c.nba_person_id, BOOL_AND(c.blank) AS blank, BOOL_OR(c.zero_minutes) AS zero_minutes,
               BOOL_OR(CASE WHEN pg.game_id IS NULL THEN NULL ELSE pp.nba_person_id IS NOT NULL END) AS in_pbp,
               -- el jugador no sale en un box score de ESPN sin inactivos: no jugó (2026: Eoin le pone 0 minutos a
               -- 128 que no jugaron). En 2006-2012 ESPN lista también a los inactivos y no salir no dice nada; y
               -- tampoco si su nombre no cruza nunca esa temporada pese a haber jugado (ESPN lo escribe distinto:
               -- "Luigi Datome"). Quien no jugó ningún partido en la temporada no puede salir en ESPN: no jugó
               -- (Kyrie Irving, Haliburton 2026; revisiones finales de Codex y Antigravity de la PR #3)
               BOOL_OR(CASE WHEN h.name_key IS NOT NULL THEN h.hoopr_played
                            WHEN hg.game_date IS NOT NULL
                                 AND (hn.name_key IS NOT NULL OR ac.nba_person_id IS NULL) THEN FALSE
                       END) AS hoopr_played
        FROM cand c
        LEFT JOIN pbp_games pg ON pg.game_id = c.game_id
        LEFT JOIN pbp_people pp ON pp.game_id = c.game_id AND pp.nba_person_id = c.nba_person_id
                               AND pp.nba_person_id BETWEEN 1 AND ?
        LEFT JOIN hoopr h ON h.game_date = c.game_date AND h.is_home = c.is_home AND h.name_key = c.name_key
                         AND h.team_score = c.team_pts AND h.opponent_team_score = c.opp_pts
        LEFT JOIN hoopr_games hg ON hg.game_date = c.game_date AND hg.is_home = c.is_home
                                AND hg.team_score = c.team_pts AND hg.opponent_team_score = c.opp_pts
        LEFT JOIN hoopr_names hn ON hn.season = c.season AND hn.name_key = c.name_key
        LEFT JOIN active ac ON ac.season = c.season AND ac.nba_person_id = c.nba_person_id
        GROUP BY 1, 2
        """,
        [FIRST_EVIDENCE_SEASON, FIRST_EVIDENCE_SEASON, MIN_PBP_EVENTS, *ESPN_LISTS_INACTIVES, MAX_PERSON_ID],
    ).df()
    con.unregister("name_aliases")
    for c in ("zero_minutes", "in_pbp", "hoopr_played"):
        df[c] = df[c].astype("boolean")
    return df
