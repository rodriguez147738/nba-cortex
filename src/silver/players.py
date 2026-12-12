"""Silver · jugadores: ficha única (ID BBRef) y cruce con el ID oficial NBA."""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze
from src.common.text import normalize_name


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
    xref["nba_person_id"] = xref["nba_person_id"].astype("int64")
    return xref.sort_values("player_id").reset_index(drop=True)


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
    df = df.merge(xref[["player_id", "nba_person_id"]], on="player_id", how="left")
    df = df.merge(nba_bio, on="nba_person_id", how="left")
    df["nba_person_id"] = df["nba_person_id"].astype("Int64")
    for col in ("draft_year", "draft_round", "draft_number", "height_in", "weight_lb"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    df["hall_of_fame"] = df["hall_of_fame"].astype(bool)
    return df.sort_values("player_id").reset_index(drop=True)
