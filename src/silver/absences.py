"""Silver · ausencias por partido: jugadores que estaban en el equipo y no jugaron, con el motivo.

Fuentes:
- Eoin Moore PlayerStatistics (1996-97 en adelante): filas sin participación con comentario
  ("DNP - Coach's Decision", "DND - Sprained Left Ankle", "NWT - Personal", "Inactive - Injury/Illness"…).
  Silver.player_games las descarta porque el jugador no jugó; aquí se conservan.
- Wyatt inactive_players (2005-06 a 2022-23): lista oficial de inactivos, sin motivo. Se añade si Eoin no trae a ese
  jugador en ese partido con comentario.
- Eoin sin comentario y sin participación (2021-22 entera, unas 1.000 por temporada en las demás): dnp con categoría
  `unknown` solo si otra fuente confirma que no jugó (jugada a jugada de Wyatt o, sin él, hoopR; ver
  participation.py), y salvo que Wyatt lo dé como inactivo.
Controles (revisiones de Codex y Antigravity de la PR #3): el equipo que falta en origen se deduce de la localía. Solo
se descarta una ausencia ante una contradicción comprobada: el jugador jugó ese mismo día con otro equipo; esa
temporada jugó con un mismo equipo distinto antes y después de la fecha y nunca con este; aún no lo habían elegido en
el draft y no había jugado; o el partido trae en origen la plantilla de otra temporada (SHIFTED_ROSTER_GAMES).
La cobertura no es uniforme (ver docs/arquitectura_datos.md).
Sirve para saber quién faltó y por qué (Chris Paul, partidos 6 y 7 de la final del Oeste de 2018: lesión), base del
impacto "con y sin" un jugador y de los what-if. Antes de 1996-97 no hay registro de ausencias.
"""
from __future__ import annotations

import re

import duckdb
import pandas as pd

from src.common import bronze

STATUS = {"DNP": "dnp", "DND": "dnd", "DNT": "dnt", "NWT": "nwt", "INACTIVE": "inactive"}
# Orden de prioridad: el primer patrón que encaja decide la categoría.
# - La lesión va antes que el descanso ("Rest - Sore Lower Back" o "Right Knee Rest" son la gestión de una dolencia
#   concreta) y antes que "no está con el equipo" ("Not With Team - Ruptured Right Patella Tendon" es una lesión).
# - "Planned Recovery Day" es descanso: "recovery" a secas no se toma como lesión.
CATEGORIES = [
    ("suspension", r"suspen|disciplin|team rules|conduct detrimental"),
    ("coach_decision", r"coach"),
    ("personal", r"personal|family|bereave|birth of|paternity|funeral"),
    ("injury_illness", r"injur|illness|sick|virus|covid|protocol|surgery|sprain|strain|sore|fracture|broken|"
                       r"concuss|tendin|tendon|\bribs\b|\bshins?\b|tonsil|fibrillation|arrhythm|contusion|bruise|knee|ankle|hamstring|groin|calf|achilles|wrist|"
                       r"finger|thumb|shoulder|elbow|quad|spasm|inflammation|rehab|plantar|meniscus|infection|"
                       r"respiratory|hernia|poison|recondition|migraine|headache|dehydrat|stomach|gastro|nausea|"
                       r"append|lacerat|disloc|stress reaction|cardiac|heart|clot|abdominal|oblique|lumbar|nerve|"
                       r"vertigo|throat|influenza|metacarp|fractu|thigh|cornea|osteitis|health and safety|herniated|"
                       r"bronchit|pneumon|asthma|discectomy|patell|ruptur|surg|pulmonary|lung|kidney|"
                       r"anemi|chicken ?pox|fever|pneumothorax|"
                       # palabras cortas, solo enteras ("leg" no debe encajar en "college", ni "disc" en "disciplinary")
                       r"\b(?:ill|flu|torn|tear|foot|toe|hip|hand|neck|rib|heel|leg|eye|nose|jaw|acl|mcl|disc|disk|"
                       r"inj)\b|"
                       # "back" es la espalda, no el "back-to-back" del descanso
                       r"(?<!to-)(?<!to )\bback\b(?!-to-back| to back)"),
    ("not_with_team", r"not (?:yet )?with team|g league|assignment|two-way|g-league|\btrade"),
    ("rest", r"\brest\b|load management|recovery day"),
]
# El comentario empieza por el estado: "DNP - Coach's Decision", "DND - Rest", "NWT_LEAGUE_SUSPENSION",
# "Did Not Dress", "DNT - Flu"…
STATUS_PREFIX = r"^\W*(DNP|DND|DNT|NWT|Inactive|Did Not Dress|Did Not Play|Did Not Travel|Not With Team)(?![A-Za-z])[\s_-]*"
STATUS_WORDS = {"did not dress": "DND", "did not play": "DNP", "did not travel": "DNT", "not with team": "NWT"}
# Partidos cuya lista de ausentes en origen mezcla la plantilla de otra temporada: 0040200111 (playoffs de 2003) trae
# a Mourning, Damon Jones y Santiago, que llegaron a NJN y MIL en 2003-04 (3ª revisión de Codex de la PR #3). En ellos
# solo valen las ausencias de quien jugó con ese equipo esa temporada.
SHIFTED_ROSTER_GAMES = ("0040200111",)


