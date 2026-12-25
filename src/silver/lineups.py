"""Silver · quintetos en pista por tramo de partido, desde 1996-97 (T-38). Base del RAPM (T-39).

Un **tramo** es un trozo de partido sin cambios en pista: se corta en cada tanda de sustituciones (las que van seguidas,
sin ninguna otra jugada entre ellas, y en el mismo instante: si entre dos cambios con el reloj parado hay un tiro libre,
o el reloj es distinto, son dos tandas) y al final de cada periodo. Los tramos sin duración, puntos ni posesiones se
descartan, y dos tramos seguidos del mismo periodo con los mismos diez jugadores se unen.

Fuente: el jugada a jugada de Eoin Moore (`PlayByPlay.parquet`), en dos formatos según el partido:
- **Antiguo** (stats.nba.com v2, hasta parte de 2019-20; orden: `actionId`, porque con `actionNumber` el marcador
  retrocede en ~1 de cada 20 partidos). Una fila por cambio, con el ID de quien sale. Quien entra se toma de Wyatt,
  que numera las jugadas igual (se exige que coincida quien sale), igual que las asistencias, tapones, robos y faltas
  recibidas. A Wyatt le falta ~1 de cada 10 partidos de cada temporada, además de los playoffs de 2000, 2002 y 2006 y
  la regular de 2013: ahí, quien entra sale del nombre de la descripción ("SUB: Miles FOR S. Hill") buscado en la
  plantilla del equipo en ese partido y, si el nombre no basta (cambio de nombre, como Kanter → Enes Freedom, o dos
  jugadores con ese apellido, como los gemelos Morris), de quién no estaba en pista y aparece después (ver
  `resolve_by_evidence`).
- **Moderno** (v3; orden: `orderNumber`): una fila por jugador que entra o sale, con su ID. A principios de 2019-20
  (y en algunos partidos de la burbuja) hay una sola fila por cambio, como en el antiguo, con quien entra en
  `subsInPersonId` o, si falta, en Wyatt o en la descripción ("O'Neale replaced by Ingles"). Desde 2024-25 algunas
  jugadas de equipo traen el equipo en `playerteamId` y no en `teamId`; desde 2025-26 el tiro desesperado sobre la
  bocina viene como `heave` (un tiro de campo).
Once partidos de 2019-20 incompletos en Eoin (nueve cortados a medias, como el quinto de la final del Este,
`0041900305`; `0021900094`, con los cambios mal anotados, y el play-in `0051900111`, que no está) salen del jugada a
jugada de stats.nba.com, en el formato antiguo (T-47; `src/ingestion/download_nba_pbp.py`, ver `pbp_source`).
Solo se reconstruyen los partidos de `silver.games` con sustituciones y cuyo marcador final cuadra con el del partido.
Los que quedan con algún quinteto imposible (que no es de cinco, o con un jugador en los dos equipos: un cambio que no
se puede resolver) se descartan.

**Rotación oficial**: de cada partido de playoffs y play-in, y de los de temporada regular que se hayan descargado
(T-44), se usan la rotación de stats.nba.com (`GameRotation`: cada entrada y salida de cada jugador, en décimas de
segundo, con su +/- en ese rato) y sus posesiones oficiales (`BoxScoreAdvancedV3`), que descarga
`src/ingestion/download_nba_rotations.py` (Bronze `nba_api_games/`). Si
la rotación es coherente (cinco jugadores distintos por equipo en todo momento, de principio a fin; ver
`rotation_games`), se hace una segunda versión del partido en la que el quinteto de cada tramo sale de ella, en el
centro del tramo, y no de las sustituciones del jugada a jugada, que siguen dando los cortes, los puntos y las
posesiones, y se queda la versión que mejor valida (si empatan, la de la rotación; la rotación también tiene algún error
suelto): un cambio que no se puede resolver ya no hace perder el partido. Los tramos sin duración entre tandas de
cambios del mismo instante, que la rotación da todas a la vez, salen de los cambios del jugada a jugada, tanda a tanda,
desde el quinteto oficial de justo antes hasta el de justo después (ver `_zero_lineups`): así se conserva quien entra,
juega y sale con el reloj parado. Los puntos que caen en el instante de un cambio (p. ej., los tiros libres lanzados
tras él) pueden ir a cualquiera de los tramos que se tocan en ese instante: van a aquel con el que el +/- de cada
jugador en cada rato se acerca más al oficial (ver `official_credit`). Los ratos de 0 s de la rotación (algunos traen
+/-) cuentan en la suma de su +/- y en ese reparto, y confirman los cambios de su instante, pero no sirven para saber
quién está en pista en un tramo con duración. Si falta un cambio en el jugada a jugada, el tramo no se corta ahí y los
minutos no cuadran con ningún quinteto (en `0042200116`, Derrick White sale a los 339 s y no hay ningún cambio anotado
hasta los 370 s): una tercera versión corta también en los cambios oficiales sin ninguna tanda del jugada a jugada a
1 s o menos (ver `official_cuts`), y solo se usa si valida mejor que las otras dos. Sin la descarga de playoffs y
play-in la reconstrucción falla en lugar de seguir sin ella, porque sus quintetos saldrían peor sin que nada lo dijera
(ver `official_games`). La de temporada regular es opcional, y su rotación solo se prueba en los partidos en los que el
jugada a jugada no pasa las dos validaciones: en los demás sale lo mismo (tramos idénticos en 4.005 de los 4.006
partidos ya validados que se compararon, y en playoffs, en 2.376 de 2.378).

**Titulares de cada periodo**: quien aparece en una jugada de pista (tiro, tiro libre, rebote, pérdida, falta que no es
técnica, violación, salto, robo, tapón, asistencia o falta recibida) o sale antes de haber entrado. Si faltan (un
titular que juega el periodo entero sin registrar nada), se completan con los jugadores del equipo sin jugadas ni
cambios en ese periodo a los que el box score les atribuye ese periodo entero de minutos sin explicar.

**Marcador**: la suma de lo que vale cada jugada anotada (1, 2 o 3), si da el resultado final de los dos equipos (todos
los partidos menos 7; ver `score_by_value`). Si no (faltan jugadas en origen), el máximo hasta cada jugada del marcador
que traen las jugadas anotadas: las demás filas (inicio y fin de periodo, cambios, revisiones) traen a veces un marcador
atrasado, y dos canastas seguidas pueden venir en orden inverso; con el máximo nunca baja.

**Puntos**: lo que sube ese marcador en las jugadas del tramo (nunca negativos). Los tiros libres son del tramo en el que
se cometió la falta que los provoca, aunque haya cambios antes de lanzarlos: es el criterio del +/- oficial (ver
`credit_segments`; en los partidos con rotación oficial, el reparto de los puntos que caen en un cambio sigue el suyo).
`home_score_start`/`away_score_start` suman los puntos apuntados a los tramos anteriores: no siempre son el marcador del
instante en que empieza el tramo (si quedan tiros libres de una falta anterior al cambio, ya están sumados).

**Posesiones** (de ataque, por equipo): las que se cierran en el tramo. Cierran una posesión la canasta (salvo que la
siga su tiro libre adicional, aunque haya una pérdida del mismo equipo en medio: entonces la cierra el adicional), el
último tiro libre de una tanda si entra, el rebote defensivo justo después de un fallo vivo (tiro de campo o último
tiro libre; no tras otro rebote, una canasta o un tiro libre técnico) y la pérdida, salvo la del equipo cuya posesión
acaba de cerrar un rebote defensivo en el mismo instante (violación de posesión anotada como rebote de equipo y
pérdida: es el mismo final) y la que va en la misma parada justo después de un tiro libre normal o de la canasta del
mismo equipo, o justo antes de su tiro libre normal si la falta del rival que lo provoca va antes, cuando esa tanda ya
cierra la posesión de otra forma (violación de carril o interferencia del que lanza con el último tiro libre anotado,
o fallado y con el rebote del rival, o que anula el adicional de una canasta: es el mismo final; si nada más cierra la
tanda, la cierra ella, salvo que la tanda siga: último tiro libre fallado, rebote ofensivo del mismo equipo y jugada
suya después). Un fallo vivo al que sigue una jugada del rival (tiro, tiro libre no técnico o pérdida) sin rebote en
medio, porque falta en origen o viene desordenado, también la cierra, salvo si la última posesión cerrada ya era de ese
equipo. Una tanda acaba en el último de los tiros libres normales seguidos del mismo equipo en la misma
parada, si alguno es "N de N": resuelve la numeración contradictoria de origen ("1 de 1" y "2 de 2" tras una violación
de carril, "1 de 2", "2 de 2" y otro "1 de 2", "2 de 2" antes de "1 de 2"). Si ninguno lo es ("1 de 2" dos veces, o
falta el último tras una violación de carril sin pérdida o una doble violación con salto), la cierra el último tiro
libre normal del equipo en la parada si la siguiente jugada es del rival y la última posesión cerrada no era ya suya (el
adicional de una canasta, mal numerado). Los tiros libres normales del formato moderno sin numerar se numeran por su
orden en la parada. No cierran nada los tiros libres técnicos, el rebote de equipo que sigue en el mismo instante a un
técnico fallado o a un tiro libre normal fallado que no es el último ("1 de 2"; bola muerta: no cuenta como jugada) ni
los tiros libres que conservan la posesión: flagrante, clear path y falta táctica en
transición siempre; falta lejos del balón, de saque y puñetazo solo con un tiro libre (con dos son faltas normales en
bonus; ver `RETAIN_ONE_SHOT_FOULS`). El formato moderno lo dice en la fila del tiro libre y el antiguo, a veces solo
en la de la falta: en el antiguo, una falta "Clear Path" cuyos tiros libres no lo dicen solo conserva la posesión con
un tiro libre (con dos, el rival ataca después en el 91 % de las tandas). Límite conocido de 2026-27 (temporada en
curso, que no se usa en los modelos): el tiro libre moderno a menudo no trae el descriptor de su falta (técnica de
tres segundos defensivos o *flopping*, falta táctica en transición o lejos del balón) y cuenta como normal; en una
revisión de la PR #18 sumaba ~58 posesiones de más en 49 partidos validados. La posesión de una tanda de tiros libres va
con sus puntos (al tramo de la falta o, en la versión de la rotación oficial, al que les dé `official_credit`), también
si el último se falla y la cierra el rebote defensivo del rival o si la cierra una violación de carril del equipo que
lanza, anotada como pérdida en la misma parada, con o sin un rebote de equipo en medio (ver `possession_credit`). Al
final del periodo se cierra la posesión abierta solo si tuvo alguna jugada (un fallo, un rebote ofensivo o un tiro libre anotado que no la cierra), y no con un
tiro libre normal si la última posesión cerrada ya era de ese equipo (filas desordenadas). Las jugadas de equipo de
Charlotte de 1996-97 a 2001-02 traen el ID antiguo de la franquicia (ver `TEAM_ID_ALIASES`).

**Validación** (por partido, la misma en todos sus tramos):
- `game_validated`: cada jugador suma en sus tramos los minutos del box score (±1 min; Eoin los da truncados a minutos
  enteros hasta 2023-24) y exactamente su +/- (en los partidos con rotación oficial vale también que todos cuadren con
  la suma de su +/- oficial: la NBA no siempre reparte igual en la rotación y en el box score los puntos que caen en un
  cambio, y cada uno tiene a veces algún error suelto); ningún jugador en pista falta en el box score, ningún cambio es
  imposible (sale quien no está o entra quien ya está), en la versión de la rotación ningún cambio oficial cae a mitad
  de un tramo (en la del jugada a jugada no se mira: sus cambios pueden ir unos segundos desplazados respecto a los
  oficiales), nadie aparece en una jugada de pista (como autor, asistente, taponador,
  ladrón, quien recibe la falta o disputa el salto) sin estar en el quinteto de su equipo, salvo en el instante de un
  cambio (ver `off_lineup_games`), y nadie sigue en pista después de su expulsión (ver `ejected_on_court_games`).
- `possessions_validated`: se cumplen las dos condiciones: las posesiones de cada equipo difieren como mucho un
  `POSS_TOLERANCE` (8 %, incluido) de sus posesiones oficiales o, si no las hay (temporada regular), de la estimación
  del box score del equipo (tiros de campo − rebotes ofensivos + pérdidas + 0,44 · tiros libres), y el total de los dos
  equipos en el partido difiere como mucho en tantas posesiones como periodos se jugaron (no se mira cada periodo por
  separado). En 2021-22
  se cuentan ~2 por equipo y partido (~2 %) menos que los cambios de la columna `possession` del formato moderno; unas
  tres cuartas partes de esa diferencia son rachas de esa columna sin ninguna jugada (solo tiempos muertos, cambios o
  el final del periodo).
"""
from __future__ import annotations

import re
import time
import unicodedata
from collections import defaultdict
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from src.common import bronze, paths
from src.common.bronze import sql_path

FIRST_LINEUP_SEASON = 1997
EOIN_PBP = paths.EOIN / "PlayByPlay.parquet"
WYATT_PBP = paths.WYATT / "csv" / "play_by_play.csv"
MAX_PERSON_ID = 1_600_000_000  # los IDs de equipo (1610612xxx) también aparecen como "jugador" en jugadas de equipo
# Jugadas de equipo con el ID antiguo de la franquicia: en 1996-97 a 2001-02, las de los Charlotte Hornets traen el
# 1610612740 (hoy New Orleans), y `silver.games` les da el 1610612766 (Charlotte). Es el único caso en todo Bronze
# (7.770 jugadas en 495 partidos); sin él, sus rebotes de equipo y pérdidas de equipo se quedan sin equipo
TEAM_ID_ALIASES = {1610612740: 1610612766}
PERIOD_SECONDS = 720
OVERTIME_SECONDS = 300
MINUTES_TOLERANCE = 60  # segundos: Eoin da minutos enteros hasta 2023-24
FILL_TOLERANCE = 90  # segundos de margen para dar a un titular silencioso un periodo entero sin explicar
POSS_TOLERANCE = 0.08  # diferencia relativa máxima con las posesiones oficiales o la estimación del box score
TIME_EPS = 0.01  # segundos: los instantes de la rotación oficial (décimas) y del jugada a jugada se comparan con margen
CUT_TOLERANCE = 1.0  # segundos: un cambio oficial a esta distancia o menos de una tanda del jugada a jugada es ella
# Faltas técnicas de Wyatt (EVENTMSGACTIONTYPE) que no prueban estar en pista (ver participation.py)
TECHNICAL_FOULS = ("11", "12", "16", "17", "18", "19", "25", "30")
# Tiros libres que conservan la posesión. Moderno: el `descriptor` del tiro libre; antiguo: el `subType` del tiro libre
# (flagrante, clear path) o, si no lo dice, el de la falta que lo provoca. Las faltas lejos del balón, de saque y clear
# path del formato antiguo solo la conservan con un tiro libre: con dos son faltas normales en bonus (el siguiente
# ataque es del mismo equipo en 75-91 % de las tandas de uno y en 9-14 % de las de dos; ver la PR #18). El puñetazo va
# con ellas por la regla de su época (1 tiro libre y posesión): solo hay 2 tandas medidas
RETAIN_DESCRIPTORS = ("flagrant", "clear-path", "clearpath", "transition take")
RETAIN_ONE_SHOT_DESCRIPTORS = ("away-from-play", "awayfromplay")
RETAIN_FOULS = ("Flagrant Type 1", "Flagrant Type 2")
RETAIN_ONE_SHOT_FOULS = ("Inbound", "Away From Play", "Clear Path", "Punching")
SIDES = ("home", "away")


