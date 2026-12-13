"""Silver · ausencias por partido: jugadores que estaban en el equipo y no jugaron, con el motivo.

Fuentes:
- Eoin Moore PlayerStatistics (1996-97 en adelante): filas sin participación con comentario
  ("DNP - Coach's Decision", "DND - Sprained Left Ankle", "NWT - Personal", "Inactive - Injury/Illness"…).
  Silver.player_games las descarta porque el jugador no jugó; aquí se conservan.
- Wyatt inactive_players (2005-06 a 2022-23): lista oficial de inactivos, sin motivo. Se añade si Eoin no trae a ese
  jugador en ese partido con comentario.
- Eoin sin comentario y sin participación (2021-22 entera, unas 1.000 por temporada en las demás): dnp con categoría
  `unknown`, salvo que Wyatt lo dé como inactivo.
La cobertura no es uniforme: los inactivos de Wyatt solo existen de 2006 a 2023 (ver docs/arquitectura_datos.md).
Sirve para saber quién faltó y por qué (Chris Paul, partidos 6 y 7 de la final del Oeste de 2018: lesión), base del
impacto "con y sin" un jugador y de los what-if. Antes de 1996-97 no hay registro de ausencias.
"""
from __future__ import annotations

import re

import duckdb
import pandas as pd

from src.common import bronze

STATUS = {"DNP": "dnp", "DND": "dnd", "DNT": "dnt", "NWT": "nwt", "INACTIVE": "inactive"}
# Orden de prioridad: el primer patrón que encaja decide la categoría. La lesión va antes que el descanso: "Rest -
# Sore Lower Back" o "Right Knee Rest" son la gestión de una dolencia concreta, no descanso sin más.
CATEGORIES = [
    ("suspension", r"suspen|disciplin|team rules|conduct detrimental"),
    ("coach_decision", r"coach"),
    ("personal", r"personal|family|bereave|birth of|paternity|funeral"),
    ("not_with_team", r"not with team|g league|assignment|two-way|g-league|\btrade"),
    ("injury_illness", r"injur|illness|sick|virus|covid|protocol|surgery|sprain|strain|sore|fracture|broken|"
                       r"concussion|tendin|contusion|bruise|knee|ankle|hamstring|groin|calf|achilles|wrist|finger|"
                       r"thumb|shoulder|elbow|quad|spasm|inflammation|rehab|plantar|meniscus|infection|respiratory|"
                       r"hernia|poison|recondition|migraine|headache|dehydrat|stomach|gastro|nausea|append|lacerat|"
                       r"disloc|stress reaction|cardiac|heart|clot|abdominal|oblique|lumbar|nerve|vertigo|"
                       r"throat|influenza|metacarp|fractu|thigh|cornea|osteitis|health and safety|herniated|"
                       # palabras cortas, solo enteras ("leg" no debe encajar en "college", ni "disc" en "disciplinary")
                       r"\b(?:ill|flu|torn|tear|foot|toe|hip|hand|neck|rib|heel|leg|eye|nose|jaw|acl|mcl|disc|disk|"
                       r"recovery|recovering|inj)\b|"
                       # "back" es la espalda, no el "back-to-back" del descanso
                       r"(?<!to-)(?<!to )\bback\b(?!-to-back| to back)"),
    ("rest", r"\brest\b|load management"),
]
# El comentario empieza por el estado: "DNP - Coach's Decision", "DND - Rest", "NWT_LEAGUE_SUSPENSION",
# "Did Not Dress", "DNT - Flu"…
STATUS_PREFIX = r"^\W*(DNP|DND|DNT|NWT|Inactive|Did Not Dress|Did Not Play|Did Not Travel|Not With Team)(?![A-Za-z])[\s_-]*"
STATUS_WORDS = {"did not dress": "DND", "did not play": "DNP", "did not travel": "DNT", "not with team": "NWT"}


