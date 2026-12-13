"""Silver · jugadores: ficha única (ID BBRef) y cruce con el ID oficial NBA.

El cruce (`player_xref`) se hace en cuatro pasadas, de más a menos estricta: nombre + nacimiento, nacimiento +
apellido, nombre + debut y, para lo que queda, equipo + temporada (T-05). Cada ID NBA aparece una sola vez. Un
jugador BBRef tiene un ID NBA principal y, si la fuente le dio otro en algunos partidos (Ed O'Bannon, 709 y 77741),
filas `alias` para ese segundo ID: `dim_player` usa solo el principal.
"""
from __future__ import annotations

from difflib import SequenceMatcher

import duckdb
import pandas as pd

from src.common import bronze
from src.common.text import normalize_name

# Parecido mínimo de dos nombres (o apellidos) escritos distinto: "Tannenbaum"/"Tanenbaum", "Wang Zhi-zhi"/"Wang Zhizhi"
NAME_RATIO = 0.85


def _unique_pairs(df: pd.DataFrame) -> pd.DataFrame:
    """Se queda solo con emparejamientos 1 a 1 (sin ambigüedad en ninguno de los dos lados)."""
    df = df[~df["player_id"].duplicated(keep=False)]
    return df[~df["nba_person_id"].duplicated(keep=False)]


def match_players(bb: pd.DataFrame, nba: pd.DataFrame) -> pd.DataFrame:
    """Empareja jugadores BBRef y NBA en 3 pasadas de más a menos estricta.

    bb:  player_id, norm, birth_date, from_season
    nba: nba_person_id, norm, birth_date, from_season
    """
    matched: list[pd.DataFrame] = []
    passes = [
        ("name+birth", ["norm", "birth_date"], None),
        ("birth+last_name", ["birth_date", "last"], None),
        ("name+debut", ["norm"], 1),
    ]
    bb = bb.assign(last=bb["norm"].str.split().str[-1])
    nba = nba.assign(last=nba["norm"].str.split().str[-1])
    for method, keys, tolerance in passes:
        left = bb[~bb["player_id"].isin(pd.concat(matched)["player_id"] if matched else [])]
        right = nba[~nba["nba_person_id"].isin(pd.concat(matched)["nba_person_id"] if matched else [])]
        left, right = left.dropna(subset=keys), right.dropna(subset=keys)
        m = left.merge(right, on=keys, suffixes=("", "_nba"))
        if tolerance is not None:
            m = m[(m["from_season"] - m["from_season_nba"]).abs() <= tolerance]
        m = _unique_pairs(m[["player_id", "nba_person_id"]].drop_duplicates())
        matched.append(m.assign(match_method=method))
    return pd.concat(matched, ignore_index=True)


def similar_names(a: str, b: str) -> bool:
    """Dos nombres normalizados que pueden ser la misma persona: mismo apellido ("Johnny Kerr"/"Red Kerr"), los mismos
    nombres en otro orden ("Jianlian Yi"/"Yi Jianlian"), uno contenido en otro ("Nene"/"Nene Hilario") o casi iguales."""
    ta, tb = a.split(), b.split()
    if not ta or not tb:
        return False
    if ta[-1] == tb[-1] or set(ta) <= set(tb) or set(tb) <= set(ta):
        return True
    return (SequenceMatcher(None, a, b).ratio() >= NAME_RATIO
            or SequenceMatcher(None, ta[-1], tb[-1]).ratio() >= NAME_RATIO)


def _same_day_conflicts(cand: pd.DataFrame, matched: pd.DataFrame, nba_days: pd.DataFrame) -> pd.Index:
    """IDs NBA candidatos que juegan el mismo día que otro ID asignado al mismo jugador BBRef: una persona no juega
    dos veces el mismo día, así que son dos jugadores distintos (un novato sin ficha y un compañero con su apellido)."""
    ids = pd.concat([matched[["player_id", "nba_person_id"]], cand[["player_id", "nba_person_id"]]]).drop_duplicates()
    days = ids.merge(nba_days[["nba_person_id", "game_date"]].drop_duplicates(), on="nba_person_id")
    clash = days.groupby(["player_id", "game_date"])["nba_person_id"].transform("nunique") > 1
    return pd.Index(days.loc[clash, "nba_person_id"].unique())