def period_start(period):
    """Segundos de partido transcurridos al empezar el periodo (4 de 12 minutos y prórrogas de 5)."""
    p = np.asarray(period)
    return np.where(p <= 4, (p - 1) * PERIOD_SECONDS, 4 * PERIOD_SECONDS + (p - 5) * OVERTIME_SECONDS)


def period_end(period):
    p = np.asarray(period)
    return period_start(p) + np.where(p <= 4, PERIOD_SECONDS, OVERTIME_SECONDS)


# ---------------------------------------------------------------------------------------------------------------------
# Lectura de Bronze
# ---------------------------------------------------------------------------------------------------------------------

def _pid(col: str) -> str:
    return f"TRY_CAST(TRY_CAST({col} AS DOUBLE) AS BIGINT)"


def register_wyatt(con: duckdb.DuckDBPyConnection) -> None:
    """Tabla temporal `wyatt_pbp` con los participantes de Wyatt (formato antiguo, con los tres jugadores)."""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE wyatt_pbp AS
        SELECT {bronze.gid('game_id')} AS game_id, CAST(eventnum AS BIGINT) AS event_num,
               CAST(eventmsgtype AS INTEGER) AS msg, eventmsgactiontype AS action_type,
               {_pid('player1_id')} AS p1, {_pid('player2_id')} AS p2, {_pid('player3_id')} AS p3
        FROM read_csv({sql_path(WYATT_PBP)}, header=true, all_varchar=true)
        WHERE eventmsgtype IN ('1', '2', '5', '6', '8', '10') AND SUBSTR({bronze.gid('game_id')}, 3, 1) IN ('2', '4', '5')
        -- un número de jugada repetido no se puede cruzar con seguridad
        QUALIFY COUNT(*) OVER (PARTITION BY {bronze.gid('game_id')}, eventnum) = 1
    """)


_P, _O = PERIOD_SECONDS, OVERTIME_SECONDS
_ELAPSED = (
    f"CASE WHEN period <= 4 THEN (period - 1) * {_P} ELSE 4 * {_P} + (period - 5) * {_O} END"
    f" + CASE WHEN period <= 4 THEN {_P} ELSE {_O} END"
    r" - (COALESCE(TRY_CAST(regexp_extract(clock, 'PT(\d+)M', 1) AS INTEGER), 0) * 60"
    r" + COALESCE(TRY_CAST(regexp_extract(clock, 'M([\d.]+)S', 1) AS DOUBLE), 0))"
)

_KIND = """CASE
    -- 'heave': tiro desesperado sobre la bocina, que desde 2025-26 viene aparte (siempre fallado)
    WHEN atype IN ('Made Shot', 'Missed Shot', '2pt', '3pt', 'heave') THEN 'fg'
    WHEN atype IN ('Free Throw', 'freethrow') THEN 'ft'
    WHEN atype IN ('Rebound', 'rebound') THEN 'reb'
    -- incluye "Yue No Turnover (P1.T14)": en el formato antiguo es una pérdida sin tipo (suma en el box score)
    WHEN atype IN ('Turnover', 'turnover') THEN 'tov'
    WHEN atype IN ('Foul', 'foul') THEN 'foul'
    WHEN atype IN ('Substitution', 'substitution') THEN 'sub'
    WHEN atype IN ('Violation', 'violation', 'Jump Ball', 'jumpball', 'steal', 'block') THEN 'court'
    -- el expulsado no puede seguir en pista (ver `ejected_on_court_games`)
    WHEN atype IN ('Ejection', 'ejection') THEN 'ejection'
    ELSE 'other' END"""


def pbp_source() -> str:
    """Consulta con todas las jugadas de Bronze: las de Eoin y, en los partidos que hay en `play_by_play.parquet` de
    `nba_api_games/` (`download_nba_pbp.py`), las de stats.nba.com en lugar de las suyas, incompletas o que faltan.
    Las columnas que no trae la NBA (asistente, `subsInPersonId`...) quedan nulas, como en el formato antiguo de Eoin."""
    eoin, nba = f"read_parquet({sql_path(EOIN_PBP)})", paths.NBA_API_GAMES / "play_by_play.parquet"
    if not nba.exists():
        return f"SELECT * FROM {eoin}"
    return (f"SELECT * FROM {eoin} WHERE {bronze.gid('gameId')} NOT IN "
            f"(SELECT gameId FROM read_parquet({sql_path(nba)})) "
            f"UNION ALL BY NAME SELECT * FROM read_parquet({sql_path(nba)})")


def load_season(con: duckdb.DuckDBPyConnection, season: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Jugadas normalizadas de una temporada (una fila por jugada, en orden) y participantes adicionales
    (`game_id, seq, person`). Requiere la vista `silver_games` y la tabla `wyatt_pbp` (register_wyatt)."""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE pbp_season AS
        WITH g AS (SELECT game_id FROM silver_games WHERE season = ?),
        r AS (
            SELECT {bronze.gid('gameId')} AS game_id, CAST(period AS INTEGER) AS period, TRIM(actionType) AS atype,
                   TRIM(COALESCE(subType, '')) AS sub_type, LOWER(TRIM(COALESCE(descriptor, ''))) AS descriptor,
                   COALESCE(description, '') AS description, clock, CAST(actionNumber AS BIGINT) AS event_num,
                   COALESCE(CAST(orderNumber AS BIGINT), CAST(actionId AS BIGINT)) AS ord,
                   -- desde 2024-25 `teamId` puede venir vacío y el equipo, en `playerteamId`
                   COALESCE(TRY_CAST(teamId AS BIGINT), TRY_CAST(playerteamId AS BIGINT)) AS team_raw,
                   TRY_CAST(personId AS BIGINT) AS person_raw,
                   scoreHome AS score_home, scoreAway AS score_away, COALESCE(shotResult, '') AS shot_result,
                   TRY_CAST(assistPersonId AS BIGINT) AS ast_id, TRY_CAST(blockPersonId AS BIGINT) AS blk_id,
                   TRY_CAST(foulDrawnPersonId AS BIGINT) AS fd_id, TRY_CAST(jumpBallWonPersonId AS BIGINT) AS jw_id,
                   TRY_CAST(jumpBallLostPersonId AS BIGINT) AS jl_id, TRY_CAST(subsInPersonId AS BIGINT) AS subs_in_id
            FROM ({pbp_source()})
            WHERE {bronze.gid('gameId')} IN (SELECT game_id FROM g) AND period IS NOT NULL
        )
        SELECT *, BOOL_OR(atype = 'substitution') OVER (PARTITION BY game_id) AS v3,
               -- una fila por jugador que entra o sale; si no, una fila por cambio (quien entra, por nombre)
               BOOL_OR(atype = 'substitution' AND sub_type = 'in') OVER (PARTITION BY game_id) AS paired,
               ROW_NUMBER() OVER (PARTITION BY game_id ORDER BY period, ord, event_num) AS seq,
               {_KIND} AS kind
        FROM r WHERE ord IS NOT NULL
    """, [season])
    events = con.execute(f"""
        WITH f0 AS (
            SELECT p.*, {_ELAPSED} AS elapsed,
                   CASE WHEN team_raw > 0 THEN team_raw WHEN person_raw > {MAX_PERSON_ID} THEN person_raw END AS team,
                   CASE WHEN person_raw BETWEEN 1 AND {MAX_PERSON_ID} THEN person_raw END AS person,
                   TRY_CAST(regexp_extract(sub_type, '(\\d+) ?of ?\\d+', 1) AS INTEGER) AS ft_n,
                   TRY_CAST(regexp_extract(sub_type, '\\d+ ?of ?(\\d+)', 1) AS INTEGER) AS ft_of,
                   kind = 'foul' AND CASE WHEN v3 THEN sub_type = 'technical'
                                               AND descriptor NOT IN ('defensive-3-second', 'defensive3second')
                                          ELSE sub_type ILIKE '%technical%' END AS technical_foul,
                   CASE WHEN kind = 'fg' THEN atype = 'Made Shot' OR shot_result LIKE '%Made%'
                        WHEN kind = 'ft' THEN CASE WHEN v3 THEN shot_result LIKE '%Made%'
                                                   -- con sus puntos ("(8 PTS)"); un centenar de fallados no trae
                                                   -- ni eso ni "MISS" ("Free Throw 2 of 2", y después el rebote)
                                                   ELSE regexp_matches(description, '\\(\\d+ PTS\\)') END END AS made
            FROM pbp_season p
        ),
        -- moderno: unos pocos tiros libres normales sin numerar ("Free Throw shot"); su número y el tamaño de la tanda
        -- salen de su orden entre los del mismo jugador en la misma parada. En el antiguo, sin numerar son 'retain'
        u AS (
            SELECT *, v3 AND kind = 'ft' AND ft_of IS NULL AND sub_type NOT ILIKE '%technical%'
                      AND descriptor <> 'technical' AS unnumbered
            FROM f0
        ),
        f AS (
            SELECT * EXCLUDE (unnumbered) REPLACE (
                       CASE WHEN unnumbered THEN ROW_NUMBER() OVER (PARTITION BY game_id, period, clock, person, unnumbered
                                                                    ORDER BY seq) ELSE ft_n END AS ft_n,
                       CASE WHEN unnumbered THEN COUNT(*) OVER (PARTITION BY game_id, period, clock, person, unnumbered)
                            ELSE ft_of END AS ft_of)
            FROM u
        )
        SELECT f.game_id, f.period, f.seq, f.v3, f.paired, f.elapsed, f.kind, f.made,
               f.team, f.person,
               CASE WHEN kind = 'sub' AND (NOT paired OR sub_type = 'out') THEN f.person END AS sub_out,
               -- una fila por cambio: quien entra viene en la propia fila (principios de 2019-20) o en Wyatt
               CASE WHEN kind = 'sub' AND paired AND sub_type = 'in' THEN f.person
                    WHEN kind = 'sub' AND NOT paired
                    THEN COALESCE(CASE WHEN subs_in_id BETWEEN 1 AND {MAX_PERSON_ID} THEN subs_in_id END,
                                  CASE WHEN w.p2 BETWEEN 1 AND {MAX_PERSON_ID} THEN w.p2 END) END AS sub_in,
               -- "SUB: Miles FOR S. Hill" o, a principios de 2019-20, "[UTA] substitution O'Neale replaced by Ingles"
               CASE WHEN kind = 'sub' AND NOT paired
                    THEN COALESCE(NULLIF(regexp_extract(description, '^SUB: (.+) FOR ', 1), ''),
                                  NULLIF(trim(regexp_extract(description, 'replaced by (.+)$', 1)), '')) END AS sub_in_name,
               ft_n, ft_of,
               CASE WHEN kind <> 'ft' THEN NULL
                    WHEN sub_type ILIKE '%technical%' OR descriptor = 'technical' THEN 'technical'
                    WHEN ft_of IS NULL OR sub_type ILIKE '%flagrant%' OR sub_type ILIKE '%clear path%'
                         OR list_contains(?, descriptor) OR (ft_of = 1 AND list_contains(?, descriptor)) THEN 'retain'
                    ELSE 'normal' END AS ft_type,
               -- falta que se castiga con un tiro libre técnico: técnicas y tres segundos defensivos
               kind = 'foul' AND (technical_foul OR sub_type = 'technical' OR sub_type ILIKE '%3 second%') AS tech_foul,
               CASE WHEN kind = 'foul' THEN sub_type END AS foul_sub,
               -- pérdida por tardar cinco segundos ("5 Second Violation", "5-second-violation", "5secviolation"...)
               kind = 'tov' AND regexp_matches(sub_type, '^5.?sec', 'i') AS inbound_tov,
               CASE WHEN kind = 'reb' AND sub_type IN ('offensive', 'defensive') THEN sub_type END AS reb_type,
               kind IN ('fg', 'ft', 'reb', 'tov', 'court') OR (kind = 'foul' AND NOT technical_foul) AS court,
               -- marcador de origen: el máximo hasta ahora de las jugadas anotadas. Otras filas (inicio y fin de periodo,
               -- cambios, revisiones) traen a veces un marcador atrasado o adelantado, y dos canastas pueden venir
               -- en orden inverso; con el máximo nunca baja (con todas las filas cuadraba peor el marcador final)
               COALESCE(MAX(CASE WHEN made THEN score_home END) OVER upto, 0) AS home_score,
               COALESCE(MAX(CASE WHEN made THEN score_away END) OVER upto, 0) AS away_score,
               -- lo que vale la jugada anotada (ver `score_by_value`)
               CASE WHEN NOT COALESCE(made, FALSE) THEN 0 WHEN kind = 'ft' THEN 1
                    WHEN CASE WHEN f.v3 THEN f.atype = '3pt' ELSE f.description ILIKE '%3PT%' END THEN 3
                    ELSE 2 END AS value
        FROM f
        LEFT JOIN wyatt_pbp w ON NOT f.paired AND f.kind = 'sub' AND w.game_id = f.game_id AND w.event_num = f.event_num
                             AND w.msg = 8 AND w.p1 = f.person
        WINDOW upto AS (PARTITION BY f.game_id ORDER BY f.seq ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        ORDER BY f.game_id, f.seq
    """, [list(RETAIN_DESCRIPTORS), list(RETAIN_ONE_SHOT_DESCRIPTORS)]).df()
    people = con.execute(f"""
        WITH x AS (
            SELECT game_id, seq, ast_id AS person FROM pbp_season
            UNION ALL SELECT game_id, seq, blk_id FROM pbp_season
            UNION ALL SELECT game_id, seq, fd_id FROM pbp_season WHERE sub_type <> 'technical'
            UNION ALL SELECT game_id, seq, jw_id FROM pbp_season
            UNION ALL SELECT game_id, seq, jl_id FROM pbp_season
            -- formato antiguo: asistente, ladrón, falta recibida y saltadores (p2) y taponador y quien gana el salto (p3)
            UNION ALL
            SELECT p.game_id, p.seq, CASE WHEN w.msg IN (1, 5, 6, 10) THEN w.p2 END FROM pbp_season p
            JOIN wyatt_pbp w ON w.game_id = p.game_id AND w.event_num = p.event_num
            WHERE NOT p.v3 AND ((w.msg = 1 AND p.atype = 'Made Shot') OR (w.msg = 5 AND p.atype = 'Turnover')
                                OR (w.msg = 6 AND p.atype = 'Foul' AND NOT list_contains(?, w.action_type))
                                OR (w.msg = 10 AND p.atype = 'Jump Ball'))
            UNION ALL
            SELECT p.game_id, p.seq, w.p3 FROM pbp_season p
            JOIN wyatt_pbp w ON w.game_id = p.game_id AND w.event_num = p.event_num
            WHERE NOT p.v3 AND ((w.msg = 2 AND p.atype = 'Missed Shot') OR (w.msg = 10 AND p.atype = 'Jump Ball'))
        )
        SELECT DISTINCT game_id, seq, person FROM x WHERE person BETWEEN 1 AND {MAX_PERSON_ID}
    """, [list(TECHNICAL_FOULS)]).df()
    con.execute("DROP TABLE pbp_season")
    for c in ("team", "person", "sub_out", "sub_in", "ft_n", "ft_of"):
        events[c] = events[c].astype("Int64")
    people["person"] = people["person"].astype("int64")
    return events, people


# ---------------------------------------------------------------------------------------------------------------------
# Reconstrucción (pandas puro: se prueba con partidos sintéticos)
# ---------------------------------------------------------------------------------------------------------------------

def _norm_name(name: str) -> str:
    """Nombre comparable: minúsculas, sin acentos, sin sufijos (Jr., III) y solo letras, espacios y puntos."""
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z. ]", "", text)
    text = re.sub(r"\b(jr|sr|ii|iii|iv)\.?$", "", text.strip())
    return re.sub(r" +", " ", text).strip()


def match_player_name(name: str, roster: list[tuple[int, str]]) -> set[int]:
    """Jugadores de `roster` ([(nba_person_id, nombre completo)]) a los que puede referirse `name` en una sustitución
    del formato antiguo, por la primera regla que encuentra alguno: nombre completo ("Marc Morris"), apellido
    ("Miles"), inicial y apellido ("S. Hill", "Mo. Williams") o nombre de pila ("Nene"). Vacío si ninguna."""
    key = _norm_name(name)
    if not key:
        return set()
    plain = key.replace(".", "")
    people = []
    for pid, full in roster:
        f = _norm_name(full).replace(".", "")
        first, _, last = f.partition(" ")
        people.append((pid, f, first, last or first))
    m = re.match(r"^([a-z]+)\. ?(.+)$", key)
    rules = [
        lambda f, first, last: f == plain,
        lambda f, first, last: last.replace(" ", "") == plain.replace(" ", ""),
        lambda f, first, last: bool(m) and first.startswith(m.group(1)) and last == m.group(2).replace(".", ""),
        lambda f, first, last: first == plain,
    ]
    for test in rules:
        hits = {pid for pid, f, first, last in people if test(f, first, last)}
        if hits:
            return hits
    return set()


def resolve_sub_names(events: pd.DataFrame, roster: pd.DataFrame) -> tuple[pd.Series, dict]:
    """`sub_in` completado, en las sustituciones del formato antiguo sin ID de quien entra, con el nombre de la
    descripción buscado entre los jugadores del equipo en ese partido, y los candidatos de las que no quedan
    resueltas (varios jugadores con ese nombre: los gemelos Morris)."""
    sub_in = events["sub_in"].copy()
    todo = events.index[events["kind"].eq("sub") & sub_in.isna() & events["sub_in_name"].notna()
                        & events["team"].notna()]
    names = {k: list(zip(g["nba_person_id"], g["player_name"]))
             for k, g in roster.groupby(["game_id", "franchise_id"])}
    candidates = {}
    for i in todo:
        r = events.loc[i]
        hits = match_player_name(r["sub_in_name"], names.get((r["game_id"], r["team"]), []))
        if len(hits) == 1:
            sub_in.loc[i] = hits.pop()
        elif hits:
            candidates[i] = hits
    return sub_in, candidates


def resolve_by_evidence(events: pd.DataFrame, appear: pd.DataFrame, roster: pd.DataFrame,
                        candidates: dict) -> pd.Series:
    """Quien entra en las sustituciones del formato antiguo que el nombre no resuelve (cambio de nombre como Kanter
    → Enes Freedom, o dos jugadores con ese apellido): el único candidato del equipo (los del nombre, si hay; si no,
    toda su plantilla en el partido) que no está en pista y cuya siguiente aparición en el periodo es una jugada o una
    salida, no una entrada. Se repite mientras alguna se resuelva (cada una resuelta cuenta para las demás) y los
    empates que quedan se resuelven por el candidato que antes aparece en juego."""
    sub_in = events["sub_in"].copy()
    todo = events.index[events["kind"].eq("sub") & ~events["paired"].astype(bool) & sub_in.isna() & events["team"].notna()]
    if len(todo) == 0:
        return sub_in
    games = set(events.loc[todo, "game_id"])
    timeline: dict = defaultdict(list)  # (game, period, person) -> [(seq, tipo)]
    for r in appear[appear["game_id"].isin(games)].itertuples(index=False):
        timeline[(r.game_id, r.period, r.person)].append((r.seq, "appear"))
    subs = events[events["kind"].eq("sub") & events["game_id"].isin(games)]
    for col, kind in (("sub_out", "out"), ("sub_in", "in")):
        for r in subs.dropna(subset=[col])[["game_id", "period", "seq", col]].itertuples(index=False):
            timeline[(r.game_id, r.period, r[3])].append((r.seq, kind))
    for v in timeline.values():
        v.sort()
    team_roster = {k: list(g["nba_person_id"]) for k, g in roster.groupby(["game_id", "franchise_id"])}

    def valid(r) -> list[tuple[int, int]]:
        """Candidatos posibles, con la posición de su siguiente aparición."""
        out = []
        for pid in candidates.get(r.Index) or team_roster.get((r.game_id, r.team), []):
            t = timeline.get((r.game_id, r.period, pid), [])
            before = [k for s, k in t if s < r.seq]
            after = [(s, k) for s, k in t if s > r.seq]
            if (not before or before[-1] == "out") and after and after[0][1] in ("appear", "out"):
                out.append((after[0][0], pid))
        return out

    def assign(r, pid) -> None:
        sub_in.loc[r.Index] = pid
        timeline[(r.game_id, r.period, pid)].append((r.seq, "in"))
        timeline[(r.game_id, r.period, pid)].sort()

    pending = list(events.loc[todo, ["game_id", "period", "seq", "team"]].itertuples())
    while pending:  # una resuelta puede descartar a un candidato de otra anterior: se repite hasta que no cambie
        left = []
        for r in pending:
            v = valid(r)
            if len(v) == 1:
                assign(r, v[0][1])
            else:
                left.append(r)
        if len(left) == len(pending):
            break
        pending = left
    # empate (dos Robinson que entran en cambios seguidos, o varios de la plantilla si el nombre no ayuda): por orden,
    # el que antes aparece en juego. Puede elegir a un titular que aún no ha hecho nada; ese error lo detecta la
    # validación (minutos y +/-). Limitarlo a los del nombre pierde partidos bien reconstruidos (2013, 2018 y 2020)
    for r in sorted(pending, key=lambda r: (r.game_id, r.seq)):
        v = valid(r)
        if v:
            assign(r, min(v)[1])
    return sub_in


def credit_segments(ev: pd.DataFrame, home: pd.Series) -> pd.Series:
    """Tramo al que se apuntan los puntos y la posesión de cada jugada: el suyo, salvo los tiros libres, que son del
    tramo en el que el rival cometió la falta que los provoca (su última falta antes del tiro libre, en la misma
    parada: mismo instante del periodo). Los cambios hechos entre la falta y sus tiros libres no cuentan para ellos,
    y los hechos antes de la falta sí: es el criterio del +/- oficial (2014-15, sumando los tramos de cada jugador en los
    partidos reconstruidos: cuadra el de 27.528 de 27.572 jugadores-partido, el 99,8 %, frente al 39,8 % dándolos a
    quien está en pista al lanzarlos; medido en la PR #18). Los tiros libres técnicos van con la última falta
    técnica (o de tres segundos defensivos) y los demás con la última que no lo es. Sin esa falta en la parada, el
    tramo al empezar la parada. Los quintetos siguen el orden real: quien acaba de entrar puede lanzar un técnico.
    `ev` en orden de partido; `home`, alineado con `ev`, es el equipo local."""
    return _causing_foul(ev, home)[0]


def _causing_foul(ev: pd.DataFrame, home: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Tramo de crédito de cada jugada (ver `credit_segments`) y, en los tiros libres, el tipo (`foul_sub`) de la
    falta que los provoca (None si no está en la parada)."""
    grp = [ev["game_id"], ev["period"]]
    foul = ev["kind"].eq("foul") & ev["team"].notna()
    tech_foul = ev["tech_foul"].fillna(False).astype(bool)
    by_home = ev["team"].eq(home).fillna(False).astype(bool)
    seg = ev["seg"].astype(float)
    elapsed = ev["elapsed"].astype(float)
    credit = ev["seg"].astype(float)
    cause = pd.Series(None, index=ev.index, dtype=object)
    is_ft = (ev["kind"].eq("ft") & ev["team"].notna()).astype(bool)
    tech_ft = ev["ft_type"].eq("technical").fillna(False).astype(bool)
    first_seg = ev.groupby([ev["game_id"], ev["period"], ev["elapsed"]])["seg"].transform("first").astype(float)
    for fouler_home in (True, False):
        for tech in (True, False):
            mask = foul & (by_home if fouler_home else ~by_home) & (tech_foul if tech else ~tech_foul)
            shooter = is_ft & (~by_home if fouler_home else by_home) & (tech_ft if tech else ~tech_ft)
            f_seg = seg.where(mask).groupby(grp).ffill()
            f_time = elapsed.where(mask).groupby(grp).ffill()
            f_sub = ev["foul_sub"].where(mask).groupby(grp).ffill()
            same_stop = f_time.eq(elapsed)
            credit[shooter] = np.where(same_stop[shooter], f_seg[shooter], first_seg[shooter])
            cause[shooter] = f_sub[shooter].where(same_stop[shooter], None)
    return credit.astype(int), cause


def _possession_plays(ev: pd.DataFrame) -> pd.DataFrame:
    """Jugadas que abren o cierran posesiones, en orden de partido: tiros de campo, tiros libres, rebotes y pérdidas.
    Sin los tiros libres técnicos ni el rebote de equipo (sin jugador) que sigue en el mismo instante a un técnico
    fallado o a un tiro libre normal fallado que no es el último de su tanda ("1 de 2"): es bola muerta. Si no, ese
    rebote separa la canasta de su tiro libre adicional, o el tiro libre de la jugada que acaba la tanda (una
    violación de carril, el salto tras una doble violación), y la posesión se cierra dos veces o ninguna."""
    plays = ev[ev["kind"].isin(["fg", "ft", "reb", "tov"])]
    key = [plays["game_id"], plays["period"]]
    tech = plays["ft_type"].eq("technical").fillna(False).astype(bool)
    missed = ~plays["made"].fillna(False).astype(bool)
    first_miss = (plays["ft_type"].eq("normal") & plays["ft_n"].lt(plays["ft_of"])).fillna(False).astype(bool) & missed
    after_dead_miss = ((tech & missed) | first_miss).groupby(key).shift(fill_value=False).astype(bool)
    same_time = plays["elapsed"].eq(plays["elapsed"].groupby(key).shift()).fillna(False).astype(bool)
    dead_reb = plays["kind"].eq("reb") & plays["person"].isna() & after_dead_miss & same_time
    return plays[~tech & ~dead_reb]


def _offensive_rebound(rel: pd.DataFrame) -> pd.Series:
    """Rebotes ofensivos de `rel` (ver `_possession_plays`): los que lo dicen o, sin tipo, los del equipo de la
    jugada anterior. Un rebote sin tipo ni equipo cuenta como defensivo. Lo comparten `possession_ends` y
    `possession_credit`."""
    team = rel["team"].astype("Int64")
    prev_team = team.groupby([rel["game_id"], rel["period"]]).shift()
    offensive = rel["reb_type"].eq("offensive") | (rel["reb_type"].isna() & team.eq(prev_team))
    return (rel["kind"].eq("reb") & offensive).fillna(False).astype(bool)


def possession_ends(ev: pd.DataFrame, opponent: pd.Series) -> pd.Series:
    """Equipo cuya posesión se cierra en cada jugada (NA si ninguna). `ev` en orden de partido; `opponent`, alineado
    con `ev`, es el rival del equipo de la jugada."""
    ends = pd.Series(pd.NA, index=ev.index, dtype="Int64")
    rel = _possession_plays(ev)
    if rel.empty:
        return ends
    key = [rel["game_id"], rel["period"]]
    team = rel["team"].astype("Int64")
    made = rel["made"].fillna(False).astype(bool)
    is_fg, is_ft = rel["kind"].eq("fg"), rel["kind"].eq("ft")
    prev_team = team.groupby(key).shift()
    same_time = rel["elapsed"].eq(rel["elapsed"].groupby(key).shift()).fillna(False).astype(bool)
    cols = ["kind", "ft_type", "ft_n", "ft_of", "team", "elapsed"]
    nxt, nxt2 = rel.groupby(key)[cols].shift(-1), rel.groupby(key)[cols].shift(-2)
    rival = opponent.loc[rel.index].astype("Int64")

    def own_next(n: pd.DataFrame, kind: str) -> pd.Series:
        """La jugada `n` (siguiente o la de después) es del mismo equipo, en el mismo instante y de tipo `kind`."""
        return (n["kind"].eq(kind) & n["team"].eq(rel["team"]) & n["elapsed"].eq(rel["elapsed"])).fillna(False)

    def and_one_ft(n: pd.DataFrame) -> pd.Series:
        return (own_next(n, "ft") & n["ft_type"].eq("normal") & n["ft_n"].eq(1) & n["ft_of"].eq(1)).fillna(False)
    # la tanda acaba en el último de los tiros libres normales seguidos del mismo equipo en la misma parada, si alguno
    # es "N de N": así se resuelve la numeración contradictoria en origen ("1 de 1" y "2 de 2" tras una violación de
    # carril; "1 de 2", "2 de 2" y otro "1 de 2"; "2 de 2" antes de "1 de 2") y el tiro libre que se repite
    normal_ft = (is_ft & rel["ft_type"].eq("normal")).fillna(False).astype(bool)
    prev_normal_ft = normal_ft.groupby(key).shift(fill_value=False).astype(bool)
    block = (~(normal_ft & prev_normal_ft & team.eq(prev_team).fillna(False).astype(bool) & same_time)).cumsum()
    numbered_last = (normal_ft & rel["ft_n"].eq(rel["ft_of"])).fillna(False).astype(bool)
    last_ft = (normal_ft & numbered_last.groupby(block).transform("any").astype(bool)
               & ~block.duplicated(keep="last")).astype(bool)
    # un rebote solo es vivo justo después de un fallo vivo (tiro de campo o último tiro libre normal de una tanda):
    # no tras otro rebote del mismo fallo, una canasta, una pérdida o un tiro libre que no es el último
    live_miss = ((is_fg | last_ft) & ~made).astype(bool)
    prev_live = live_miss.groupby(key).shift(fill_value=False).astype(bool)
    is_reb = (rel["kind"].eq("reb") & prev_live).astype(bool)
    def_reb = (is_reb & ~_offensive_rebound(rel)).astype(bool)
    reb_end = prev_team.where(prev_team.notna(), opponent.loc[rel.index].astype("Int64"))
    # canasta y tiro libre adicional: la cierra el tiro libre (mismo equipo, mismo instante, 1 de 1), también con una
    # pérdida del mismo equipo en medio (violación de carril o interferencia durante el adicional)
    and_one = (and_one_ft(nxt) | (own_next(nxt, "tov") & and_one_ft(nxt2))).astype(bool)
    # pérdida del equipo cuya posesión acaba de cerrar un rebote defensivo en el mismo instante: es el mismo final
    # (violación de posesión tras un tiro que no toca el aro, que se anota como rebote de equipo y pérdida; falta en
    # ataque en la lucha por el rebote)
    is_tov = rel["kind"].eq("tov")
    closed_by_reb = reb_end.where(def_reb).groupby(key).shift()
    dup_tov = (is_tov & closed_by_reb.eq(team) & same_time).fillna(False).astype(bool)
    fg_end = (is_fg & made & ~and_one).astype(bool)
    end_own = fg_end | (last_ft & made) | (is_tov & ~dup_tov)
    out = pd.Series(pd.NA, index=rel.index, dtype="Int64")
    out[end_own] = team[end_own]
    out[def_reb] = reb_end[def_reb]
    # pérdida del equipo justo después de su tiro libre normal o de su canasta, en la misma parada, cuando esa tanda ya
    # cierra la posesión de otra forma (último tiro libre anotado, rebote del rival tras fallarlo, o la canasta cuyo
    # adicional anula la violación): la violación de carril o la interferencia del equipo que lanza es el mismo final.
    # Si la tanda no la cierra nada más (falta el último tiro libre, o se falla y no hay rebote), la cierra la pérdida.
    # También la pérdida justo antes de su tiro libre normal, si la falta del rival que lo provoca va antes que ella
    # (falta, violación de carril y "2 de 2"): sin esa falta antes puede ser otra posesión (pérdida y falta del rival
    # en el balón suelto)
    after_trip = (prev_normal_ft | fg_end.groupby(key).shift(fill_value=False).astype(bool)) & same_time
    fouls = ev.loc[ev["kind"].eq("foul") & ev["team"].notna(), ["game_id", "period", "elapsed", "team", "seq"]]
    first_foul = fouls.groupby(["game_id", "period", "elapsed", "team"], as_index=False)["seq"].min()
    probe = pd.DataFrame({"game_id": rel["game_id"], "period": rel["period"], "elapsed": rel["elapsed"], "team": rival})
    foul_seq = probe.merge(first_foul, on=["game_id", "period", "elapsed", "team"], how="left")["seq"]
    fouled_before = pd.Series(foul_seq.to_numpy(dtype=float, na_value=np.nan) < rel["seq"].to_numpy(dtype=float),
                              index=rel.index)
    before_trip = (own_next(nxt, "ft") & nxt["ft_type"].eq("normal")).fillna(False) & fouled_before
    trip_tov = (is_tov & ((after_trip & prev_team.eq(team)) | before_trip)).fillna(False).astype(bool)
    prev_kind = rel["kind"].groupby(key).shift()
    stop_time = rel["elapsed"].where(~(def_reb & prev_kind.eq("ft")), rel["elapsed"].groupby(key).shift())
    stops = pd.DataFrame({"game_id": rel["game_id"], "period": rel["period"], "elapsed": stop_time, "team": out})
    closed = stops[out.notna() & ~is_tov].drop_duplicates().assign(closed=True)
    trips = pd.DataFrame({"game_id": rel["game_id"], "period": rel["period"], "elapsed": rel["elapsed"], "team": team})
    has_close = trips.merge(closed, on=["game_id", "period", "elapsed", "team"], how="left")["closed"]
    has_close = pd.Series(has_close.fillna(False).astype(bool).to_numpy(), index=rel.index)
    # tampoco cierra si la tanda sigue: su último tiro libre (el siguiente del equipo, en la misma parada) se falla, el
    # mismo equipo coge el rebote ofensivo y la jugada de después es suya (violación de carril que anula el "1 de 2",
    # "2 de 2" fallado, rebote y canasta). Un rebote ofensivo de otra tanda anterior en el mismo instante no cuenta
    off_reb_next = (is_reb & ~def_reb).groupby(key).shift(-1, fill_value=False).astype(bool)
    went_on = (last_ft & off_reb_next & nxt2["team"].eq(rel["team"]).fillna(False)).astype(bool)
    next_last = pd.Series(np.where(last_ft, np.arange(len(rel)), np.nan), index=rel.index).groupby(key).bfill()
    has_next = next_last.notna().to_numpy()
    at = next_last.to_numpy()[has_next].astype(int)
    tm, el = team.to_numpy(dtype=float, na_value=np.nan), rel["elapsed"].to_numpy(dtype=float)
    trip_went_on = np.zeros(len(rel), dtype=bool)
    trip_went_on[has_next] = went_on.to_numpy()[at] & (tm[at] == tm[has_next]) & (el[at] == el[has_next])
    dup_trip_tov = trip_tov & (has_close | pd.Series(trip_went_on, index=rel.index))
    out[dup_trip_tov] = pd.NA
    # tanda sin "N de N" a la que sigue una jugada del rival: la cierra su último tiro libre ("1 de 2" dos veces, o
    # falta el último tras una violación de carril sin pérdida o una doble violación con salto que gana el rival).
    # Solo el último tiro libre normal del equipo en esa parada (una jugada del rival en medio no parte la tanda) y
    # salvo si la última posesión cerrada ya era de ese equipo (el adicional de una canasta, mal numerado)
    closed_before = out.groupby(key).ffill().groupby(key).shift()
    stop_fts = rel.loc[normal_ft, ["game_id", "period", "elapsed", "team"]]
    stop_last = (~stop_fts.duplicated(keep="last")).reindex(rel.index, fill_value=False).astype(bool)
    unfinished = (stop_last & ~last_ft & nxt["team"].eq(rival)
                  & ~closed_before.eq(team).fillna(False)).fillna(False).astype(bool)
    out[unfinished] = team[unfinished]
    # fallo vivo (tiro de campo o último tiro libre) al que sigue una jugada del rival sin rebote en medio (falta en
    # origen o viene desordenado: `0020900386`, `0021501180`): la posesión acabó en el fallo, salvo si la última cerrada
    # ya era de ese equipo (filas desordenadas), contando las que cierra esta misma regla
    lost = live_miss & out.isna() & (nxt["team"].eq(rival) & nxt["kind"].isin(["fg", "ft", "tov"])).fillna(False)
    closed_before = out.where(~lost, team).groupby(key).ffill().groupby(key).shift()
    lost &= ~closed_before.eq(team).fillna(False).astype(bool)
    out[lost] = team[lost]
    # fin de periodo: la posesión abierta se cierra solo si tuvo alguna jugada (fallo, rebote ofensivo o tiro libre
    # anotado que no la cierra), y no con un tiro libre normal de un equipo cuya posesión ya estaba cerrada (filas
    # desordenadas: "2 de 2" antes que "1 de 2" con relojes distintos)
    last = ~rel.duplicated(["game_id", "period"], keep="last")
    closed_before = out.groupby(key).ffill().groupby(key).shift()
    already = (normal_ft & closed_before.eq(team)).fillna(False).astype(bool)
    open_end = last & out.isna() & ~already & ((is_fg | is_ft) & ~made | (is_reb & ~def_reb) | (is_ft & made))
    out[open_end] = team[open_end]
    ends.loc[rel.index] = out
    return ends


def retained_free_throws(ev: pd.DataFrame, cause: pd.Series) -> pd.Series:
    """Tiros libres normales del formato antiguo que conservan la posesión según la falta que los provoca (`cause`,
    ver `_causing_foul`): las flagrantes siempre, y las de `RETAIN_ONE_SHOT_FOULS` solo si la tanda es de un tiro
    libre. El formato moderno lo dice en la fila del tiro libre (`descriptor`, ver `load_season`)."""
    one_shot = ev["ft_of"].eq(1).fillna(False).astype(bool)
    retains = cause.isin(RETAIN_FOULS) | (one_shot & cause.isin(RETAIN_ONE_SHOT_FOULS))
    return (ev["kind"].eq("ft") & ~ev["v3"].astype(bool) & ev["ft_type"].eq("normal")
            & retains).fillna(False).astype(bool)


def possession_credit(ev: pd.DataFrame) -> pd.Series:
    """Tramo al que se apunta la posesión de cada jugada: el de crédito (`credit_seg`), salvo dos jugadas que cierran
    una tanda de tiros libres y van con su tiro libre anterior: el rebote defensivo tras fallar el último y la pérdida
    del equipo que lanza en la misma parada (violación de carril), también con un rebote suyo de equipo en medio, que
    ahí es bola muerta (`0020800157`). Así la posesión de una tanda de tiros libres va con sus puntos, entren o no: al
    tramo de la falta o, en la versión de la rotación oficial, al que les dé `official_credit`. No se mueven la pérdida
    tras el rebote ofensivo de un jugador (balón vivo), la de cinco segundos al sacar (otra jugada, con el reloj parado:
    `0022000539`) ni un rebote ofensivo que cierra la posesión porque se acaba el periodo."""
    credit = ev["credit_seg"].copy()
    rel = _possession_plays(ev)
    plays = rel.groupby([rel["game_id"], rel["period"]])[
        ["kind", "ft_type", "person", "team", "elapsed", "poss_end", "credit_seg"]]
    prev, prev2 = plays.shift(), plays.shift(2)

    def own_trip(ft: pd.DataFrame) -> pd.Series:
        """`ft` (una jugada anterior) es un tiro libre normal del mismo equipo, en la misma parada y que no cierra."""
        return (ft["kind"].eq("ft") & ft["ft_type"].eq("normal") & ft["poss_end"].isna() & ft["team"].eq(rel["team"])
                & ft["elapsed"].eq(rel["elapsed"])).fillna(False).astype(bool)

    def_reb = rel["kind"].eq("reb") & rel["poss_end"].notna() & prev["kind"].eq("ft") & ~_offensive_rebound(rel)
    own_tov = (rel["kind"].eq("tov") & rel["poss_end"].eq(rel["team"])).fillna(False).astype(bool)
    own_tov &= ~rel["inbound_tov"].fillna(False).astype(bool)
    team_reb = prev["kind"].eq("reb") & prev["person"].isna() & prev["team"].eq(rel["team"])
    for fix, ft in ((def_reb | (own_tov & own_trip(prev)), prev), (own_tov & team_reb & own_trip(prev2), prev2)):
        fix = fix.fillna(False).astype(bool)
        credit.loc[fix[fix].index] = ft.loc[fix, "credit_seg"].astype(int)
    return credit


def off_lineup_games(ev: pd.DataFrame, people: pd.DataFrame, segs: pd.DataFrame, games: pd.DataFrame,
                     roster: pd.DataFrame) -> set:
    """Partidos con alguna jugada de pista de un jugador que no está en el quinteto de su equipo: el autor de la
    jugada o uno de sus participantes adicionales (`people`: asistente, taponador, ladrón, quien recibe la falta o
    disputa el salto, con su equipo del box score). Salvo en el instante de un cambio, donde el orden de las filas es
    ambiguo. Suele ser una jugada mal atribuida en origen o un cambio que falta: los minutos y el +/- pueden cuadrar
    igual."""
    g = games.set_index("game_id")
    cols = ["game_id", "period", "seg", "elapsed", "person", "team"]
    own = ev.loc[ev["court"].fillna(False).astype(bool) & ev["person"].notna() & ev["team"].notna(), cols]
    teams = roster[["game_id", "nba_person_id", "franchise_id"]].rename(
        columns={"nba_person_id": "person", "franchise_id": "team"})
    extra = (people.merge(ev[["game_id", "seq", "period", "seg", "elapsed"]], on=["game_id", "seq"])
             .astype({"person": "int64"}).merge(teams, on=["game_id", "person"])[cols])
    plays = pd.concat([own.astype({"person": "int64", "team": "int64"}), extra.astype({"team": "int64"})])
    sub_at = ev.loc[ev["kind"].eq("sub"), ["game_id", "period", "elapsed"]].drop_duplicates().assign(at_sub=True)
    m = (plays.merge(segs[["game_id", "period", "seg", "home", "away"]], on=["game_id", "period", "seg"])
         .merge(sub_at, on=["game_id", "period", "elapsed"], how="left"))
    m = m[m["at_sub"].isna()]
    if m.empty:
        return set()
    is_home = m["team"].eq(m["game_id"].map(g["home_id"])).astype(bool)
    on_court = [p in (h if ih else a) for p, h, a, ih in zip(m["person"], m["home"], m["away"], is_home)]
    return set(m.loc[~pd.Series(on_court, index=m.index, dtype=bool), "game_id"])


def ejected_on_court_games(ev: pd.DataFrame, stints: pd.DataFrame) -> set:
    """Partidos con un jugador en el quinteto de un tramo que acaba después de su expulsión (`kind` 'ejection'): sigue
    en pista sin poder. Suele faltar el cambio que lo saca, a veces también en la rotación oficial; los minutos y el
    +/- pueden cuadrar igual (Codex, ronda 9). `stints`: game_id, home, away (frozenset), end."""
    ej = ev.loc[ev["kind"].eq("ejection") & ev["person"].notna(), ["game_id", "person", "elapsed"]]
    if ej.empty or stints.empty:
        return set()
    ej = ej.astype({"person": "int64"}).groupby(["game_id", "person"], as_index=False)["elapsed"].min()
    on = pd.concat([stints[["game_id", s, "end"]].rename(columns={s: "person"}) for s in SIDES], ignore_index=True)
    on = on.assign(person=on["person"].map(list)).explode("person").dropna(subset=["person"])
    on = on.astype({"person": "int64"}).merge(ej, on=["game_id", "person"])
    return set(on.loc[on["end"] > on["elapsed"] + TIME_EPS, "game_id"])


def infer_starters(appear: pd.DataFrame, subs: pd.DataFrame) -> pd.DataFrame:
    """Titulares por (game_id, period, team): quien aparece en una jugada de pista o sale antes de su primera entrada.
    `appear`: game_id, period, team, person, seq. `subs`: game_id, period, team, seq, sub_in, sub_out."""
    keys = ["game_id", "period", "team", "person"]

    def first(df: pd.DataFrame, col: str, name: str) -> pd.Series:
        d = df.dropna(subset=[col, "team"]).rename(columns={col: "person"})
        d = d.astype({"person": "int64", "team": "int64", "period": "int64"})
        return d.groupby(keys)["seq"].min().rename(name)

    df = pd.concat([first(appear, "person", "seen"), first(subs, "sub_out", "out"), first(subs, "sub_in", "in_")],
                   axis=1).reset_index()
    first_on = df[["seen", "out"]].min(axis=1)
    starter = first_on.notna() & (df["in_"].isna() | (first_on < df["in_"]))
    return df.loc[starter, keys].reset_index(drop=True)


def segment_ids(ev: pd.DataFrame) -> pd.Series:
    """Número de tramo dentro del periodo: sube en cada tanda de sustituciones seguidas y en el mismo instante (dos
    cambios seguidos con el reloj distinto son dos tandas, aunque no haya ninguna jugada entre ellos)."""
    is_sub = ev["kind"].eq("sub")
    grp = [ev["game_id"], ev["period"]]
    prev_sub = is_sub.groupby(grp).shift(fill_value=False).astype(bool)
    same_time = ev["elapsed"].eq(ev["elapsed"].groupby(grp).shift())
    return (is_sub & ~(prev_sub & same_time)).astype(int).groupby(grp).cumsum()


def run_lineups(periods: pd.DataFrame, subs: pd.DataFrame, starters: dict) -> pd.DataFrame:
    """Quinteto de cada tramo (game_id, period, seg, home, away como frozenset) y `bad`: cambios imposibles en el
    periodo (sale quien no está, entra quien ya está o de un equipo que no juega). `periods`: game_id, period,
    home_id, away_id. `subs` en orden, con `seg`, `team`, `sub_in`, `sub_out`."""
    by_period: dict = defaultdict(list)
    for r in subs[["game_id", "period", "seg", "team", "sub_in", "sub_out"]].itertuples(index=False):
        by_period[(r.game_id, r.period)].append(r)
    rows = []
    for p in periods[["game_id", "period", "home_id", "away_id"]].itertuples(index=False):
        on = {p.home_id: set(starters.get((p.game_id, p.period, p.home_id), ())),
              p.away_id: set(starters.get((p.game_id, p.period, p.away_id), ()))}
        seg, bad, snaps = 0, 0, []
        for r in by_period.get((p.game_id, p.period), ()):
            if r.seg != seg:
                snaps.append((seg, frozenset(on[p.home_id]), frozenset(on[p.away_id])))
                seg = r.seg
            side = None if pd.isna(r.team) else on.get(r.team)
            if side is None:
                bad += 1
                continue
            if not pd.isna(r.sub_out):
                if r.sub_out in side:
                    side.discard(r.sub_out)
                else:
                    bad += 1
            if not pd.isna(r.sub_in):
                if r.sub_in in side:
                    bad += 1
                else:
                    side.add(r.sub_in)
        snaps.append((seg, frozenset(on[p.home_id]), frozenset(on[p.away_id])))
        rows += [(p.game_id, p.period, s, h, a, bad) for s, h, a in snaps]
    return pd.DataFrame(rows, columns=["game_id", "period", "seg", "home", "away", "bad"])


def segment_times(ev: pd.DataFrame) -> pd.DataFrame:
    """Inicio y fin de cada tramo (game_id, period, seg, start, end): empieza con su primera jugada (el primero del
    periodo, al empezar el periodo) y acaba cuando empieza el siguiente (el último, al acabar el periodo)."""
    keys = ["game_id", "period", "seg"]
    t = ev.groupby(keys, sort=False)["elapsed"].first().rename("first_elapsed").reset_index()
    t = t.sort_values(keys, kind="stable").reset_index(drop=True)
    p_start, p_end = period_start(t["period"]), period_end(t["period"])
    first_in_period = ~t.duplicated(["game_id", "period"])
    t["start"] = np.where(first_in_period, p_start, np.clip(t["first_elapsed"], p_start, p_end))
    t["start"] = t.groupby(["game_id", "period"])["start"].cummax()
    nxt = t.groupby(["game_id", "period"])["start"].shift(-1)
    t["end"] = nxt.fillna(pd.Series(p_end, index=t.index)).astype(float)
    return t.drop(columns=["first_elapsed"])


def score_by_value(ev: pd.DataFrame, games: pd.DataFrame) -> tuple[pd.DataFrame, set]:
    """`ev` con home_score y away_score sumando lo que vale cada jugada anotada de cada equipo (`value`), en los
    partidos en los que esa suma da el resultado final de los dos, y cuáles son esos partidos. El marcador de origen
    trae a veces un valor suelto equivocado (en `0021700026`, un tiro libre pasa el marcador de 85 a 91 y la canasta
    siguiente dice 87) o filas en otro orden, sobre todo en 2017-18, y los puntos irían a otro tramo. Donde la suma no
    cuadra (faltan jugadas en origen) se queda el marcador de origen. `games`: game_id, home_id, away_id, home_pts,
    away_pts."""
    g = games.set_index("game_id")
    sums, match = {}, pd.Series(True, index=ev.index)
    for side in SIDES:
        own = ev["team"].eq(ev["game_id"].map(g[f"{side}_id"]).astype("Int64")).fillna(False).astype(bool)
        points = ev["value"].where(own, 0)
        sums[side] = points.groupby(ev["game_id"]).cumsum()
        match &= points.groupby(ev["game_id"]).transform("sum").eq(ev["game_id"].map(g[f"{side}_pts"]))
    out = ev.assign(**{f"{s}_score": sums[s].where(match, ev[f"{s}_score"]).astype("int64") for s in SIDES})
    return out, set(ev.loc[match, "game_id"])


def play_points(ev: pd.DataFrame) -> pd.DataFrame:
    """Puntos de cada equipo en cada jugada (home_pts, away_pts): lo que sube el marcador en ella."""
    return pd.DataFrame({"home_pts": ev["home_score"] - ev.groupby("game_id")["home_score"].shift(fill_value=0),
                         "away_pts": ev["away_score"] - ev.groupby("game_id")["away_score"].shift(fill_value=0)},
                        index=ev.index)


def build_segments(ev: pd.DataFrame, lineups: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Tramos (antes de unir y numerar): tiempo y puntos y posesiones de cada equipo. Los puntos de cada jugada son
    lo que sube el marcador en ella y se apuntan, con las posesiones, a su tramo de crédito (`credit_seg`)."""
    g = games.set_index("game_id")
    home_id = ev["game_id"].map(g["home_id"])
    work = ev.assign(**play_points(ev),
                     home_poss=ev["poss_end"].eq(home_id).fillna(False).astype(int),
                     away_poss=(ev["poss_end"].notna() & ev["poss_end"].ne(home_id)).fillna(False).astype(int))
    keys = ["game_id", "period", "seg"]
    credited = (work.groupby(["game_id", "period", "credit_seg"], sort=False)
                [["home_pts", "away_pts", "home_poss", "away_poss"]].sum().reset_index()
                .rename(columns={"credit_seg": "seg"}))
    seg = lineups.merge(segment_times(ev), on=keys, how="inner").merge(credited, on=keys, how="left")
    seg[["home_pts", "away_pts", "home_poss", "away_poss"]] = (
        seg[["home_pts", "away_pts", "home_poss", "away_poss"]].fillna(0).astype(int))
    return seg.sort_values(keys, kind="stable").reset_index(drop=True)


def merge_segments(seg: pd.DataFrame) -> pd.DataFrame:
    """Une los tramos seguidos de un periodo con los mismos diez jugadores, quita los vacíos (sin duración, puntos ni
    posesiones), numera los tramos de cada partido desde 1 y añade el marcador al empezar cada uno (los puntos
    apuntados a los tramos anteriores)."""
    seg = seg[~((seg["end"] - seg["start"]).le(0) & seg[["home_pts", "away_pts", "home_poss", "away_poss"]].eq(0).all(axis=1))]
    same = (seg["game_id"].eq(seg["game_id"].shift()) & seg["period"].eq(seg["period"].shift())
            & seg["home"].eq(seg["home"].shift()) & seg["away"].eq(seg["away"].shift()))
    block = (~same).cumsum()
    out = seg.groupby(block, sort=False).agg(
        game_id=("game_id", "first"), period=("period", "first"), home=("home", "first"), away=("away", "first"),
        bad=("bad", "max"), start=("start", "first"), end=("end", "last"),
        home_pts=("home_pts", "sum"), away_pts=("away_pts", "sum"),
        home_poss=("home_poss", "sum"), away_poss=("away_poss", "sum"),
    ).reset_index(drop=True)
    out["stint_number"] = out.groupby("game_id").cumcount() + 1
    for side in SIDES:
        out[f"{side}_score_start"] = out.groupby("game_id")[f"{side}_pts"].cumsum() - out[f"{side}_pts"]
    return out


def player_totals(stints: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Segundos y +/- de cada jugador en sus tramos (game_id, team, person, seconds, plus_minus)."""
    g = games.set_index("game_id")
    parts = []
    for side, sign in (("home", 1), ("away", -1)):
        d = stints[["game_id", side, "start", "end", "home_pts", "away_pts"]].rename(columns={side: "person"})
        d = d.assign(person=d["person"].map(list), seconds=d["end"] - d["start"],
                     plus_minus=sign * (d["home_pts"] - d["away_pts"]),
                     team=d["game_id"].map(g[f"{side}_id"])).explode("person")
        parts.append(d.dropna(subset=["person"]))
    both = pd.concat(parts, ignore_index=True)
    both["person"] = both["person"].astype("int64")
    return both.groupby(["game_id", "team", "person"], as_index=False)[["seconds", "plus_minus"]].sum()


def fill_starters(starters: pd.DataFrame, periods: pd.DataFrame, active: pd.DataFrame, roster: pd.DataFrame,
                  totals: pd.DataFrame) -> pd.DataFrame:
    """Completa los periodos con menos de cinco titulares conocidos: el que falta jugó el periodo entero sin
    registrar nada, así que no tiene jugadas ni cambios en él y el box score le da ese periodo de minutos sin
    explicar. Se elige al de más minutos sin explicar (en el primer periodo, antes al titular del box score)."""
    count = starters.groupby(["game_id", "period", "team"]).size().rename("known").reset_index()
    teams = pd.concat([periods.assign(team=periods[f"{s}_id"]) for s in SIDES])[["game_id", "period", "team"]]
    teams = teams.merge(count, on=["game_id", "period", "team"], how="left")
    teams["missing"] = 5 - teams["known"].fillna(0).astype(int)
    need = teams[teams["missing"] > 0].sort_values(["game_id", "team", "period"])
    if need.empty:
        return starters
    busy = set(map(tuple, active[["game_id", "period", "person"]].drop_duplicates().itertuples(index=False)))
    explained = {(r.game_id, r.person): r.seconds for r in totals.itertuples(index=False)}
    residual = {}
    pool = defaultdict(list)
    for r in roster.itertuples(index=False):
        if pd.notna(r.minutes) and r.minutes > 0:
            residual[(r.game_id, r.nba_person_id)] = r.minutes * 60 - explained.get((r.game_id, r.nba_person_id), 0)
            pool[(r.game_id, r.franchise_id)].append((r.nba_person_id, bool(r.starter) if pd.notna(r.starter) else False))
    added = []
    for r in need.itertuples(index=False):
        length = float(period_end(r.period) - period_start(r.period))
        cands = [(pid, st) for pid, st in pool.get((r.game_id, r.team), [])
                 if (r.game_id, r.period, pid) not in busy
                 and residual.get((r.game_id, pid), 0) >= length - FILL_TOLERANCE]
        cands.sort(key=lambda c: (not (r.period == 1 and c[1]), -residual[(r.game_id, c[0])]))
        for pid, _ in cands[: r.missing]:
            added.append((r.game_id, r.period, r.team, pid))
            residual[(r.game_id, pid)] -= length
            busy.add((r.game_id, r.period, pid))
    extra = pd.DataFrame(added, columns=["game_id", "period", "team", "person"])
    return pd.concat([starters, extra], ignore_index=True)


def load_official(folder: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rotación oficial (game_id, team, person, in_s, out_s, pt_diff; en segundos desde el inicio del partido,
    redondeados a la décima, como vienen) y posesiones oficiales (game_id, team, possessions) de Bronze
    (`src/ingestion/download_nba_rotations.py`). Vacías si no se han descargado. Se conservan los ratos sin duración:
    algunos traen +/- y cuentan en su suma (`validate_games`) y en `official_credit`, y prueban que alguien entró y
    salió en el mismo instante (`rotation_lineups`). Los de duración negativa (tiempos invertidos, en tres partidos)
    hacen que `rotation_games` descarte la rotación del partido."""
    folder = folder or paths.NBA_API_GAMES
    rot = pd.DataFrame(columns=["game_id", "team", "person", "in_s", "out_s", "pt_diff"])
    poss = pd.DataFrame(columns=["game_id", "team", "possessions"])
    if (folder / "game_rotation.parquet").exists():
        r = pd.read_parquet(folder / "game_rotation.parquet")
        rot = pd.DataFrame({"game_id": r["game_id"].astype(str).str.zfill(10), "team": r["team_id"].astype("int64"),
                            "person": r["person_id"].astype("int64"),
                            "in_s": (r["in_time_real"].astype(float) / 10).round(1),
                            "out_s": (r["out_time_real"].astype(float) / 10).round(1),
                            "pt_diff": r["pt_diff"].astype(float).fillna(0)})
    if (folder / "team_possessions.parquet").exists():
        p = pd.read_parquet(folder / "team_possessions.parquet")
        poss = pd.DataFrame({"game_id": p["game_id"].astype(str).str.zfill(10), "team": p["team_id"].astype("int64"),
                             "possessions": p["possessions"].astype(float)})
    return rot, poss


def alias_teams(df: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """`team` con `TEAM_ID_ALIASES` aplicado solo en los partidos de la franquicia nueva y no de la antigua (el ID
    antiguo de Charlotte es hoy el de New Orleans). `games`: game_id, home_id, away_id."""
    g = games.set_index("game_id")
    home, away = df["game_id"].map(g["home_id"]), df["game_id"].map(g["away_id"])
    team = df["team"].copy()
    for old_id, new_id in TEAM_ID_ALIASES.items():
        fix = (team.eq(old_id) & (home.eq(new_id) | away.eq(new_id))
               & ~(home.eq(old_id) | away.eq(old_id))).fillna(False)
        team[fix.astype(bool)] = new_id
    return df.assign(team=team)


def rotation_games(rot: pd.DataFrame, games: pd.DataFrame, ends: pd.Series | None = None) -> set:
    """Partidos cuya rotación oficial es coherente: de sus dos equipos (y de ninguno más), con cinco jugadores
    distintos por equipo en todo momento desde el inicio y, si se da `ends` (game_id → segundo final del partido),
    hasta el final y no más allá. Ningún rato puede durar menos de 0 s ni empezar antes del partido, ni un jugador
    estar en los dos equipos o en dos ratos a la vez. En unos pocos partidos la rotación tiene huecos, ratos solapados
    o tiempos invertidos; en esos mandan los quintetos del jugada a jugada."""
    if rot.empty:
        return set()
    g = games.set_index("game_id")
    rot = rot.assign(in_s=rot["in_s"].round(1), out_s=rot["out_s"].round(1))
    teams = rot.groupby("game_id")["team"].agg(frozenset)
    teams = teams[teams.index.isin(g.index)]
    ok = {gid for gid, t in teams.items() if t == frozenset((g.at[gid, "home_id"], g.at[gid, "away_id"]))}
    # tiempos imposibles, un jugador en los dos equipos o en dos ratos a la vez
    spells = rot[rot["out_s"] > rot["in_s"]].sort_values(["game_id", "person", "in_s"], kind="stable")
    overlap = spells["in_s"] < spells.groupby(["game_id", "person"])["out_s"].shift() - TIME_EPS
    two_teams = rot.groupby(["game_id", "person"])["team"].nunique().gt(1)
    ok -= (set(rot.loc[rot["out_s"].lt(rot["in_s"]) | rot["in_s"].lt(-TIME_EPS), "game_id"])
           | set(spells.loc[overlap, "game_id"]) | set(two_teams[two_teams].index.get_level_values("game_id")))
    e = pd.concat([rot[["game_id", "team", "in_s"]].rename(columns={"in_s": "t"}).assign(d=1),
                   rot[["game_id", "team", "out_s"]].rename(columns={"out_s": "t"}).assign(d=-1)])
    e = e.groupby(["game_id", "team", "t"], as_index=False)["d"].sum()
    e = e.sort_values(["game_id", "team", "t"], kind="stable")
    e["n"] = e.groupby(["game_id", "team"])["d"].cumsum()
    last = ~e.duplicated(["game_id", "team"], keep="last")
    first = ~e.duplicated(["game_id", "team"], keep="first")
    good = (e["n"].eq(5) | (last & e["n"].eq(0))) & (~first | e["t"].le(TIME_EPS))
    if ends is not None:
        good &= ~last | (e["t"] - e["game_id"].map(ends)).abs().le(TIME_EPS)
    return ok & set(good.groupby(e["game_id"]).all().loc[lambda s: s].index)


def _on_court(rot: pd.DataFrame, at: pd.DataFrame, g: pd.DataFrame) -> pd.DataFrame:
    """Quién está en pista según la rotación en el instante `at` de cada fila de `at` (game_id, period, seg, at):
    las mismas filas con home y away como frozenset (los cambios de ese instante ya hechos)."""
    keys = ["game_id", "period", "seg"]
    m = at[keys + ["at"]].merge(rot[["game_id", "team", "person", "in_s", "out_s"]], on="game_id")
    on = m[(m["in_s"] <= m["at"] + TIME_EPS) & (m["at"] + TIME_EPS < m["out_s"])]
    side = np.where(on["team"].eq(on["game_id"].map(g["home_id"])), "home", "away")
    sets = on.assign(side=side).groupby(keys + ["side"])["person"].agg(frozenset).unstack("side")
    out = at[keys].merge(sets.reset_index(), on=keys, how="left")
    for s in SIDES:
        col = out[s] if s in out else pd.Series(None, index=out.index, dtype=object)
        out[s] = [v if isinstance(v, frozenset) else frozenset() for v in col]
    return out[keys + list(SIDES)]


def _copy(lineup: dict) -> dict:
    return {s: set(v) for s, v in lineup.items()}


def _in_sequence(before: dict | None, after: dict | None, batches: list, sides: dict) -> list | None:
    """Quinteto ({'home': set, 'away': set}) de cada tramo de un instante con los cambios del jugada a jugada, tanda a
    tanda (`batches`: los cambios que abren cada tramo, en orden), o None si alguno es imposible (sale quien no está,
    entra quien ya está, de un equipo que no juega) o no salen cinco. Desde `before` (el quinteto oficial de justo
    antes) y, si se sabe `after` (el de justo después), hay que acabar en él. Al empezar un periodo no hay `before`:
    se va hacia atrás desde `after`. `sides`: equipo → 'home'/'away'."""
    out = []
    if before is not None:
        cur = _copy(before)
        for batch in batches:
            for m in batch:
                side = sides.get(m.team) if not pd.isna(m.team) else None
                if side is None:
                    return None
                if not pd.isna(m.sub_out):
                    if m.sub_out not in cur[side]:
                        return None
                    cur[side].discard(m.sub_out)
                if not pd.isna(m.sub_in):
                    if m.sub_in in cur[side]:
                        return None
                    cur[side].add(m.sub_in)
            out.append(_copy(cur))
        if after is not None and cur != after:
            return None
    elif after is not None:
        cur = _copy(after)
        for batch in reversed(batches):
            out.append(_copy(cur))
            for m in reversed(batch):
                side = sides.get(m.team) if not pd.isna(m.team) else None
                if side is None:
                    return None
                if not pd.isna(m.sub_in):
                    if m.sub_in not in cur[side]:
                        return None
                    cur[side].discard(m.sub_in)
                if not pd.isna(m.sub_out):
                    if m.sub_out in cur[side]:
                        return None
                    cur[side].add(m.sub_out)
        out.reverse()
    else:
        return None
    return out if all(len(lu[s]) == 5 for lu in out for s in SIDES) else None


def _confirmed(before: dict, after: dict | None, batches: list, sides: dict, exits: set, entries: set) -> list:
    """Como `_in_sequence` desde `before`, pero solo con los cambios posibles que la rotación confirma: sale quien tiene
    un rato que acaba en ese instante y entra quien tiene uno que empieza en él (los ratos de 0 s cuentan). Sin `after`
    (al final de un periodo), sin confirmar."""
    cur, out = _copy(before), []
    for batch in batches:
        for m in batch:
            side = sides.get(m.team) if not pd.isna(m.team) else None
            if side is None:
                continue
            if not pd.isna(m.sub_out) and m.sub_out in cur[side] and (after is None or m.sub_out in exits):
                cur[side].discard(m.sub_out)
            if not pd.isna(m.sub_in) and m.sub_in not in cur[side] and (after is None or m.sub_in in entries):
                cur[side].add(m.sub_in)
        out.append(_copy(cur))
    return out


def _zero_lineups(out: pd.DataFrame, t: pd.DataFrame, zero: np.ndarray, spells: pd.DataFrame, rot: pd.DataFrame,
                  subs: pd.DataFrame, g: pd.DataFrame) -> None:
    """Quinteto de los tramos sin duración de `t` (se escribe en `out`, con las mismas filas). Están entre tandas de
    cambios del mismo instante, que la rotación da todas a la vez (A sale y B entra, una jugada, B sale y A vuelve:
    B tiene un rato de 0 s). Para cada instante, con los tramos que empiezan en él:
    1. Los cambios del jugada a jugada, tanda a tanda, desde el quinteto oficial de justo antes hasta el de justo
       después (`_in_sequence`; al final de un periodo no se sabe el de después y no se mira; al empezar uno, se va
       hacia atrás desde el de después).
    2. Si no cuadran, desde el de justo antes, solo los que la rotación confirma (`_confirmed`), en cada tramo que así
       tenga cinco por equipo.
        3. Si no, el quinteto de tras los cambios del instante (el que ya tiene `out`). Límite conocido: si al jugada a
       jugada le falta también la entrada de quien juega en el tramo (sale A, B pierde el balón, sale B y vuelve A,
       sin la entrada de B), ni 1 ni 2 dan cinco y la jugada va a un quinteto sin B; la validación no lo ve. Solo se
       ha reproducido con un caso inventado (ronda 10).
    `spells`: los ratos con duración; `rot`: todos (los de 0 s confirman cambios)."""
    keys = ["game_id", "period", "seg"]
    by_seg = {k: list(v[["team", "sub_out", "sub_in"]].itertuples(index=False)) for k, v in subs.groupby(keys)}
    by_period = {k: v.sort_values("seg") for k, v in t.groupby(["game_id", "period"])}
    rot_by_game = dict(tuple(rot.groupby("game_id")))
    zt = t[zero]
    before = _on_court(spells, zt.assign(at=zt["start"] - 5 * TIME_EPS), g)
    before = {i: {s: set(before.at[j, s]) for s in SIDES} for j, i in enumerate(zt.index)}
    done: set = set()
    for i in zt.index:
        if i in done:
            continue
        gid, period, t0 = t.at[i, "game_id"], t.at[i, "period"], t.at[i, "start"]
        tp = by_period[(gid, period)]
        group = tp[(tp["start"] - t0).abs().le(TIME_EPS)]
        done.update(j for j in group.index if zero[j])
        sides = {g.at[gid, "home_id"]: "home", g.at[gid, "away_id"]: "away"}
        batches = [by_seg.get((gid, period, s), []) for s in group["seg"]]
        after = None if zero[group.index[-1]] else {s: set(out.at[i, s]) for s in SIDES}
        prev = None if t0 <= float(period_start(period)) + TIME_EPS else before[i]
        lineups = _in_sequence(prev, after, batches, sides)
        if lineups is None and prev is not None:
            r = rot_by_game.get(gid, rot.iloc[:0])
            exits = set(r.loc[(r["out_s"] - t0).abs().le(TIME_EPS), "person"])
            entries = set(r.loc[(r["in_s"] - t0).abs().le(TIME_EPS), "person"])
            lineups = _confirmed(prev, after, batches, sides, exits, entries)
        for j, lu in zip(group.index, lineups or []):
            if zero[j] and all(len(lu[s]) == 5 for s in SIDES):
                for s in SIDES:
                    out.at[j, s] = frozenset(lu[s])


def rotation_lineups(rot: pd.DataFrame, times: pd.DataFrame, games: pd.DataFrame,
                     subs: pd.DataFrame | None = None) -> pd.DataFrame:
    """Quinteto oficial de cada tramo (game_id, period, seg, home, away como frozenset, y `bad`): quien está en pista
    según la rotación en el centro del tramo. Los tramos que no duran nada están entre tandas de cambios del mismo
    instante, que la rotación no ordena: salen de los cambios del jugada a jugada (`subs`: game_id, period, seg, team,
    sub_in, sub_out; ver `_zero_lineups`); sin `subs`, el quinteto de tras los cambios. `bad`: cuántos cambios
    oficiales caen dentro del tramo (faltan en el jugada a jugada y el quinteto cambia a mitad del tramo). `times`:
    game_id, period, seg, start, end (`segment_times`). Los ratos sin duración de la rotación no cuentan para saber
    quién está en pista, solo para confirmar los cambios de un instante."""
    keys = ["game_id", "period", "seg"]
    g = games.set_index("game_id")
    spells = rot[rot["out_s"] > rot["in_s"]]
    t = times[keys + ["start", "end"]].reset_index(drop=True)
    zero = (t["end"] <= t["start"]).to_numpy()
    out = _on_court(spells, t.assign(at=np.where(zero, t["start"], (t["start"] + t["end"]) / 2)), g)
    if subs is not None and zero.any():
        _zero_lineups(out, t, zero, spells, rot, subs, g)
    changes = pd.concat([spells[["game_id", "in_s"]].rename(columns={"in_s": "change"}),
                         spells[["game_id", "out_s"]].rename(columns={"out_s": "change"})]).drop_duplicates()
    inside = t[keys + ["start", "end"]].merge(changes, on="game_id")
    inside = inside[(inside["change"] > inside["start"] + TIME_EPS) & (inside["change"] < inside["end"] - TIME_EPS)]
    bad = inside.groupby(keys).size().rename("bad").reset_index()
    out = out.merge(bad, on=keys, how="left")
    out["bad"] = out["bad"].fillna(0).astype(int)
    return out[keys + ["home", "away", "bad"]]


def official_cuts(ev: pd.DataFrame, rot: pd.DataFrame, tol: float = CUT_TOLERANCE) -> pd.DataFrame:
    """`ev` (jugadas en orden de partidos con rotación oficial) con una fila de cambio sin jugadores (`kind` 'sub', sin
    equipo, `seq` -1) en cada instante en que cambia la rotación oficial y el jugada a jugada no tiene ninguna tanda de
    cambios a `tol` segundos o menos, dentro del periodo: falta ese cambio en el jugada a jugada (en `0042200116`,
    Derrick White sale a los 339 s y el siguiente cambio anotado es a los 370 s). Va detrás de las jugadas de ese
    instante (la que para el juego; los tiros libres siguen a su falta). `seg` se renumera; el resto de columnas de la
    fila nueva, vacías o las de la jugada anterior del mismo periodo (el marcador). Un cambio antes de la primera
    jugada de su periodo no se corta: no hay nada que separar (en 1997-2026 no pasa)."""
    ev = ev.reset_index(drop=True)
    spells = rot[rot["out_s"] > rot["in_s"]]
    changes = pd.concat([spells[["game_id", "in_s"]].rename(columns={"in_s": "t"}),
                         spells[["game_id", "out_s"]].rename(columns={"out_s": "t"})]).drop_duplicates()
    changes = changes[changes["game_id"].isin(set(ev["game_id"]))]
    t = changes["t"].to_numpy(dtype=float)
    period = np.where(t < 4 * PERIOD_SECONDS, t // PERIOD_SECONDS + 1,
                      5 + (t - 4 * PERIOD_SECONDS) // OVERTIME_SECONDS).astype(int)
    changes = changes.assign(period=period)
    changes = changes[(changes["t"] > period_start(changes["period"]) + tol)
                      & (changes["t"] < period_end(changes["period"]) - tol)]
    subs = ev.loc[ev["kind"].eq("sub"), ["game_id", "elapsed"]].astype({"elapsed": float}).sort_values("elapsed")
    near = pd.merge_asof(changes.sort_values("t"), subs.assign(near=True), left_on="t", right_on="elapsed",
                         by="game_id", direction="nearest", tolerance=tol)
    changes = near.loc[near["near"].isna(), ["game_id", "period", "t"]]
    if changes.empty:
        return ev
    rows = ev.groupby(["game_id", "period"]).indices
    reached = ev.groupby(["game_id", "period"])["elapsed"].cummax().to_numpy(dtype=float)
    pos, at, gid_of, per_of = [], [], [], []
    for (gid, per), grp in changes.groupby(["game_id", "period"]):
        r = rows.get((gid, per))
        if r is None:
            continue
        ts = grp["t"].to_numpy()
        idx = np.searchsorted(reached[r], ts, side="right")
        idx, ts = idx[idx > 0], ts[idx > 0]   # antes de la primera jugada del periodo no hay nada que separar
        pos += [r[i] if i < len(r) else r[-1] + 1 for i in idx]
        at += ts.tolist()
        gid_of += [gid] * len(idx)
        per_of += [per] * len(idx)
    if not pos:
        return ev
    pos = np.asarray(pos)
    new = ev.loc[pos - 1].copy()   # la jugada anterior, del mismo periodo
    new = new.assign(game_id=gid_of, period=per_of, kind="sub", elapsed=at, seq=-1, court=False, tech_foul=False,
                     inbound_tov=False)
    for c in ("team", "person", "sub_out", "sub_in", "ft_n", "ft_of", "made", "poss_end"):
        if c in new:
            new[c] = pd.Series(pd.NA, index=new.index, dtype=ev[c].dtype)
    for c in ("sub_in_name", "ft_type", "foul_sub", "reb_type"):
        if c in new:
            new[c] = None
    key = np.concatenate([np.arange(len(ev)) * 2.0, pos * 2.0 - 1])
    out = pd.concat([ev, new], ignore_index=True).iloc[np.argsort(key, kind="stable")].reset_index(drop=True)
    out["seg"] = segment_ids(out)
    return out


def merge_spells(rot: pd.DataFrame) -> pd.DataFrame:
    """Rotación oficial con los ratos seguidos de cada jugador unidos en uno (uno empieza cuando acaba el anterior: sale
    y vuelve a entrar en el mismo instante, o un rato de 0 s pegado a otro), con la suma de su +/-."""
    keys = ["game_id", "team", "person"]
    r = rot.sort_values(keys + ["in_s", "out_s"], kind="stable").reset_index(drop=True)
    prev = r.groupby(keys)["out_s"].shift()
    block = (prev.isna() | (r["in_s"] > prev + TIME_EPS)).cumsum()
    return r.groupby(block, sort=False).agg(game_id=("game_id", "first"), team=("team", "first"),
                                            person=("person", "first"), in_s=("in_s", "min"), out_s=("out_s", "max"),
                                            pt_diff=("pt_diff", "sum")).reset_index(drop=True)


def official_credit(ev: pd.DataFrame, segs: pd.DataFrame, rot: pd.DataFrame, games: pd.DataFrame) -> pd.Series:
    """`credit_seg` con los puntos que caen en un cambio repartidos como el +/- oficial. Una jugada con puntos en el
    instante en que acaba un tramo y empiezan otros (o su tramo de crédito, si es un tiro libre) puede ir a cualquiera
    de ellos: se mueve la que acerca más el +/- de cada jugador en cada uno de sus ratos en pista al de la rotación
    oficial (`pt_diff`), una a una mientras alguna mejore. `segs`: tramos con sus quintetos (game_id, period, seg,
    start, end, home, away); `rot`: rotación oficial (`load_official`) de los mismos partidos, con sus ratos seguidos
    unidos (`merge_spells`): si no, quien sale y vuelve a entrar en un instante contaría dos veces en un tramo de 0 s
    de ese instante (Antigravity, ronda 9). Un rato de 0 s solo cuenta en los tramos de 0 s de su instante."""
    rot = merge_spells(rot)
    credit = ev["credit_seg"].copy()
    pts = play_points(ev)
    q = (pts["home_pts"] - pts["away_pts"]).astype(float)
    scoring = q.ne(0) & ev["game_id"].isin(set(rot["game_id"]))
    g = games.set_index("game_id")
    seg_by_game = {k: v.sort_values(["period", "seg"]).reset_index(drop=True) for k, v in segs.groupby("game_id")}
    rot_by_game = dict(tuple(rot.groupby("game_id")))
    for gid, plays in ev[scoring].groupby("game_id"):
        s, r = seg_by_game.get(gid), rot_by_game.get(gid)
        if s is None or r is None:
            continue
        home_id = g.at[gid, "home_id"]
        is_home = r["team"].eq(home_id).to_numpy()
        lineup = np.where(is_home[:, None], s["home"].to_numpy()[None, :], s["away"].to_numpy()[None, :])
        member = np.vectorize(lambda p, ls: p in ls, otypes=[bool])(r["person"].to_numpy()[:, None], lineup)
        start = s["start"].to_numpy()[None, :]
        zero = (s["end"] <= s["start"]).to_numpy()[None, :]
        in_s, out_s = r["in_s"].to_numpy()[:, None], r["out_s"].to_numpy()[:, None]
        # un tramo sin duración es del rato que acaba en su instante y del que empieza en él (según su quinteto)
        within = (in_s - TIME_EPS <= start) & np.where(zero, start <= out_s + TIME_EPS, start < out_s - TIME_EPS)
        sign = np.where(is_home, 1.0, -1.0)[:, None]
        mat = sign * (member & within)
        index = {(p, sg): j for j, (p, sg) in enumerate(zip(s["period"], s["seg"]))}
        cur = np.array([index.get((p, c), -1) for p, c in zip(plays["period"], credit[plays.index])])
        if (cur < 0).any():
            continue
        qs = q[plays.index].to_numpy()
        cands = []
        for k, (p, at) in enumerate(zip(plays["period"], plays["elapsed"].astype(float))):
            near = np.flatnonzero((s["period"].to_numpy() == p) & (s["start"].to_numpy() - TIME_EPS <= at)
                                  & (at <= s["end"].to_numpy() + TIME_EPS))
            cands.append(sorted(set(near) | {cur[k]}))
        resid = mat @ np.bincount(cur, weights=qs, minlength=len(s)) - r["pt_diff"].to_numpy()
        score = np.abs(resid).sum()
        while score > 0:
            best = None
            for k, options in enumerate(cands):
                for c in options:
                    if c == cur[k]:
                        continue
                    new = resid + qs[k] * (mat[:, c] - mat[:, cur[k]])
                    gain = score - np.abs(new).sum()
                    if gain > 1e-9 and (best is None or gain > best[0]):
                        best = (gain, k, c, new)
            if best is None:
                break
            _, k, c, resid = best
            score, cur[k] = np.abs(resid).sum(), c
        credit[plays.index] = s["seg"].to_numpy()[cur]
    return credit


def validate_games(stints: pd.DataFrame, games: pd.DataFrame, roster: pd.DataFrame,
                   team_box: pd.DataFrame, official: pd.DataFrame | None = None,
                   rotation: pd.DataFrame | None = None) -> pd.DataFrame:
    """`game_validated` y `possessions_validated` por partido (ver el docstring del módulo). `official`: posesiones
    oficiales (game_id, team, possessions; `load_official`), que sustituyen a la estimación del box score donde las hay.
    `rotation`: rotación oficial (`load_official`); en sus partidos vale también que el +/- de todos los jugadores
    cuadre con la suma de su `pt_diff` en lugar de con el box score (la NBA no siempre reparte igual en los dos los
    puntos que caen en un cambio, y cada uno tiene a veces algún error suelto)."""
    tot = player_totals(stints, games)
    box = roster[["game_id", "nba_person_id", "minutes", "plus_minus"]].rename(columns={"nba_person_id": "person"})
    box = box[box["game_id"].isin(stints["game_id"].unique())]
    m = tot.merge(box, on=["game_id", "person"], how="outer")
    minutes_ok = (m["seconds"].fillna(0) - m["minutes"].fillna(0) * 60).abs().le(MINUTES_TOLERANCE)
    on_court_in_box = m["seconds"].isna() | m["minutes"].notna() | m["plus_minus_y"].notna()
    ours = m["plus_minus_x"].fillna(0)
    pm_ok = ours.eq(m["plus_minus_y"]) | (m["seconds"].isna() & m["plus_minus_y"].fillna(0).eq(0))
    rows_ok = minutes_ok & on_court_in_box
    game_ok = (rows_ok & pm_ok.fillna(False)).groupby(m["game_id"]).all()
    if rotation is not None and not rotation.empty:
        rot_pm = rotation.groupby(["game_id", "person"])["pt_diff"].sum()
        by_rot = rot_pm.reindex(pd.MultiIndex.from_arrays([m["game_id"], m["person"]])).fillna(0).to_numpy()
        rot_ok = (rows_ok & ours.eq(by_rot) & m["game_id"].isin(set(rotation["game_id"]))).groupby(m["game_id"]).all()
        game_ok = game_ok | rot_ok.reindex(game_ok.index, fill_value=False)

    g = games.set_index("game_id")
    poss = stints.groupby("game_id").agg(home_poss=("home_poss", "sum"), away_poss=("away_poss", "sum"),
                                         periods=("period", "max"), bad=("bad", "max"))
    est = team_box.assign(est=team_box["fga"] - team_box["orb"] + team_box["tov"] + 0.44 * team_box["fta"])
    est = est.set_index(["game_id", "franchise_id"])["est"]
    if official is not None and not official.empty:  # las posesiones oficiales, donde las hay, mandan sobre la fórmula
        off = official.set_index(["game_id", "team"])["possessions"].rename_axis(["game_id", "franchise_id"])
        est = off[~off.index.duplicated()].combine_first(est)
    home_est = pd.Series([est.get((gid, g.at[gid, "home_id"]), np.nan) for gid in poss.index], index=poss.index)
    away_est = pd.Series([est.get((gid, g.at[gid, "away_id"]), np.nan) for gid in poss.index], index=poss.index)
    rel_ok = ((poss["home_poss"] - home_est).abs().le(POSS_TOLERANCE * home_est)
              & (poss["away_poss"] - away_est).abs().le(POSS_TOLERANCE * away_est))
    alt_ok = (poss["home_poss"] - poss["away_poss"]).abs().le(poss["periods"])
    out = pd.DataFrame({"game_validated": game_ok.reindex(poss.index).fillna(False) & poss["bad"].eq(0),
                        "possessions_validated": (rel_ok & alt_ok).fillna(False)})
    return out.astype(bool).rename_axis("game_id").reset_index()


def reconstruct(events: pd.DataFrame, people: pd.DataFrame, games: pd.DataFrame, roster: pd.DataFrame,
                team_box: pd.DataFrame, rotation: pd.DataFrame | None = None,
                official: pd.DataFrame | None = None,
                only_failing: set | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Tramos de los partidos de `events` y el estado de cada partido (`status`: ok, sin jugada a jugada, sin
    sustituciones, marcador distinto o quinteto incompleto) y si su marcador es la suma de sus canastas (`by_value`;
    si no, es el de origen).

    - `events`: jugadas normalizadas (load_season) en orden de partido.
    - `people`: participantes adicionales (game_id, seq, person).
    - `games`: game_id, home_id, away_id, home_pts, away_pts.
    - `roster`: box score por jugador (game_id, nba_person_id, franchise_id, player_name, minutes, plus_minus, starter).
    - `team_box`: box score por equipo (game_id, franchise_id, fga, orb, tov, fta).
    - `rotation`, `official`: rotación y posesiones oficiales (`load_official`; opcionales). En los partidos con
      rotación oficial coherente se hace también una versión con sus quintetos y con los puntos que caen en un cambio
      repartidos como su +/- (`official_credit`), y se queda la que mejor valida (si empatan, la de la rotación). Una
      tercera, la de la rotación cortando también en los cambios oficiales que faltan en el jugada a jugada
      (`official_cuts`), solo se usa si valida mejor que las otras dos. Las posesiones se validan contra las oficiales.
    - `only_failing`: partidos (los de temporada regular) en los que los quintetos de la rotación solo se prueban si la
      versión del jugada a jugada no pasa las dos validaciones. Esas validaciones sí usan el +/- y las posesiones
      oficiales de todos los partidos que los tengan.
    """
    status = pd.Series("no_pbp", index=pd.Index(games["game_id"], name="game_id"))
    g = games.set_index("game_id")
    # equipo de cada jugada: el de origen o, si falta, el del jugador en el box score
    team_of = roster.set_index(["game_id", "nba_person_id"])["franchise_id"]
    team_of = team_of[~team_of.index.duplicated()]
    idx = pd.MultiIndex.from_arrays([events["game_id"], events["person"].fillna(-1).astype("int64")])
    by_box = pd.Series(team_of.reindex(idx).to_numpy(), index=events.index).astype("Int64")
    events, by_value = score_by_value(alias_teams(events.assign(team=events["team"].fillna(by_box)), games), games)
    last = events.groupby("game_id")[["home_score", "away_score"]].last()
    score_ok = last["home_score"].eq(g["home_pts"].reindex(last.index)) & last["away_score"].eq(g["away_pts"].reindex(last.index))
    has_subs = events.loc[events["kind"].eq("sub"), "game_id"].unique()
    status.loc[last.index] = "score_mismatch"
    status.loc[score_ok[score_ok].index] = "no_subs"
    keep = score_ok[score_ok].index.intersection(pd.Index(has_subs))
    status.loc[keep] = "ok"
    ev = events[events["game_id"].isin(keep)].copy()

    def _status() -> pd.DataFrame:
        return status.rename("status").reset_index().assign(by_value=status.index.isin(by_value))

    if ev.empty:
        return pd.DataFrame(), _status()

    home = ev["game_id"].map(g["home_id"]).astype("Int64")
    away = ev["game_id"].map(g["away_id"]).astype("Int64")
    ev.loc[~(ev["team"].eq(home) | ev["team"].eq(away)).fillna(False), "team"] = pd.NA
    ev["sub_in"], name_candidates = resolve_sub_names(ev, roster)
    ev["elapsed"] = ev["elapsed"].clip(period_start(ev["period"]), period_end(ev["period"]))
    ev["seg"] = segment_ids(ev)
    ev["credit_seg"], cause = _causing_foul(ev, home)
    ev.loc[retained_free_throws(ev, cause), "ft_type"] = "retain"

    # quién aparece en pista en cada periodo (equipo según el box score; si no está, el de la jugada)
    own = ev.loc[ev["court"].fillna(False) & ev["person"].notna(), ["game_id", "period", "seq", "person", "team"]]
    extra = people.merge(ev[["game_id", "seq", "period"]], on=["game_id", "seq"]).assign(team=pd.NA)
    appear = pd.concat([own, extra], ignore_index=True)
    appear["person"] = appear["person"].astype("int64")
    by_box = team_of.reindex(pd.MultiIndex.from_arrays([appear["game_id"], appear["person"]])).to_numpy()
    appear["team"] = pd.Series(by_box, index=appear.index).astype("Int64").fillna(appear["team"].astype("Int64"))
    appear = appear.dropna(subset=["team"])
    ev["sub_in"] = resolve_by_evidence(ev, appear, roster, name_candidates)
    subs = ev.loc[ev["kind"].eq("sub"), ["game_id", "period", "seq", "seg", "team", "sub_in", "sub_out"]]

    ev["poss_end"] = possession_ends(ev, (home + away - ev["team"]))
    foul_credit = ev["credit_seg"].copy()
    ev["credit_seg"] = possession_credit(ev)

    periods = ev[["game_id", "period"]].drop_duplicates()
    periods = periods.assign(home_id=periods["game_id"].map(g["home_id"]), away_id=periods["game_id"].map(g["away_id"]))
    starters = infer_starters(appear, subs)
    sub_people = pd.concat([subs[["game_id", "period", "sub_in"]].rename(columns={"sub_in": "person"}),
                            subs[["game_id", "period", "sub_out"]].rename(columns={"sub_out": "person"})]).dropna()
    active = pd.concat([appear[["game_id", "period", "person"]], sub_people.astype({"person": "int64"})])

    def _pass(st: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        d = {k: set(v) for k, v in st.groupby(["game_id", "period", "team"])["person"]}
        segs = build_segments(ev, run_lineups(periods, subs, d), games)
        return merge_segments(segs), segs

    first, _ = _pass(starters)
    starters = fill_starters(starters, periods, active, roster, player_totals(first, games))
    stints, segs = _pass(starters)

    rot_ids: set = set()
    rot = None
    if rotation is not None and not rotation.empty:
        rot = alias_teams(rotation[rotation["game_id"].isin(keep)], games)
        last_period = ev.groupby("game_id")["period"].max()
        rot_ids = rotation_games(rot, games, pd.Series(period_end(last_period), index=last_period.index))
        rot = rot[rot["game_id"].isin(rot_ids)]
    off_poss = alias_teams(official, games) if official is not None and not official.empty else None

    def _checked(st: pd.DataFrame, sg: pd.DataFrame, plays: pd.DataFrame) -> tuple[pd.DataFrame, set]:
        """Sin los partidos con algún quinteto que no es de cinco o con un jugador en los dos equipos (no se pueden
        representar: se devuelven aparte) y con las validaciones de cada partido."""
        full = (st["home"].map(len).eq(5) & st["away"].map(len).eq(5)
                & pd.Series([h.isdisjoint(a) for h, a in zip(st["home"], st["away"])], index=st.index, dtype=bool))
        broken = set(st.loc[~full, "game_id"])
        st = st[~st["game_id"].isin(broken)].reset_index(drop=True)
        checks = validate_games(st, games, roster, team_box, off_poss, rot if rot_ids else None)
        wrong = off_lineup_games(plays, people, sg, games, roster) | ejected_on_court_games(plays, st)
        checks.loc[checks["game_id"].isin(wrong), "game_validated"] = False
        return st.merge(checks, on="game_id", how="left"), broken

    stints, broken = _checked(stints, segs, ev)
    if only_failing and rot_ids:
        valid = stints.loc[stints["game_validated"] & stints["possessions_validated"], "game_id"]
        rot_ids -= set(only_failing) & set(valid)
        rot = rot[rot["game_id"].isin(rot_ids)]
    if rot_ids:
        # Versión con la rotación oficial: sus quintetos y los puntos que caen en un cambio repartidos como su +/-
        # (antes de apuntar las posesiones, para que el rebote tras el último tiro libre y la violación de carril
        # sigan a su tiro libre). Se queda, partido a partido, la versión que mejor valida; si empatan, esta.
        def rotation_version(plays: pd.DataFrame) -> pd.DataFrame:
            times = segment_times(plays)
            moves = plays.loc[plays["kind"].eq("sub") & plays["seq"].ne(-1),
                              ["game_id", "period", "seq", "seg", "team", "sub_in", "sub_out"]]
            lineups = rotation_lineups(rot, times, games, moves)
            plays["credit_seg"] = official_credit(plays, times.merge(lineups, on=["game_id", "period", "seg"]), rot,
                                                  games)
            plays["credit_seg"] = possession_credit(plays)
            rsegs = build_segments(plays, lineups, games)
            return _checked(merge_segments(rsegs), rsegs, plays)[0]

        def rank(st: pd.DataFrame) -> pd.Series:
            """Las dos validaciones > minutos y +/- > posesiones > ninguna (0) > no se puede representar (-1)."""
            v = st.groupby("game_id")[["game_validated", "possessions_validated"]].first().astype(int)
            gv, pv = v["game_validated"], v["possessions_validated"]
            return (4 * (gv & pv) + 2 * gv + pv).reindex(sorted(rot_ids), fill_value=-1)

        rstints = rotation_version(ev[ev["game_id"].isin(rot_ids)].assign(credit_seg=foul_credit))
        by_rot, by_pbp = rank(rstints), rank(stints[stints["game_id"].isin(rot_ids)])
        use_rot = set(by_rot.index[by_rot.ge(by_pbp) & by_rot.ge(0)])
        # Tercera versión: la de la rotación cortando también los tramos en los cambios oficiales que faltan en el
        # jugada a jugada (`official_cuts`). Solo si valida mejor que las otras dos: no cambia los partidos que ya
        # validan (ahí los cortes del jugada a jugada bastan, o los cambios que faltan no cambian nada).
        cut = official_cuts(ev[ev["game_id"].isin(rot_ids)], rot)
        cut["credit_seg"], _ = _causing_foul(cut, cut["game_id"].map(g["home_id"]).astype("Int64"))
        cstints = rotation_version(cut)
        use_cut = set(rank(cstints).index[rank(cstints).gt(np.maximum(by_rot, by_pbp))])
        use_rot -= use_cut
        stints = pd.concat([stints[~stints["game_id"].isin(use_rot | use_cut)],
                            rstints[rstints["game_id"].isin(use_rot)], cstints[cstints["game_id"].isin(use_cut)]],
                           ignore_index=True)
        broken -= use_rot | use_cut
    status.loc[list(broken)] = "incomplete_lineup"
    return stints, _status()


# ---------------------------------------------------------------------------------------------------------------------
# Tabla Silver
# ---------------------------------------------------------------------------------------------------------------------

def _wide(stints: pd.DataFrame, xref: dict[int, str]) -> pd.DataFrame:
    """Columnas home/away_player_1..5 (ID BBRef) y home/away_nba_person_1..5 (ID NBA), ordenadas por player_id
    (los nulos al final) y después por ID NBA."""
    out = {}
    for side in SIDES:
        ordered = stints[side].map(lambda s: sorted(s, key=lambda p: (xref.get(p) is None, xref.get(p) or "", p)))
        arr = np.array(ordered.tolist(), dtype="int64")
        for k in range(5):
            out[f"{side}_player_{k + 1}"] = pd.Series(arr[:, k], index=stints.index).map(xref)
            out[f"{side}_nba_person_{k + 1}"] = arr[:, k]
    return pd.DataFrame(out, index=stints.index)


COLUMNS = (
    ["game_id", "season", "season_type", "game_date", "stint_number", "period", "start_seconds", "end_seconds",
     "duration_seconds",
     "home_franchise_id", "home_team_abbr", "away_franchise_id", "away_team_abbr"]
    + [f"{s}_player_{k}" for s in SIDES for k in range(1, 6)]
    + [f"{s}_nba_person_{k}" for s in SIDES for k in range(1, 6)]
    + ["home_score_start", "away_score_start", "score_diff_start", "home_pts", "away_pts", "home_poss", "away_poss",
       "game_validated", "possessions_validated"]
)


def official_games(rotation: pd.DataFrame, official: pd.DataFrame,
                   games: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """La rotación y las posesiones oficiales (`load_official`) de los partidos de `games` (game_id, season,
    season_type). Las de playoffs y play-in son obligatorias: si falta una de las dos entera, falla (Bronze sin
    descargar, y los quintetos o las posesiones de playoffs saldrían peor sin que nada lo dijera), y avisa de los
    partidos de temporadas acabadas a los que les falta alguna de las dos, o uno de sus dos equipos. Las de temporada
    regular son opcionales (solo hacen falta en los partidos que no validan sin ellas): se usan las que haya y se dice
    de cuántos partidos de temporadas acabadas están."""
    ids = set(games["game_id"])
    rotation, official = rotation[rotation["game_id"].isin(ids)], official[official["game_id"].isin(ids)]
    post = games[games["season_type"].ne("regular")]
    has_post = [df["game_id"].isin(set(post["game_id"])).any() for df in (rotation, official)]
    if not post.empty and not all(has_post):
        raise FileNotFoundError(f"Falta la rotación o las posesiones oficiales de playoffs y play-in en "
                                f"{paths.NBA_API_GAMES}: descárgalas con "
                                "`python -m src.ingestion.download_nba_rotations` (unas 2 horas)")

    def both_teams(df: pd.DataFrame) -> set:
        n = df.groupby("game_id")["team"].nunique()
        return set(n.index[n.ge(2)])

    whole = both_teams(rotation) & both_teams(official)
    done = games[games["season"].le(paths.LAST_COMPLETE_SEASON)]
    regular = done.loc[done["season_type"].eq("regular"), "game_id"]
    print(f"     datos oficiales de temporada regular: {regular.isin(whole).sum():,} de {len(regular):,} partidos")
    missing = sorted(set(done.loc[done["season_type"].ne("regular"), "game_id"]) - whole)
    if missing:
        print(f"     AVISO: {len(missing):,} partidos de playoffs y play-in de temporadas acabadas sin rotación o "
              f"posesiones oficiales de sus dos equipos ({', '.join(missing[:5])}{'...' if len(missing) > 5 else ''}): "
              "vuelve a ejecutar la descarga")
    return rotation, official


def build_lineup_stints(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    games = con.execute("""
        SELECT game_id, season, season_type, game_date, home_franchise_id AS home_id, away_franchise_id AS away_id,
               home_team_abbr, away_team_abbr, home_pts, away_pts
        FROM silver_games WHERE season >= ?""", [FIRST_LINEUP_SEASON]).df()
    roster = con.execute("""
        SELECT game_id, nba_person_id, franchise_id, player_name, minutes, plus_minus, starter
        FROM silver_player_games WHERE season >= ?""", [FIRST_LINEUP_SEASON]).df()
    team_box = con.execute("SELECT game_id, franchise_id, fga, orb, tov, fta FROM silver_team_games WHERE season >= ?",
                           [FIRST_LINEUP_SEASON]).df()
    xref = dict(con.execute("SELECT nba_person_id, player_id FROM xref_players").fetchall())
    rotation, official = official_games(*load_official(), games)
    print(f"     rotación oficial: {rotation['game_id'].nunique():,} partidos; posesiones oficiales: "
          f"{official['game_id'].nunique():,} partidos")
    register_wyatt(con)
    parts, statuses = [], []
    for season in sorted(games["season"].unique()):
        start = time.time()
        events, people = load_season(con, int(season))
        gs = games[games["season"].eq(season)]
        ids = set(gs["game_id"])
        stints, status = reconstruct(events, people, gs, roster[roster["game_id"].isin(ids)],
                                     team_box[team_box["game_id"].isin(ids)],
                                     rotation[rotation["game_id"].isin(ids)], official[official["game_id"].isin(ids)],
                                     only_failing=set(gs.loc[gs["season_type"].eq("regular"), "game_id"]))
        statuses.append(status)
        if not stints.empty:
            parts.append(stints)
        ok = status["status"].eq("ok").sum()
        print(f"     {season}: {ok:>5,} de {len(status):,} partidos, {len(stints):>7,} tramos ({time.time() - start:4.1f}s)")
    con.execute("DROP TABLE wyatt_pbp")
    status = pd.concat(statuses, ignore_index=True)
    print("     estado de los partidos: " + ", ".join(f"{k} {v:,}" for k, v in status["status"].value_counts().items()))
    lost = status.loc[status["status"].ne("ok"), "game_id"]
    lost = sorted(set(lost) & set(games.loc[games["season_type"].ne("regular")
                                            & games["season"].le(paths.LAST_COMPLETE_SEASON), "game_id"]))
    if lost:
        print(f"     AVISO: {len(lost)} partidos de playoffs y play-in de temporadas acabadas sin quintetos "
              f"({', '.join(lost[:5])}{'...' if len(lost) > 5 else ''}): si son de los incompletos en Eoin, "
              "ejecuta `python -m src.ingestion.download_nba_pbp` (un minuto) y otra vez el pipeline")
    # si sube mucho, se ha dejado de leer bien cuánto vale alguna jugada (los tramos saldrían casi igual, sin aviso)
    origin = status.loc[status["status"].ne("no_pbp") & ~status["by_value"], "game_id"]
    print(f"     con el marcador de origen (sus canastas no suman el resultado final): {len(origin):,} partidos")
    return to_table(pd.concat(parts, ignore_index=True), games, xref)


def to_table(stints: pd.DataFrame, games: pd.DataFrame, xref: dict[int, str]) -> pd.DataFrame:
    """Tabla final (`COLUMNS`) a partir de los tramos de `reconstruct`. `games`: game_id, season, season_type,
    game_date, home_id, away_id, home_team_abbr, away_team_abbr. `xref`: nba_person_id → player_id."""
    meta = games.set_index("game_id")
    df = pd.concat([stints, _wide(stints, xref)], axis=1)
    for c in ("season", "season_type", "game_date", "home_team_abbr", "away_team_abbr"):
        df[c] = df["game_id"].map(meta[c])
    df["home_franchise_id"] = df["game_id"].map(meta["home_id"])
    df["away_franchise_id"] = df["game_id"].map(meta["away_id"])
    df = df.rename(columns={"start": "start_seconds", "end": "end_seconds"})
    df["duration_seconds"] = df["end_seconds"] - df["start_seconds"]
    df["score_diff_start"] = df["home_score_start"] - df["away_score_start"]
    return df[COLUMNS].sort_values(["game_id", "stint_number"]).reset_index(drop=True)