def classify(comment: pd.Series) -> pd.DataFrame:
    """Separa el comentario de origen en estado (dnp/dnd/nwt/inactive), categoría y motivo."""
    text = comment.fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    prefix = text.str.extract(STATUS_PREFIX, flags=re.IGNORECASE, expand=False).str.lower()
    prefix = prefix.replace(STATUS_WORDS).str.upper()
    reason = (text.str.replace(STATUS_PREFIX, "", regex=True, flags=re.IGNORECASE)
              .str.replace("_", " ").str.strip(" .\"'-"))
    status = prefix.map(STATUS).fillna("other")
    category = pd.Series("other", index=text.index)
    undecided = pd.Series(True, index=text.index)
    for name, pattern in CATEGORIES:
        hit = undecided & reason.str.contains(pattern, case=False, regex=True)
        category[hit] = name
        undecided &= ~hit
    category[undecided & status.eq("nwt")] = "not_with_team"
    # sin motivo ("DND" a secas) no se sabe la categoría: `other` queda para motivos que no encajan en ninguna
    category[reason.eq("")] = "unknown"
    return pd.DataFrame({"status": status, "category": category, "reason": reason.replace("", pd.NA)})


def build_player_game_absences(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    eoin = con.execute(
        f"""
        SELECT {bronze.gid('gameId')} AS game_id, CAST(personId AS BIGINT) AS nba_person_id,
               TRIM(COALESCE(firstName, '') || ' ' || COALESCE(lastName, '')) AS player_name,
               CAST(playerteamId AS BIGINT) AS franchise_id, comment
        FROM {bronze.eoin('PlayerStatistics')}
        """
    ).df()
    blank = eoin["comment"].fillna("").str.strip().eq("")
    eoin = pd.concat([eoin.drop(columns="comment"), classify(eoin["comment"])], axis=1).assign(source="eoin")
    # Fila sin comentario: en 2021-22 Eoin no trae ningún comentario (6.482 filas con 0 minutos) y en el resto de
    # temporadas faltan 500-1.600 al año. Si el jugador no figura como participante (NOT EXISTS abajo), estaba en el
    # partido y no jugó: dnp con motivo desconocido. Solo desde 1997, como el resto de ausencias.
    eoin.loc[blank, ["status", "category"]] = ["dnp", "unknown"]
    eoin["blank"] = blank
    wyatt = con.execute(
        f"""
        SELECT {bronze.gid('game_id')} AS game_id, CAST(player_id AS BIGINT) AS nba_person_id,
               TRIM(COALESCE(first_name, '') || ' ' || COALESCE(last_name, '')) AS player_name,
               CAST(team_id AS BIGINT) AS franchise_id
        FROM {bronze.wyatt('inactive_players')}
        """
    ).df().assign(status="inactive", category="unknown", reason=pd.NA, source="wyatt", blank=False)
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
    df = con.execute(
        """
        SELECT a.game_id, g.season, g.season_type, g.game_date, a.nba_person_id, x.player_id, a.player_name,
               a.franchise_id, t.team_abbr, a.status, a.category, a.reason, a.source
        FROM absences_raw a
        JOIN silver_games g USING (game_id)
        LEFT JOIN xref_players x ON x.nba_person_id = a.nba_person_id
        LEFT JOIN xref_teams t ON t.season = g.season AND t.franchise_id = a.franchise_id
        -- si el jugador aparece como participante en ese partido, no es una ausencia
        WHERE NOT EXISTS (SELECT 1 FROM silver_player_games p
                          WHERE p.game_id = a.game_id AND p.nba_person_id = a.nba_person_id)
          AND (a.franchise_id IN (g.home_franchise_id, g.away_franchise_id))
          AND (NOT a.blank OR g.season >= 1997)
        ORDER BY g.game_date, a.game_id, t.team_abbr, a.player_name
        """
    ).df()
    con.unregister("absences_raw")
    df["franchise_id"] = df["franchise_id"].astype("Int64")
    return df
