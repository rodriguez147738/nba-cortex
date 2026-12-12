"""Silver · equipos por temporada: cruce entre la abreviatura de BBRef (Sumitro) y el ID de franquicia NBA."""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import bronze, paths
from src.common.text import normalize_name

# Nombres de BBRef -> nombres alternativos con los que aparecen en las fuentes NBA (Eoin/Wyatt)
TEAM_ALIASES: dict[str, list[str]] = {
    "fort wayne pistons": ["ft wayne zollner pistons"],
    "los angeles clippers": ["la clippers"],
    "new orleans oklahoma city hornets": ["oklahoma city hornets", "new orleans hornets"],
    "sheboygan red skins": ["sheboygan redskins"],
}


def _nba_team_names(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """(season, nombre normalizado, franchise_id) observados en partidos de Eoin y Wyatt."""
    df = con.execute(
        f"""
        WITH e AS (
            SELECT {bronze.season_sql('gameId')} AS season, hometeamCity AS city, hometeamName AS name, hometeamId AS tid
            FROM {bronze.eoin('Games')}
            UNION ALL
            SELECT {bronze.season_sql('gameId')}, awayteamCity, awayteamName, awayteamId FROM {bronze.eoin('Games')}
        ), w AS (
            SELECT {bronze.season_sql('game_id')} AS season, team_name_home AS full_name, team_id_home AS tid
            FROM {bronze.wyatt('game')}
            UNION ALL
            SELECT {bronze.season_sql('game_id')}, team_name_away, team_id_away FROM {bronze.wyatt('game')}
        )
        SELECT DISTINCT season, TRIM(COALESCE(city, '') || ' ' || COALESCE(name, '')) AS full_name, CAST(tid AS BIGINT) AS tid FROM e
        UNION
        SELECT DISTINCT season, full_name, CAST(tid AS BIGINT) FROM w
        """
    ).df()
    df["norm"] = df["full_name"].map(normalize_name)
    return df.drop_duplicates(["season", "norm", "tid"])


def build_team_seasons_xref(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    st = con.execute(
        f"""
        -- La columna 'playoffs' de Sumitro no es fiable (2026 sin actualizar, equipos de play-in marcados en 2025):
        -- la clasificación se deriva en Gold de los partidos de playoffs realmente jugados.
        SELECT season, lg, REPLACE(team, '*', '') AS team_name, abbreviation AS team_abbr
        FROM {bronze.sumitro('Team Abbrev')}
        WHERE lg IN ('NBA', 'BAA')
        """
    ).df()
    nba = _nba_team_names(con)
    lookup: dict[tuple[int, str], set[int]] = {}
    for row in nba.itertuples(index=False):
        lookup.setdefault((row.season, row.norm), set()).add(int(row.tid))

    def resolve(season: int, name: str) -> int | None:
        norm = normalize_name(name)
        for candidate in [norm, *TEAM_ALIASES.get(norm, [])]:
            ids = lookup.get((season, candidate))
            if ids and len(ids) == 1:
                return next(iter(ids))
        return None

    st["franchise_id"] = [resolve(s, n) for s, n in zip(st["season"], st["team_name"])]
    # Relleno: la misma abreviatura en la temporada anterior/siguiente pertenece a la misma franquicia
    st = st.sort_values(["team_abbr", "season"])
    st["franchise_id"] = st.groupby("team_abbr")["franchise_id"].transform(lambda s: s.ffill().bfill())
    st["franchise_id"] = st["franchise_id"].astype("Int64")
    st["season_complete"] = st["season"] <= paths.LAST_COMPLETE_SEASON
    return st.sort_values(["season", "team_abbr"]).reset_index(drop=True)[
        ["season", "lg", "team_abbr", "team_name", "franchise_id", "season_complete"]
    ]
