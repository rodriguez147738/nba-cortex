"""Tiros de regular por quinteto. Solo se crea una tabla temporal en la conexión de lectura."""

REPLACEMENTS = (
    "0021900821",
    "0021900877",
    "0021900878",
    "0021900879",
    "0021900880",
    "0021900881",
    "0021900882",
    "0021900883",
)


def prepare(con, eoin, nba):
    """Sustitución completa por partido, sin mezclar eventos de ambas fuentes."""
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE shots AS
        WITH events AS (
          SELECT lpad(gameId,10,'0') game_id, period, clock, personId, teamId, playerteamId,
                 trim(actionType) kind, xLegacy, yLegacy, description, shotResult, filename = ? official
          FROM read_parquet(?, union_by_name=true, filename=true)
          WHERE trim(actionType) IN ('Made Shot','Missed Shot','2pt','3pt','heave')
        )
        SELECT g.season, game_id, e.period::INTEGER period_no, try_cast(personId AS BIGINT) pid,
               CASE WHEN kind='heave' AND try_cast(personId AS BIGINT)=0
                    THEN coalesce(try_cast(teamId AS BIGINT),try_cast(playerteamId AS BIGINT)) END heave_team,
               CASE WHEN e.period<=4 THEN e.period*720 ELSE 2880+(e.period-4)*300 END
                   - try_cast(regexp_extract(clock,'PT([0-9]+)M',1) AS INTEGER)*60
                   - try_cast(regexp_extract(clock,'M([0-9.]+)S',1) AS DOUBLE) elapsed,
               sqrt(xLegacy::DOUBLE ** 2 + yLegacy::DOUBLE ** 2)/10 distance_ft,
               kind='Made Shot' OR coalesce(shotResult,'') LIKE '%Made%' made,
               CASE WHEN kind IN ('2pt','3pt','heave') THEN kind<>'2pt'
                    ELSE coalesce(description,'') ILIKE '%3PT%' END is_three, official
        FROM events e JOIN fact_game g USING(game_id) JOIN dim_season d USING(season)
        WHERE g.season BETWEEN 1997 AND 2026 AND d.season_complete AND g.season_type='regular'
          AND official=list_contains(?,game_id)
    """,
        [str(nba), [str(eoin), str(nba)], list(REPLACEMENTS)],
    )


def match(con, year):
    """Una fila por evento. Conserva los no asignados para medir la cobertura."""
    return con.execute(
        """
        WITH s AS (
          SELECT row_number() OVER () shot_id, * FROM shots WHERE season=?
        ), l AS (
          SELECT game_id, period period_no, stint_number, start_seconds, end_seconds,
                 home_franchise_id,away_franchise_id,
                 [home_nba_person_1,home_nba_person_2,home_nba_person_3,home_nba_person_4,home_nba_person_5] h,
                 [away_nba_person_1,away_nba_person_2,away_nba_person_3,away_nba_person_4,away_nba_person_5] a
          FROM fact_lineup_stint WHERE season=?
        )
        SELECT s.game_id, l.stint_number, coalesce(s.heave_team=l.home_franchise_id,list_contains(l.h,s.pid)) is_home,
               s.pid, s.distance_ft,
               s.distance_ft<6 is_rim, s.made, s.is_three, s.official
        FROM s LEFT JOIN l ON s.game_id=l.game_id AND s.period_no=l.period_no
           AND s.elapsed BETWEEN l.start_seconds AND l.end_seconds
           AND (list_contains(l.h,s.pid) OR list_contains(l.a,s.pid)
                OR s.heave_team IN (l.home_franchise_id,l.away_franchise_id))
        QUALIFY row_number() OVER (
            PARTITION BY s.shot_id ORDER BY (l.start_seconds<s.elapsed) DESC,l.stint_number
        )=1
    """,
        [year, year],
    ).df()


def counts(con, year, matched):
    """Compara con el box de cada lado incluso si no se asignó ningún tiro."""
    actual = matched.groupby(["game_id", "is_home"]).size().rename("assigned")
    box = con.execute(
        """
        SELECT game_id, is_home, season, season_type, fga FROM fact_team_game
        WHERE season=? AND season_type='regular' AND game_id IN (SELECT game_id FROM fact_lineup_stint WHERE season=?)
    """,
        [year, year],
    ).df()
    result = box.join(actual, on=["game_id", "is_home"], validate="1:1")
    result["assigned"] = result.assigned.fillna(0).astype(int)
    result["diff"] = result.assigned - result.fga
    return result