def match_by_team_seasons(nba: pd.DataFrame, bb: pd.DataFrame, nba_ts: pd.DataFrame, bb_ts: pd.DataFrame,
                          matched: pd.DataFrame, nba_days: pd.DataFrame | None = None) -> pd.DataFrame:
    """Cuarta pasada (T-05): un ID NBA sin cruzar casa con el jugador BBRef que estuvo en TODOS sus equipos y
    temporadas y tiene un nombre parecido, si es el único. Resuelve apodos ("Double D"/"Dwight Davis"), el orden de los
    nombres asiáticos y los IDs NBA duplicados en origen. Si el jugador BBRef ya tenía ID NBA, el nuevo es un `alias`,
    y solo se acepta con el nombre idéntico y sin coincidir el mismo día con el otro ID.

    nba: nba_person_id, norm · bb: player_id, norm · nba_ts: nba_person_id, season, team_abbr, games ·
    bb_ts: player_id, season, team_abbr · matched: player_id, nba_person_id (pasadas anteriores) ·
    nba_days: nba_person_id, game_date (días jugados; opcional)
    """
    empty = pd.DataFrame(columns=["player_id", "nba_person_id", "match_method"])
    pending = nba_ts[~nba_ts["nba_person_id"].isin(matched["nba_person_id"])]
    if pending.empty:
        return empty
    keys = pending[["nba_person_id", "season", "team_abbr"]].drop_duplicates()
    needed = keys.groupby("nba_person_id").size().rename("needed")
    shared = (keys.merge(bb_ts[["player_id", "season", "team_abbr"]].drop_duplicates(), on=["season", "team_abbr"])
              .groupby(["nba_person_id", "player_id"]).size().rename("shared").reset_index())
    cand = shared.join(needed, on="nba_person_id")
    cand = cand[cand["shared"] == cand["needed"]]
    cand = cand.merge(nba[["nba_person_id", "norm"]].drop_duplicates("nba_person_id"), on="nba_person_id")
    cand = cand.merge(bb[["player_id", "norm"]].drop_duplicates("player_id"), on="player_id", suffixes=("", "_bb"))
    if cand.empty:  # p. ej. una temporada que Eoin ya trae y BBRef todavía no
        return empty
    similar = [similar_names(a, b) for a, b in zip(cand["norm"], cand["norm_bb"], strict=True)]
    cand = cand[pd.Series(similar, index=cand.index, dtype=bool)]
    cand = cand[~cand["nba_person_id"].duplicated(keep=False)]  # un único candidato por ID NBA
    if nba_days is not None and not cand.empty:
        cand = cand[~cand["nba_person_id"].isin(_same_day_conflicts(cand, matched, nba_days))]
    if cand.empty:
        return empty
    games = pending.groupby("nba_person_id")["games"].sum()
    cand = (cand.assign(games=cand["nba_person_id"].map(games))
            .sort_values(["player_id", "games", "nba_person_id"], ascending=[True, False, True]))
    # principal: el ID con más partidos de un jugador BBRef que aún no tenía ninguno; el resto, alias
    primary = ~cand["player_id"].isin(matched["player_id"]) & ~cand["player_id"].duplicated()
    cand = cand[primary | (cand["norm"] == cand["norm_bb"])]  # un alias exige el mismo nombre
    primary = primary.loc[cand.index]
    out = cand[["player_id", "nba_person_id"]].assign(match_method="alias")
    out.loc[primary.to_numpy(), "match_method"] = "team+season"
    return out.reset_index(drop=True)