def classify(comment: pd.Series) -> pd.DataFrame:
    """Separa el comentario de origen en estado (dnp/dnd/nwt/inactive), categoría y motivo."""
    text = comment.fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()

    def strip_status(s: pd.Series) -> tuple[pd.Series, pd.Series]:
        found = s.str.extract(STATUS_PREFIX, flags=re.IGNORECASE, expand=False).str.lower()
        return (found.replace(STATUS_WORDS).str.upper(),
                s.str.replace(STATUS_PREFIX, "", regex=True, flags=re.IGNORECASE).str.strip(" .\"'-"))

    first, rest = strip_status(text)
    # estado repetido ("DND - Did Not Dress", "DNP - NWT", "DND - Inactive"): el segundo es el más concreto
    second, rest = strip_status(rest)
    reason = rest.str.replace("_", " ").str.strip(" .\"'-")
    status = second.fillna(first).map(STATUS).fillna("other")
    category = pd.Series("other", index=text.index)
    undecided = pd.Series(True, index=text.index)
    for name, pattern in CATEGORIES:
        hit = undecided & reason.str.contains(pattern, case=False, regex=True)
        category[hit] = name
        undecided &= ~hit
    category[undecided & status.eq("nwt")] = "not_with_team"
    # sin motivo ("DND" a secas) no se sabe la categoría: `other` queda para motivos que no encajan en ninguna
    # ("NWT" a secas sí dice algo: no estaba con el equipo)
    category[reason.eq("") & status.ne("nwt")] = "unknown"
    return pd.DataFrame({"status": status, "category": category, "reason": reason.replace("", pd.NA)})


