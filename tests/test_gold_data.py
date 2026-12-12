"""Tests de datos sobre Gold (marcador `data`): invariantes de cobertura, unicidad y consistencia."""
from __future__ import annotations

import pandas as pd
import pytest

from src.common import paths

pytestmark = pytest.mark.data
SEASONS = range(paths.FIRST_SEASON, paths.LAST_COMPLETE_SEASON + 1)


def q(con, sql):
    return con.execute(sql).fetchall()


@pytest.mark.parametrize(
    "table, key",
    [
        ("fact_game", "game_id"),
        ("fact_team_game", "game_id, franchise_id"),
        ("fact_player_game", "game_id, nba_person_id"),
        ("fact_player_season", "season, season_type, player_id, team_abbr"),
        ("fact_team_season", "season, season_type, team_abbr"),
        ("fact_playoff_series", "series_id"),
        ("dim_player", "player_id"),
        ("dim_team_season", "season, team_abbr"),
        ("obt_player_season", "season, player_id"),
        ("obt_team_season", "season, team_abbr"),
    ],
)
def test_keys_are_unique(gold, table, key):
    dup = q(gold, f"SELECT COUNT(*) FROM (SELECT {key} FROM {table} GROUP BY ALL HAVING COUNT(*) > 1)")[0][0]
    assert dup == 0, f"{table}: {dup} claves duplicadas ({key})"


def test_every_season_has_regular_and_playoff_data(gold):
    df = gold.execute("""
        SELECT season,
               (SELECT COUNT(*) FROM fact_game g WHERE g.season = s.season AND season_type = 'regular') AS rs_games,
               (SELECT COUNT(*) FROM fact_game g WHERE g.season = s.season AND season_type = 'playoffs') AS po_games,
               (SELECT COUNT(*) FROM fact_player_season p WHERE p.season = s.season AND season_type = 'regular') AS rs_players,
               (SELECT COUNT(*) FROM fact_player_season p WHERE p.season = s.season AND season_type = 'playoffs') AS po_players,
               (SELECT COUNT(*) FROM fact_team_season t WHERE t.season = s.season AND season_type = 'playoffs') AS po_teams
        FROM dim_season s WHERE season_complete
    """).df()
    assert set(df["season"]) == set(SEASONS)
    empty = df[(df[["rs_games", "po_games", "rs_players", "po_players", "po_teams"]] == 0).any(axis=1)]
    assert empty.empty, f"temporadas con algún bloque vacío:\n{empty}"


def test_regular_season_games_match_official_records(gold):
    """Nº de partidos = suma de victorias+derrotas de los equipos / 2 (balances oficiales de BBRef).

    Exacto desde 1958. Antes se toleran ±2: los desempates de división (1948, 1950, 1956, 1957) llevan ID de
    temporada regular pero no cuentan en los balances oficiales, y en 1954 falta 1 partido en todas las fuentes."""
    df = gold.execute("""
        SELECT e.season, g.n, e.expected FROM
          (SELECT season, SUM(w + l) / 2 AS expected FROM fact_team_season WHERE season_type = 'regular' GROUP BY 1) e
          JOIN (SELECT season, COUNT(*) AS n FROM fact_game WHERE season_type = 'regular' GROUP BY 1) g USING (season)
        WHERE e.season <= 2026
    """).df()
    diff = (df["n"] - df["expected"]).abs()
    modern = df[(df["season"] >= 1958) & (diff > 0)]
    early = df[(df["season"] < 1958) & (diff > 2)]
    assert modern.empty, f"partidos de más/menos desde 1958:\n{modern}"
    assert early.empty, f"diferencias > 2 antes de 1958:\n{early}"


def test_champions_complete_and_verified(gold):
    df = gold.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete ORDER BY season").df()
    assert df["champion_abbr"].notna().all()
    ref = pd.read_csv(paths.REFERENCE_DIR / "nba_champions_reference.csv")
    merged = ref.merge(df, on="season")
    assert (merged["champion"] == merged["champion_abbr"]).all()


def test_playoff_team_wins_equal_series_games(gold):
    """Las victorias de playoffs de cada equipo cuadran con las series."""
    bad = q(gold, """
        WITH s AS (
            SELECT season, winner_franchise_id AS f, winner_wins AS w FROM fact_playoff_series
            UNION ALL SELECT season, loser_franchise_id, loser_wins FROM fact_playoff_series
        )
        SELECT COUNT(*) FROM (SELECT season, f, SUM(w) AS w FROM s GROUP BY ALL) s
        JOIN fact_team_season t ON t.season = s.season AND t.franchise_id = s.f AND t.season_type = 'playoffs'
        WHERE s.w <> t.w AND s.season <> 1954
    """)[0][0]
    assert bad == 0


def test_no_aba_and_percentages_in_unit_scale(gold):
    assert q(gold, "SELECT COUNT(*) FROM fact_player_season WHERE lg NOT IN ('NBA', 'BAA')")[0][0] == 0
    mx = q(gold, "SELECT MAX(usg_pct), MAX(trb_pct), MAX(fg_pct) FROM fact_player_season WHERE mp > 500")[0]
    assert all(v <= 1 for v in mx)


def test_latest_season_awards_present(gold):
    winners = q(gold, f"SELECT award FROM fact_award_vote WHERE season = {paths.LAST_COMPLETE_SEASON} AND winner")
    assert {"mvp", "roy", "dpoy", "smoy", "mip"} <= {w[0] for w in winners}
    n = q(gold, f"SELECT COUNT(*) FROM fact_all_league WHERE season = {paths.LAST_COMPLETE_SEASON} AND selection_type = 'All-NBA'")[0][0]
    assert n == 15


def test_salaries_cover_1991_to_last_season(gold):
    seasons = {r[0] for r in q(gold, "SELECT DISTINCT season FROM fact_salary")}
    assert set(range(1991, paths.LAST_COMPLETE_SEASON + 1)) <= seasons


def test_player_xref_coverage(gold):
    rate = q(gold, "SELECT AVG(CASE WHEN nba_person_id IS NOT NULL THEN 1 ELSE 0 END) FROM dim_player WHERE to_season >= 1997")[0][0]
    assert rate > 0.97