def build_player_xref(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    bb = con.execute(
        f"""
        SELECT player_id, player, CAST(birth_date AS DATE) AS birth_date, "from" AS from_season
        FROM {bronze.sumitro('Player Career Info')}
        WHERE player_id IN (SELECT player_id FROM {bronze.sumitro('Player Totals')} WHERE lg IN ('NBA', 'BAA'))
        UNION ALL
        -- jugadores que solo disputaron playoffs (sin ficha en Sumitro): se cruzan por nombre + debut
        SELECT player_id, ANY_VALUE(REPLACE(player, '*', '')), NULL::DATE, MIN(season)
        FROM {bronze.bbref('playoffs_totals')}
        WHERE player_id IS NOT NULL
          AND player_id NOT IN (SELECT player_id FROM {bronze.sumitro('Player Career Info')})
        GROUP BY player_id
        """
    ).df()
    # Fichas NBA (Players.csv) + jugadores que solo aparecen en box scores
    nba = con.execute(
        f"""
        WITH p AS (
            SELECT personId AS nba_person_id, TRIM(COALESCE(firstName,'') || ' ' || COALESCE(lastName,'')) AS name,
                   CAST(birthDate AS DATE) AS birth_date, fromYear + 1 AS from_season
            FROM {bronze.eoin('Players')}
        ), b AS (
            SELECT personId AS nba_person_id, ANY_VALUE(TRIM(COALESCE(firstName,'') || ' ' || COALESCE(lastName,''))) AS name,
                   NULL::DATE AS birth_date, MIN({bronze.season_sql('gameId')}) AS from_season
            FROM {bronze.eoin('PlayerStatistics')}
            WHERE personId NOT IN (SELECT nba_person_id FROM p)
            GROUP BY personId
        )
        SELECT * FROM p UNION ALL SELECT * FROM b
        """
    ).df()
    bb["norm"] = bb["player"].map(normalize_name)
    nba["norm"] = nba["name"].map(normalize_name)
    bb["birth_date"] = pd.to_datetime(bb["birth_date"])
    nba["birth_date"] = pd.to_datetime(nba["birth_date"])
    xref = match_players(bb, nba)
    # equipos y temporadas de cada lado para la cuarta pasada: en la NBA, donde jugó de verdad (no basta estar
    # convocado); en BBRef, temporada regular (sin las filas totales de traspasados) y playoffs
    nba_ts = con.execute(
        f"""
        SELECT CAST(p.personId AS BIGINT) AS nba_person_id, t.season, t.team_abbr, COUNT(*) AS games
        FROM {bronze.eoin('PlayerStatistics')} p
        JOIN xref_teams t ON t.season = {bronze.season_sql('p.gameId')} AND t.franchise_id = CAST(p.playerteamId AS BIGINT)
        WHERE {bronze.type_sql('p.gameId')} IN ('regular', 'playoffs')
          AND (COALESCE(TRY_CAST(p.numMinutes AS DOUBLE), 0) > 0
               OR COALESCE(p.points, 0) + COALESCE(p.reboundsTotal, 0) + COALESCE(p.assists, 0)
                  + COALESCE(p.fieldGoalsAttempted, 0) + COALESCE(p.freeThrowsAttempted, 0) > 0)
        GROUP BY ALL
        """
    ).df()
    bb_ts = con.execute(
        f"""
        SELECT player_id, season, team AS team_abbr FROM {bronze.sumitro('Player Totals')}
        WHERE lg IN ('NBA', 'BAA') AND team <> 'TOT' AND NOT regexp_full_match(team, '\\dTM')
        UNION
        SELECT player_id, season, team_id FROM {bronze.bbref('playoffs_totals')} WHERE player_id IS NOT NULL
        """
    ).df()
    nba_days = con.execute(
        f"""
        SELECT DISTINCT CAST(personId AS BIGINT) AS nba_person_id, CAST(gameDateTimeEst AS DATE) AS game_date
        FROM {bronze.eoin('PlayerStatistics')}
        WHERE COALESCE(TRY_CAST(numMinutes AS DOUBLE), 0) > 0
           OR COALESCE(points, 0) + COALESCE(reboundsTotal, 0) + COALESCE(assists, 0)
              + COALESCE(fieldGoalsAttempted, 0) + COALESCE(freeThrowsAttempted, 0) > 0
        """
    ).df()
    xref = pd.concat([xref, match_by_team_seasons(nba, bb, nba_ts, bb_ts, xref, nba_days)], ignore_index=True)
    xref["nba_person_id"] = xref["nba_person_id"].astype("int64")
    return xref.sort_values(["player_id", "match_method"]).reset_index(drop=True)


def build_players(con: duckdb.DuckDBPyConnection, xref: pd.DataFrame) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT c.player_id, c.player AS player_name, c.pos AS position, c.ht_in_in AS height_in, c.wt AS weight_lb,
               CAST(c.birth_date AS DATE) AS birth_date, c.colleges, c."from" AS from_season, c."to" AS to_season,
               COALESCE(c.hof, FALSE) AS hall_of_fame
        FROM {bronze.sumitro('Player Career Info')} c
        WHERE c.player_id IN (SELECT player_id FROM {bronze.sumitro('Player Totals')} WHERE lg IN ('NBA', 'BAA'))
        """
    ).df()
    nba_bio = con.execute(
        f"""
        SELECT personId AS nba_person_id, country, TRY_CAST(draftYear AS INTEGER) AS draft_year,
               TRY_CAST(draftRound AS INTEGER) AS draft_round, TRY_CAST(draftNumber AS INTEGER) AS draft_number
        FROM {bronze.eoin('Players')}
        """
    ).df()
    # Jugadores que solo disputaron playoffs (p. ej. Luca Vildoza, 2022) no tienen ficha en Sumitro:
    # se añaden con lo que se sabe de ellos (nombre y temporadas) para que ninguna estadística quede huérfana.
    po_only = con.execute(
        f"""
        SELECT player_id, ANY_VALUE(REPLACE(player, '*', '')) AS player_name,
               MIN(season) AS from_season, MAX(season) AS to_season
        FROM {bronze.bbref('playoffs_totals')}
        WHERE player_id IS NOT NULL
          AND player_id NOT IN (SELECT player_id FROM {bronze.sumitro('Player Career Info')})
        GROUP BY player_id
        """
    ).df()
    df = pd.concat([df, po_only.assign(hall_of_fame=False)], ignore_index=True)
    # un ID NBA por jugador: el principal (los alias solo sirven para cruzar partidos)
    df = df.merge(xref.loc[xref["match_method"] != "alias", ["player_id", "nba_person_id"]], on="player_id", how="left")
    df = df.merge(nba_bio, on="nba_person_id", how="left")
    df["nba_person_id"] = df["nba_person_id"].astype("Int64")
    for col in ("draft_year", "draft_round", "draft_number", "height_in", "weight_lb"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    df["hall_of_fame"] = df["hall_of_fame"].astype(bool)
    return df.sort_values("player_id").reset_index(drop=True)