def build_player_game_absences(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    eoin = con.execute(
        f"""
        SELECT {bronze.gid('gameId')} AS game_id, CAST(personId AS BIGINT) AS nba_person_id,
               TRIM(COALESCE(firstName, '') || ' ' || COALESCE(lastName, '')) AS player_name,
               CAST(playerteamId AS BIGINT) AS src_franchise_id, home = 1 AS is_home, comment
        FROM {bronze.eoin('PlayerStatistics')}
        """
    ).df()
    blank = eoin["comment"].fillna("").str.strip().eq("")
    eoin = pd.concat([eoin.drop(columns="comment"), classify(eoin["comment"])], axis=1).assign(source="eoin")
    # Fila sin comentario (2021-22 entera; unas 1.000 por temporada en las demás): dnp con motivo desconocido, pero
    # solo si otra fuente confirma que no jugó (silver.player_game_evidence; filtro abajo).
    eoin.loc[blank, ["status", "category"]] = ["dnp", "unknown"]
    eoin["blank"] = blank
    wyatt = con.execute(
        f"""
        SELECT {bronze.gid('game_id')} AS game_id, CAST(player_id AS BIGINT) AS nba_person_id,
               TRIM(COALESCE(first_name, '') || ' ' || COALESCE(last_name, '')) AS player_name,
               CAST(team_id AS BIGINT) AS src_franchise_id
        FROM {bronze.wyatt('inactive_players')}
        """
    ).df().assign(status="inactive", category="unknown", reason=pd.NA, source="wyatt", blank=False, is_home=pd.NA)
    # Wyatt solo cede ante una fila de Eoin con comentario: un inactivo oficial dice más que una fila en blanco
    commented = eoin[~eoin["blank"]]
    known = set(zip(commented["game_id"], commented["nba_person_id"], strict=True))
    wyatt = wyatt[[k not in known for k in zip(wyatt["game_id"], wyatt["nba_person_id"], strict=True)]]
    wyatt_keys = set(zip(wyatt["game_id"], wyatt["nba_person_id"], strict=True))
    in_wyatt = pd.Series([k in wyatt_keys for k in zip(eoin["game_id"], eoin["nba_person_id"], strict=True)],
                         index=eoin.index)
    eoin = eoin[~(eoin["blank"] & in_wyatt)]
    both = pd.concat([eoin.sort_values("blank", kind="stable"), wyatt], ignore_index=True)
    both = both.drop_duplicates(["game_id", "nba_person_id"])
    con.register("absences_raw", both)
    con.register("shifted_roster_games", pd.DataFrame({"game_id": list(SHIFTED_ROSTER_GAMES)}))
    df = con.execute(
        """
        WITH stints AS (
            -- primer y último partido de cada jugador con cada equipo en cada temporada
            SELECT nba_person_id, season, franchise_id, MIN(game_date) AS first_date, MAX(game_date) AS last_date
            FROM silver_player_games GROUP BY ALL
        ), a AS (
            -- equipo: el de origen o, si falta (2001, 2022…: 8.385 filas), el de su lado de la pista
            SELECT r.*, g.season, g.season_type, g.game_date,
                   COALESCE(CAST(r.src_franchise_id AS BIGINT),
                            CASE WHEN r.is_home THEN g.home_franchise_id
                                 WHEN NOT r.is_home THEN g.away_franchise_id END) AS franchise_id,
                   g.home_franchise_id, g.away_franchise_id
            FROM absences_raw r JOIN silver_games g USING (game_id)
        )
        SELECT a.game_id, a.season, a.season_type, a.game_date, a.nba_person_id, x.player_id, a.player_name,
               a.franchise_id, t.team_abbr, a.status, a.category, a.reason, a.source
        FROM a
        LEFT JOIN xref_players x ON x.nba_person_id = a.nba_person_id
        LEFT JOIN xref_teams t ON t.season = a.season AND t.franchise_id = a.franchise_id
        LEFT JOIN silver_player_game_evidence e ON e.game_id = a.game_id AND e.nba_person_id = a.nba_person_id
        -- si el jugador aparece como participante en ese partido, no es una ausencia
        WHERE NOT EXISTS (SELECT 1 FROM silver_player_games p
                          WHERE p.game_id = a.game_id AND p.nba_person_id = a.nba_person_id)
          AND a.franchise_id IN (a.home_franchise_id, a.away_franchise_id)
          -- fila sin comentario: solo desde 1997 y si se confirma que no jugó (el jugada a jugada manda; sin él,
          -- hoopR, que ya solo dice "no jugó" con DNP explícito o sin el jugador en un partido que tiene)
          AND (NOT a.blank OR (a.season >= 1997
                               AND (e.in_pbp = FALSE OR (e.in_pbp IS NULL AND e.hoopr_played = FALSE))))
          -- Solo se descarta una ausencia ante una contradicción comprobada; no por no haber jugado con ese equipo
          -- (novatos lesionados todo el año: Embiid 2015, Holmgren 2023; fichajes que solo juegan playoffs:
          -- Shaquille Harrison, LAL 2023; traspasados lesionados: Fultz, ORL 2019). Revisiones de la PR #3.
          -- 1) El mismo día jugó con otro equipo (traspaso): la fila de origen está en el equipo equivocado.
          AND NOT EXISTS (SELECT 1 FROM silver_player_games p
                          WHERE p.nba_person_id = a.nba_person_id AND p.game_date = a.game_date
                            AND p.franchise_id <> a.franchise_id)
          -- 2) Esa temporada jugó con UN MISMO equipo distinto antes y después de la fecha, y nunca con este (Joe
          --    Smith, DNP de MIL en los playoffs de 2003 mientras los jugaba con MIN). Con equipos distintos antes y
          --    después es un paso intermedio real: Westbrook, LAL -> UTA (4 inactivos) -> LAC en 2023; Kenny
          --    Anderson, POR -> TOR -> BOS en 1998.
          AND NOT (EXISTS (SELECT 1 FROM stints s
                           WHERE s.nba_person_id = a.nba_person_id AND s.season = a.season
                             AND s.franchise_id <> a.franchise_id
                             AND s.first_date < a.game_date AND s.last_date > a.game_date)
                   AND NOT EXISTS (SELECT 1 FROM silver_player_games p
                                   WHERE p.nba_person_id = a.nba_person_id AND p.season = a.season
                                     AND p.franchise_id = a.franchise_id))
          -- 3) Aún no lo habían elegido en el draft (la temporada termina el año del draft o antes) y no había jugado
          --    nunca: T.J. Ford y Planinic en 0040200111. Con partidos jugados, el año de draft de origen está mal
          --    (Randell Jackson, WAS 1999; Reggie Hanson, BOS 1998).
          AND NOT (COALESCE(a.season <= (SELECT MAX(pl.draft_year) FROM silver_players pl
                                         WHERE pl.nba_person_id = a.nba_person_id AND pl.draft_year > 0), FALSE)
                   AND NOT EXISTS (SELECT 1 FROM silver_player_games p
                                   WHERE p.nba_person_id = a.nba_person_id AND p.season <= a.season))
          -- 4) Partido con la plantilla de otra temporada en origen: solo quien jugó con ese equipo esa temporada
          AND NOT (a.game_id IN (SELECT game_id FROM shifted_roster_games)
                   AND NOT EXISTS (SELECT 1 FROM silver_player_games p
                                   WHERE p.nba_person_id = a.nba_person_id AND p.season = a.season
                                     AND p.franchise_id = a.franchise_id))
        ORDER BY a.game_date, a.game_id, t.team_abbr, a.player_name
        """
    ).df()
    con.unregister("absences_raw")
    con.unregister("shifted_roster_games")
    df["franchise_id"] = df["franchise_id"].astype("Int64")
    return df
