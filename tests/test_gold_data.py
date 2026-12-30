"""Tests de datos sobre Gold (marcador `data`): invariantes de cobertura, unicidad y consistencia."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from src.common import paths
from src.gold.build import on_off_sql
from src.ingestion.download_nba_pbp import GAMES as NBA_PBP_GAMES
from src.silver.box_scores import (
    UNRECORDED_IF_WHOLE_TEAM_ZERO,
    drop_copied_lines,
    load_corrections,
    load_missing_lines,
    load_score_corrections,
)

pytestmark = pytest.mark.data
SEASONS = range(paths.FIRST_SEASON, paths.LAST_COMPLETE_SEASON + 1)


def q(con, sql, params=None):
    return con.execute(sql, params).fetchall()


@pytest.fixture(scope="module")
def game_sums(gold):
    """games.game_player_sums, como la usa Silver: los jugadores tal como salen en cada partido, antes de la
    corrección con la temporada completa (drop_contradicted_by_bbref) y sin la evidencia de participación."""
    from src.common import bronze
    from src.silver.build import register_existing
    from src.silver.games import game_player_sums
    con = bronze.connect()
    try:
        register_existing(con)
        return game_player_sums(con)
    finally:
        con.close()


@pytest.mark.parametrize(
    "table, key",
    [
        ("fact_game", "game_id"),
        ("fact_team_game", "game_id, franchise_id"),
        ("fact_player_game", "game_id, nba_person_id"),
        ("fact_lineup_stint", "game_id, stint_number"),
        ("fact_player_season", "season, season_type, player_id, team_abbr"),
        ("fact_player_season", "season, season_type, player_id, stint"),
        ("fact_player_season_pbp", "season, player_id, team_abbr"),  # si se repitiera, la API sumaría dos veces la fila
        ("fact_player_playoff_on_off", "season, player_id"),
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


def test_stint_is_the_row_order_of_bbref(gold):
    """`stint` reproduce exactamente el orden de las filas de equipo de cada traspasado en el CSV de Sumitro (leído
    aquí con el módulo csv, que no reordena), en todas las temporadas."""
    import csv
    from collections import defaultdict

    expected = defaultdict(list)
    with (paths.SUMITRO / "Player Totals.csv").open(encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            if row["lg"] in ("NBA", "BAA") and row["team"] != "TOT" and row["team"][1:] != "TM":
                expected[(int(row["season"]), row["player_id"])].append(row["team"])
    expected = {k: v for k, v in expected.items() if len(v) > 1}
    got = {(s, p): teams for s, p, teams in q(gold, """
        SELECT season, player_id, list(team_abbr ORDER BY stint) FROM fact_player_season
        WHERE season_type = 'regular' AND stint > 0 GROUP BY ALL HAVING COUNT(*) > 1""")}
    assert len(expected) > 2800 and got == expected


def test_traded_players_keep_bbref_team_order(gold):
    """`stint` = orden de BBRef. Casos conocidos (también sin box score de jugador: Scolari 1951) y, donde hay
    fechas, el mismo orden que el primer partido con cada equipo salvo los que volvieron a un equipo o tienen un
    partido mal asignado (18 de 2.725 al escribir este test)."""
    known = {("scolafr01", 1951): ["WSC", "SYR"], ("duranke01", 2023): ["BRK", "PHO"],
             ("hardeja01", 2021): ["HOU", "BRK"], ("schrode01", 2025): ["BRK", "GSW", "DET"]}
    for (player_id, season), teams in known.items():
        got = q(gold, """SELECT list(team_abbr ORDER BY stint) FROM fact_player_season
                         WHERE player_id = ? AND season = ? AND season_type = 'regular' AND stint > 0""",
                [player_id, season])[0][0]
        assert got == teams, (player_id, season)
    same, total = q(gold, """
        WITH first AS (SELECT player_id, season, team_abbr, MIN(game_date) AS d FROM fact_player_game
                       WHERE season_type = 'regular' AND player_id IS NOT NULL GROUP BY ALL),
        stints AS (SELECT s.player_id, s.season, s.team_abbr, s.stint, f.d FROM fact_player_season s
                   JOIN first f USING (player_id, season, team_abbr)
                   WHERE s.season_type = 'regular' AND s.stint > 0 AND s.n_teams = 1 AND NOT s.is_season_total),
        orders AS (SELECT list(team_abbr ORDER BY stint) AS by_stint, list(team_abbr ORDER BY d) AS by_date
                   FROM stints GROUP BY player_id, season HAVING COUNT(*) > 1)
        SELECT COUNT(*) FILTER (WHERE by_stint = by_date), COUNT(*) FROM orders""")[0]
    assert total > 2500 and same / total > 0.99, (same, total)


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
    # una temporada sin referencia no puede contarse como verificada
    unverified = {r[0] for r in q(gold, "SELECT season FROM dim_season WHERE season_complete AND champion_verified IS NULL")}
    assert unverified == set(SEASONS) - set(ref["season"])


def test_regular_season_records_match_games(gold):
    """Victorias reconstruidas desde los partidos = balance oficial (BBRef), equipo a equipo, desde 1958.
    Detecta marcadores erróneos que cambian el ganador (p. ej. CLE-HOU 1975, 0027403014)."""
    bad = gold.execute("""
        WITH g AS (SELECT season, franchise_id, COUNT(*) FILTER (WHERE win) AS w, COUNT(*) FILTER (WHERE NOT win) AS l
                   FROM fact_team_game WHERE season_type = 'regular' GROUP BY ALL)
        SELECT t.season, t.team_abbr, t.w, g.w AS w_games, t.l, g.l AS l_games
        FROM fact_team_season t JOIN g USING (season, franchise_id)
        WHERE t.season_type = 'regular' AND t.season BETWEEN 1958 AND 2026 AND (t.w <> g.w OR t.l <> g.l)
    """).df()
    assert bad.empty, f"balances que no cuadran con los partidos:\n{bad}"


def test_made_playoffs_matches_playoff_games(gold):
    bad = gold.execute("""
        SELECT season, team_abbr, made_playoffs, po_g, champion FROM obt_team_season
        WHERE season_complete AND (made_playoffs <> (po_g IS NOT NULL) OR (champion AND NOT made_playoffs))
    """).df()
    assert bad.empty, f"made_playoffs incoherente:\n{bad}"
    n = q(gold, "SELECT COUNT(*) FROM obt_team_season WHERE season = 2026 AND made_playoffs")[0][0]
    assert n == 16


def test_incomplete_season_has_unknown_playoff_outcome(gold):
    """4ª revisión: en la temporada en curso el resultado de playoffs es desconocido (NULL), no 0/false."""
    rows = q(gold, """SELECT COUNT(*), COUNT(made_playoffs), COUNT(played_play_in), COUNT(playoff_series_won),
                             COUNT(reached_finals), COUNT(champion)
                      FROM obt_team_season WHERE NOT season_complete""")[0]
    assert rows[0] == 30 and rows[1:] == (0, 0, 0, 0, 0)
    complete = q(gold, """SELECT COUNT(*) FROM obt_team_season WHERE season_complete
                          AND (playoff_series_won IS NULL OR reached_finals IS NULL OR champion IS NULL)""")[0][0]
    assert complete == 0
    teams = json.loads((paths.GOLD_EXPORTS / "team_seasons.json").read_text(encoding="utf-8"))
    current = [t for t in teams if t["season"] == paths.LAST_COMPLETE_SEASON + 1]
    assert current and all(t["season_complete"] is False and t["champion"] is None
                           and t["playoff_series_won"] is None for t in current)


def test_player_games_consistent_with_game(gold):
    """Todo jugador-partido tiene equipo, y su localía y victoria son las del partido consolidado."""
    bad = q(gold, """
        SELECT COUNT(*) FROM fact_player_game p JOIN fact_team_game t USING (game_id, franchise_id)
        WHERE p.is_home <> t.is_home OR p.win <> t.win OR p.opp_franchise_id <> t.opp_franchise_id
    """)[0][0]
    orphans = q(gold, """
        SELECT COUNT(*) FROM fact_player_game p
        WHERE p.franchise_id IS NULL
           OR NOT EXISTS (SELECT 1 FROM fact_team_game t WHERE t.game_id = p.game_id AND t.franchise_id = p.franchise_id)
    """)[0][0]
    assert bad == 0 and orphans == 0, f"{bad} contradicciones, {orphans} sin equipo"


def test_starters_are_five_per_team_or_unknown(gold):
    bad = q(gold, """
        SELECT COUNT(*) FROM (SELECT game_id, franchise_id, COUNT(*) FILTER (WHERE starter) AS s, COUNT(starter) AS known
                              FROM fact_player_game GROUP BY ALL)
        WHERE known > 0 AND s <> 5
    """)[0][0]
    assert bad == 0


def test_box_scores_have_no_impossible_values(gold):
    for table in ("fact_player_game", "fact_team_game", "fact_team_season"):
        n = q(gold, f"""SELECT COUNT(*) FROM {table}
                        WHERE fg > fga OR fg3 > fg3a OR ft > fta OR fg3 > fg OR fg3a > fga OR orb + drb <> trb
                           OR orb > trb OR drb > trb
                           OR fg - fg3 > fga - fg3a OR 2 * fg + fg3 + ft <> pts""")[0][0]
        assert n == 0, f"{table}: {n} filas imposibles"


def test_cleaning_keeps_valid_values(gold):
    """Regresiones de la 2ª revisión: la limpieza no debe borrar datos válidos ni actuaciones reales."""
    # O'Bannon 1996: defensivos y total a 0 en origen en sus 64 partidos (sistemático) -> desconocidos en TODOS,
    # también en los 0/0/0 que ocultaban 47 rebotes; sus 65 ofensivos, que cuadran con la temporada, se conservan
    reb = q(gold, """SELECT SUM(orb), COUNT(drb), COUNT(trb), COUNT(*) FROM fact_player_game
                     WHERE player_name = 'Ed O''Bannon' AND season = 1996 AND season_type = 'regular'""")[0]
    assert reb == (65, 0, 0, 64)
    # Peeler 1995: la fila aislada 3/0/0 era de Anthony Miller -> sus ofensivos cuadran con la temporada oficial (62)
    peeler = q(gold, """SELECT SUM(orb) FROM fact_player_game WHERE player_id = 'peelean01' AND season = 1995
                        AND season_type = 'regular'""")[0][0]
    assert peeler == 62
    # Prosper, playoffs 2024: 53 s en pista con 0 minutos redondeados y +/- −2
    assert q(gold, "SELECT COUNT(*) FROM fact_player_game WHERE game_id = '0042300171' AND player_name LIKE '%Prosper'")[0][0] == 1


def test_historical_threes_kept_when_attempts_unknown(gold):
    """3ª revisión: 0 triples intentados con intentos en sus jugadores = intento no registrado, pero los ANOTADOS se
    conservan (cuadran con el marcador). Comprobación exacta equipo-partido, no un umbral global."""
    unrecorded = q(gold, """
        WITH p AS (SELECT game_id, franchise_id, SUM(fg3a) AS p_fg3a FROM fact_player_game GROUP BY ALL)
        SELECT COUNT(*) FROM fact_team_game t JOIN p USING (game_id, franchise_id) WHERE t.fg3a = 0 AND p.p_fg3a > 0
    """)[0][0]
    assert unrecorded == 0
    lost_made = q(gold, "SELECT COUNT(*) FROM fact_team_game WHERE season BETWEEN 1982 AND 1985 AND fg3 IS NULL AND fg IS NOT NULL")[0][0]
    assert lost_made == 0
    uta = q(gold, "SELECT fg3, fg3a FROM fact_team_season WHERE season = 1984 AND team_abbr = 'UTA' AND season_type = 'playoffs'")[0]
    assert uta[0] == 21 and uta[1] == 58   # 8ª revisión: el total de temporada se completa con BBRef (21 de 58)
    # SEA 1983 playoffs: 0 triples anotados (6 intentados por sus jugadores, intento de equipo no registrado)
    sea = q(gold, """SELECT fg, fg3, fg3a, ft, pts FROM fact_team_season
                     WHERE season = 1983 AND team_abbr = 'SEA' AND season_type = 'playoffs'""")[0]
    assert sea == (79, 0, 6, 35, 193)   # 8ª revisión: el intento de temporada sale de BBRef


# Cobertura de referencia de los años con triples no registrados (4ª revisión, verificada por Codex): una pérdida
# simultánea de fg, fg3 y ft no se ve en las invariantes, pero sí en el nº de filas conocidas y en las sumas.
# 1982 y 1983 suben (454 → 1.953 y 1.922 → 1.971 filas) porque los anotados que la fuente no trae se completan con
# sus jugadores cuando cuadran con el marcador (games.fill_from_players), salvo en 4 filas de 1982 en que los jugadores
# tal como salen en el partido no dan el marcador (games.game_player_sums).
HISTORICAL_SHOOTING = {  # season: (filas con fg3, suma fg3, suma fg, suma ft)
    1982: (1953, 1166, 84527, 41566),
    1983: (1971, 1071, 85763, 41177),
    1984: (2044, 1274, 88562, 46274),
    1985: (2022, 1825, 88571, 45672),
}


def test_historical_shooting_coverage_reference(gold):
    rows = gold.execute("""SELECT season, COUNT(fg3), SUM(fg3), SUM(fg), SUM(ft), COUNT(fg), COUNT(ft)
                           FROM fact_team_game WHERE season BETWEEN 1982 AND 1985 GROUP BY season""").fetchall()
    got = {r[0]: tuple(r[1:5]) for r in rows}
    assert got == HISTORICAL_SHOOTING
    assert all(r[1] == r[5] == r[6] for r in rows)  # fg, fg3 y ft conocidos en las mismas filas


# 8ª revisión: robos y tapones de equipo en playoffs = suma de los totales de jugador de BBRef (verificado por Codex)
PLAYOFF_STEALS_BLOCKS = {1981: (867, 608), 1982: (775, 615), 1983: (684, 517), 1984: (1224, 810), 1985: (1220, 740)}


def test_playoff_team_steals_blocks_match_bbref(gold):
    rows = q(gold, """SELECT season, SUM(stl), SUM(blk), COUNT(stl) = COUNT(*) FROM fact_team_season
                      WHERE season_type = 'playoffs' AND season BETWEEN 1981 AND 1985 GROUP BY 1""")
    assert {r[0]: (r[1], r[2]) for r in rows} == PLAYOFF_STEALS_BLOCKS
    assert all(r[3] for r in rows)
    atl = q(gold, "SELECT stl, blk FROM fact_team_season WHERE season = 1984 AND season_type = 'playoffs' AND team_abbr = 'ATL'")
    assert atl == [(39, 23)]
    # en todas las temporadas con robos y tapones, equipo = suma de BBRef
    diff = q(gold, """
        WITH p AS (SELECT season, team_abbr, SUM(stl) stl, SUM(blk) blk FROM fact_player_season
                   WHERE season_type = 'playoffs' AND NOT (is_season_total AND n_teams > 1) GROUP BY ALL)
        SELECT COUNT(*) FROM fact_team_season t JOIN p USING (season, team_abbr)
        WHERE t.season_type = 'playoffs' AND t.season >= 1974 AND (t.stl <> p.stl OR t.blk <> p.blk)""")[0][0]
    assert diff == 0


def test_no_unrecorded_zeros_in_team_games(gold, game_sums):
    """8ª revisión (robos y tapones) y relleno en Silver (el resto): un 0 de equipo con jugadores que suman más es un
    dato no registrado (valor real o NULL). Eran 201 partidos con 0 rebotes, 293 con 0 asistencias y 75 con 0 faltas
    en 1950-1985, y 2 con 0 triples en 1983."""
    box = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]
    bad = q(gold, f"""
        WITH p AS (SELECT game_id, team_abbr, {', '.join(f'SUM({c}) {c}' for c in box)} FROM fact_player_game GROUP BY ALL)
        SELECT {', '.join(f'COUNT(*) FILTER (WHERE t.{c} = 0 AND p.{c} > 0)' for c in box)}
        FROM fact_team_game t JOIN p USING (game_id, team_abbr)""")[0]
    assert dict(zip(box, bad)) == dict.fromkeys(box, 0)
    # ni con los jugadores tal como salen en el partido, que son los que usa Silver para que la anulación no dependa
    # de partidos posteriores (revisión de Codex de la PR #8)
    team = gold.execute(f"SELECT game_id, franchise_id, {', '.join(box)} FROM fact_team_game").df()
    g = team[["game_id", "franchise_id"]].merge(game_sums, on=["game_id", "franchise_id"], how="left")
    bad = {c: int(((team[c].astype("Int64") == 0) & (g[c] > 0)).fillna(False).sum()) for c in box}
    assert bad == dict.fromkeys(box, 0)
    # SAS 1983: 39 + 0 triples + 27 = 105 en el equipo; sus jugadores, 38 + 2 + 27 (los anotados se toman de ellos)
    sas = q(gold, "SELECT fg, fg3, ft, filled_from_players FROM fact_team_game WHERE game_id = '0028200047' AND team_abbr = 'SAS'")
    assert sas == [(38, 2, 27, ["fg", "fg3", "ft", "blk"])]   # sus 4 tapones, que antes se tomaban sin marca


# Totales de partido completados con sus jugadores, por columna (cobertura de referencia). Los anotados (33.892 filas
# de equipo) se comprueban con el marcador; el resto, con los totales de temporada de BBRef, que descartan las
# temporadas con ceros no registrados en los box de jugador (la web completaba ~34.000 de cada columna sin comprobarlo).
# Robos y tapones incluyen los ceros de 1982-85 que antes se tomaban de los jugadores sin marca (1.804 y 2.261 que
# cuadran con BBRef; los 3.652 y 2.853 que no, son NULL). Con las líneas de jugador corregidas (T-54) cuadran 68
# columnas de equipo y temporada más: 3.570 totales más. Cinco que cuadraban por casualidad, no: las faltas de CIN 1960, los
# tiros libres intentados de BOS 1964 (72 partidos: a Ramsey le sobraba lo que a otros les falta) y de LAL 1974, los
# rebotes de GSW 1978 y los tapones de PHI 1985 (en una línea recuperada de George Johnson no se conocen).
FILLED_FROM_PLAYERS = {"fg": 33901, "fga": 7048, "fg3": 5296, "fg3a": 2458, "ft": 33901, "fta": 10507, "orb": 2950,
                       "drb": 2705, "trb": 7660, "ast": 7752, "stl": 3390, "blk": 3657, "pf": 7944}


def _player_game_sums(cols: list[str]) -> str:
    """CTE `p`: suma por partido y equipo de sus jugadores; NULL si a alguno le falta el dato."""
    return f"""p AS (SELECT game_id, franchise_id, CASE WHEN COUNT(pts) = COUNT(*) THEN SUM(pts) END AS pts,
                     {', '.join(f'CASE WHEN COUNT({c}) = COUNT(*) THEN SUM({c}) END AS {c}' for c in cols)}
              FROM fact_player_game GROUP BY ALL)"""


def test_team_totals_filled_from_players_are_checked(gold, game_sums):
    """Relleno en Silver (games.fill_from_players): un total completado es la suma de TODOS sus jugadores, con el box
    de jugadores completo (sus puntos dan el marcador), desde su temporada (sin rebotes antes de 1969 ni triples antes
    de 1980) y, salvo los anotados, en un equipo-temporada cuyos partidos suman exactamente los totales de BBRef de
    sus jugadores. Nunca las pérdidas (el contrato de Silver lo impide)."""
    from src.silver.games import FILL_FROM_PLAYERS_SINCE, MADE_SHOTS, SEASON_CHECKED
    cols = list(FILL_FROM_PLAYERS_SINCE)
    filled = lambda c: f"list_contains(t.filled_from_players, '{c}')"
    counts = q(gold, f"""SELECT {', '.join(f'COUNT(*) FILTER (WHERE {filled(c)})' for c in cols)} FROM fact_team_game t""")[0]
    assert dict(zip(cols, counts)) == FILLED_FROM_PLAYERS
    # lo comprobado con la temporada: la suma de silver.player_games (fact_player_game)
    bad = q(gold, f"""
        WITH {_player_game_sums(SEASON_CHECKED)}
        SELECT {', '.join(f'''COUNT(*) FILTER (WHERE {filled(c)} AND (t.{c} IS DISTINCT FROM p.{c}
                                                OR t.pts IS DISTINCT FROM p.pts OR t.season < {FILL_FROM_PLAYERS_SINCE[c]}))'''
                          for c in SEASON_CHECKED)}
        FROM fact_team_game t LEFT JOIN p USING (game_id, franchise_id)""")[0]
    assert dict(zip(SEASON_CHECKED, bad)) == dict.fromkeys(SEASON_CHECKED, 0)
    # los anotados: la suma de los jugadores tal como salen en el partido, la misma que usa Silver (antes de la
    # corrección con la temporada completa: STL 0025600004 suma 97, el marcador, aunque luego se le quiten 4 puntos)
    made = game_sums.set_index(["game_id", "franchise_id"])
    team = gold.execute(f"""SELECT game_id, franchise_id, season, pts, {', '.join(MADE_SHOTS)}, filled_from_players
                            FROM fact_team_game WHERE list_has_any(filled_from_players, ['fg', 'fg3', 'ft'])""").df()
    m = made.reindex(pd.MultiIndex.from_frame(team[["game_id", "franchise_id"]])).reset_index(drop=True)
    assert len(team) > 30000
    for c in MADE_SHOTS:
        mine = team["filled_from_players"].map(lambda v, c=c: c in v)
        ok = ((team[c].astype("Int64") == m[c]) & (team["pts"].astype("Int64") == m["pts"])
              & (m[f"n_{c}"] == m["n_players"]) & (team["season"] >= FILL_FROM_PLAYERS_SINCE[c]))
        assert not (mine & ~ok.fillna(False).astype(bool)).any(), c
    checked = list(SEASON_CHECKED)
    zero = lambda c: f"t.{c} = 0" if c in ("stl", "blk") else "FALSE"   # su 0 vale también si la temporada suma de más
    not_bbref = q(gold, f"""
        WITH {_player_game_sums(checked)},
        s AS (SELECT t.season, t.season_type, t.team_abbr,
                     {', '.join(f'CASE WHEN COUNT(p.{c}) = COUNT(*) THEN SUM(p.{c}) END AS {c}, '
                               f'BOOL_OR({filled(c)} AND NOT {zero(c)}) AS f_{c}, BOOL_OR({filled(c)} AND {zero(c)}) AS z_{c}'
                                for c in checked)}
              FROM fact_team_game t LEFT JOIN p USING (game_id, franchise_id) GROUP BY ALL),
        b AS (SELECT season, season_type, team_abbr,
                     {', '.join(f'CASE WHEN COUNT({c}) = COUNT(*) THEN SUM({c}) END AS {c}' for c in checked)}
              FROM fact_player_season WHERE NOT (is_season_total AND n_teams > 1) GROUP BY ALL)
        SELECT {', '.join(f'COUNT(*) FILTER (WHERE s.f_{c} AND s.{c} IS DISTINCT FROM b.{c} OR s.z_{c} AND NOT COALESCE(s.{c} >= b.{c}, FALSE))'
                          for c in checked)}
        FROM s LEFT JOIN b USING (season, season_type, team_abbr)""")[0]
    assert dict(zip(checked, not_bbref)) == dict.fromkeys(checked, 0)
    # BOS 1975: sus jugadores tienen robos en los 82 partidos, pero suman 179 de los 662 de BBRef (ceros no
    # registrados): ninguno se completa (la web mostraba esa suma)
    bos = q(gold, """SELECT COUNT(*), COUNT(stl), COUNT(*) FILTER (WHERE list_contains(filled_from_players, 'stl'))
                     FROM fact_team_game WHERE season = 1975 AND team_abbr = 'BOS' AND season_type = 'regular'""")
    assert bos == [(82, 0, 0)]


EOIN_TEAM_COLUMNS = {"fg": "fieldGoalsMade", "fga": "fieldGoalsAttempted", "fg3": "threePointersMade",
                     "fg3a": "threePointersAttempted", "ft": "freeThrowsMade", "fta": "freeThrowsAttempted",
                     "orb": "reboundsOffensive", "drb": "reboundsDefensive", "ast": "assists", "stl": "steals",
                     "blk": "blocks", "tov": "turnovers", "pf": "foulsPersonal"}


def test_team_totals_only_differ_from_the_source_where_marked(gold):
    """Revisión de la PR #8 (Codex y Antigravity): ningún total de equipo se toma de sus jugadores sin marcarlo. Frente
    al box de equipo de Eoin, un valor conocido de Gold distinto del de la fuente está en filled_from_players; si no,
    es NULL (no registrado). Antes, 5.456 robos y 5.114 tapones de 1982-85 se tomaban de los jugadores sin marca ni
    comprobación (PHI 0028100896: 1 robo). El total de rebotes no entra: se recalcula con su propio desglose."""
    from src.common import bronze
    e = f"""e AS (SELECT {bronze.gid('gameId')} AS game_id, CAST(teamId AS BIGINT) AS franchise_id,
                         {', '.join(f'TRY_CAST({src} AS BIGINT) AS {c}' for c, src in EOIN_TEAM_COLUMNS.items())}
                  FROM {bronze.eoin('TeamStatistics')} WHERE teamId > 0)"""
    bad = q(gold, f"""
        WITH {e}
        SELECT {', '.join(f'''COUNT(*) FILTER (WHERE t.{c} IS NOT NULL AND t.{c} IS DISTINCT FROM e.{c}
                                                AND NOT list_contains(t.filled_from_players, '{c}'))'''
                          for c in EOIN_TEAM_COLUMNS)}
        FROM fact_team_game t JOIN e USING (game_id, franchise_id) WHERE t.source = 'eoin'""")[0]
    assert dict(zip(EOIN_TEAM_COLUMNS, bad)) == dict.fromkeys(EOIN_TEAM_COLUMNS, 0)
    phi = q(gold, "SELECT stl, filled_from_players FROM fact_team_game WHERE game_id = '0028100896' AND team_abbr = 'PHI'")
    assert phi[0][0] is None and "stl" not in phi[0][1]


def test_team_made_shots_depend_only_on_the_game(gold):
    """Revisiones de Codex de la PR #8: los anotados se completan con los jugadores tal como salen en el partido, no con
    los que deja drop_contradicted_by_bbref decidiendo con la temporada completa. CLE 0027600038 (1976): con Elmore
    Smith, que sale con dos equipos ese día, sus jugadores suman 137, no 114, y no se completan. CIN 0026000288 (1961),
    SYR 0025100051 (1951) y STL 0025600004 (1956) sí, aunque al acabar la temporada se les quite una fila."""
    rows = q(gold, """SELECT game_id, fg, ft, list_contains(filled_from_players, 'fg') FROM fact_team_game
                      WHERE (game_id, team_abbr) IN (('0027600038', 'CLE'), ('0026000288', 'CIN'),
                                                     ('0025100051', 'SYR'), ('0025600004', 'STL'))""")
    assert {r[0]: r[1:] for r in rows} == {"0027600038": (None, None, False), "0026000288": (48, 41, True),
                                           "0025100051": (35, 26, True), "0025600004": (37, 23, True)}
    # sin línea de tres, el 0 de triples se conserva al anular unas canastas que no dan el marcador (Antigravity)
    assert q(gold, "SELECT COUNT(*) FROM fact_team_game WHERE season < 1980 AND fg3 IS NULL AND fg3a = 0")[0][0] == 0


def test_team_total_is_the_players_sum_where_it_is_filled(gold):
    """FILL_FROM_PLAYERS_SINCE sale de BBRef: el total de rebotes de equipo es la suma de sus jugadores desde 1968-69
    (antes suma también los rebotes de equipo) y el de pérdidas no lo es nunca (incluye las pérdidas de equipo)."""
    from src.silver.games import FILL_FROM_PLAYERS_SINCE
    rows = q(gold, """
        WITH p AS (SELECT season, team_abbr, SUM(trb) trb, SUM(tov) tov FROM fact_player_season
                   WHERE season_type = 'regular' AND NOT (is_season_total AND n_teams > 1) GROUP BY ALL)
        SELECT t.season >= ?, COUNT(t.trb), COUNT(*) FILTER (WHERE t.trb = p.trb),
               COUNT(t.tov - p.tov), COUNT(*) FILTER (WHERE t.tov > p.tov)
        FROM fact_team_season t JOIN p USING (season, team_abbr)
        WHERE t.season_type = 'regular' AND t.season >= 1951 GROUP BY 1 ORDER BY 1""", [FILL_FROM_PLAYERS_SINCE["trb"]])
    (_, n_before, eq_before, _, _), (_, n_since, eq_since, n_tov, tov_above) = rows
    assert eq_since == n_since > 1500          # desde 1969, siempre la suma de sus jugadores
    assert eq_before <= 1 and n_before > 150   # antes, casi nunca (1 de 163: 1955)
    assert tov_above == n_tov > 1300           # pérdidas: el equipo siempre suma más que sus jugadores
    assert "tov" not in FILL_FROM_PLAYERS_SINCE


def test_playoff_team_totals_never_take_filled_games_over_bbref(gold):
    """Un total de partido completado cuenta como hueco en el agregado de playoffs: el total es el de BBRef o NULL,
    nunca una suma que mezcle lo completado con un partido en que la fuente no coincide con sus jugadores (LAL 1982:
    12 triples intentados, no 13)."""
    from src.silver.games import FILL_FROM_PLAYERS_SINCE
    cols = list(FILL_FROM_PLAYERS_SINCE)
    bad = q(gold, f"""
        WITH f AS (SELECT season, team_abbr, {', '.join(f"BOOL_OR(list_contains(filled_from_players, '{c}')) AS {c}" for c in cols)}
                   FROM fact_team_game WHERE season_type = 'playoffs' GROUP BY ALL),
        b AS (SELECT season, team_abbr, {', '.join(f'CASE WHEN COUNT({c}) = COUNT(*) THEN SUM({c}) END AS {c}' for c in cols)}
              FROM fact_player_season WHERE season_type = 'playoffs' AND NOT (is_season_total AND n_teams > 1) GROUP BY ALL)
        SELECT {', '.join(f'COUNT(*) FILTER (WHERE f.{c} AND t.{c} IS NOT NULL AND t.{c} IS DISTINCT FROM b.{c})' for c in cols)}
        FROM fact_team_season t JOIN f USING (season, team_abbr) LEFT JOIN b USING (season, team_abbr)
        WHERE t.season_type = 'playoffs'""")[0]
    assert dict(zip(cols, bad)) == dict.fromkeys(cols, 0)
    lal = q(gold, "SELECT fg3a FROM fact_team_season WHERE season = 1982 AND team_abbr = 'LAL' AND season_type = 'playoffs'")
    assert lal == [(12,)]


def test_stats_are_null_before_they_were_recorded(gold):
    """Antes de que la NBA las contara, robos, tapones, pérdidas, +/-… son NULL en los box scores, no 0 (Wilt no
    tiene 0 robos de media: no se sabe). Desde su primera temporada sí hay valores."""
    from src.silver.games import FIRST_RECORDED_SEASON
    for table in ("fact_player_game", "fact_team_game"):
        cols = {r[0] for r in q(gold, f"DESCRIBE {table}")}
        for col, first in FIRST_RECORDED_SEASON.items():
            if col not in cols:
                continue
            before = gold.execute(f"SELECT COUNT({col}) FROM {table} WHERE season < ?", [first]).fetchone()[0]
            after = gold.execute(f"SELECT COUNT(*) FROM {table} WHERE season = ? AND {col} <> 0", [first]).fetchone()[0]
            assert before == 0, f"{table}.{col} con valores antes de {first}"
            assert after > 0, f"{table}.{col} sin valores en {first}"
    wilt = q(gold, """SELECT COUNT(*), COUNT(stl), COUNT(tov), COUNT(plus_minus) FROM fact_player_game
                      WHERE player_id = 'chambwi01'""")[0]
    assert wilt[0] > 1000 and wilt[1:] == (0, 0, 0)
    assert q(gold, "SELECT COUNT(*) FROM fact_player_game WHERE season < 1980 AND fg3 <> 0")[0][0] == 0
    assert q(gold, "SELECT COUNT(fg3) FROM fact_player_game WHERE season = 1979")[0][0] > 0   # 0 real, no NULL
    # el agregado de playoffs también: STL 1961 tenía 0 robos y tapones (propios y del rival) de partidos sin el dato
    assert q(gold, """SELECT stl, blk, opp_stl, opp_blk FROM fact_team_season
                      WHERE season = 1961 AND team_abbr = 'STL' AND season_type = 'playoffs'""") == [(None, None, None, None)]


def test_every_playoff_game_belongs_to_its_series(gold):
    """Cada partido de playoffs tiene su serie y cada serie tiene tantos partidos como su resultado (4-3 = 7)."""
    games = q(gold, """SELECT season_type, COUNT(*), COUNT(series_id) FROM fact_game GROUP BY 1""")
    assert all((n == known) if st == "playoffs" else known == 0 for st, n, known in games)
    bad = q(gold, """SELECT COUNT(*) FROM fact_playoff_series s
                     LEFT JOIN (SELECT series_id, COUNT(*) n FROM fact_game GROUP BY 1) g USING (series_id)
                     WHERE COALESCE(g.n, 0) <> s.games""")[0][0]
    assert bad == 0
    wcf = q(gold, """SELECT COUNT(*) FROM fact_game g JOIN fact_playoff_series s USING (series_id)
                     WHERE s.season = 2018 AND s.winner_abbr = 'GSW' AND s.loser_abbr = 'HOU'""")[0][0]
    assert wcf == 7
    # 1954: SYR y BOS se cruzaron en la liguilla y en la final del Este; cada partido va a su fase
    syr_bos = q(gold, """SELECT s.stage, COUNT(*) FROM fact_game g JOIN fact_playoff_series s USING (series_id)
                         WHERE g.season = 1954 AND 'SYR' IN (s.winner_abbr, s.loser_abbr)
                           AND 'BOS' IN (s.winner_abbr, s.loser_abbr) GROUP BY 1 ORDER BY 1""")
    assert [n for _, n in syr_bos] == [2, 2] and len({st for st, _ in syr_bos}) == 2


def test_absences_with_reasons(gold):
    """Ausencias por partido (1997+): Chris Paul, lesionado en los partidos 6 y 7 de la final del Oeste de 2018; nadie
    figura a la vez como ausente y como participante."""
    cp3 = q(gold, """SELECT g.game_date, a.category FROM fact_player_game_absence a JOIN fact_game g USING (game_id)
                     WHERE a.player_id = 'paulch01' AND g.series_id LIKE '2018-%GSW-HOU' ORDER BY 1""")
    assert [c for _, c in cp3] == ["injury_illness", "injury_illness"]
    both = q(gold, """SELECT COUNT(*) FROM fact_player_game_absence a
                      JOIN fact_player_game p USING (game_id, nba_person_id)""")[0][0]
    assert both == 0
    assert q(gold, "SELECT MIN(season) FROM fact_player_game_absence")[0][0] >= 1997
    other = q(gold, "SELECT AVG(CASE WHEN category = 'other' THEN 1 ELSE 0 END) FROM fact_player_game_absence")[0][0]
    assert other < 0.01
    # Cobertura mínima por temporada y POR FUENTE (3ª revisión de Codex: con un umbral global podía desaparecer una
    # fuente entera sin que se notara). Denominador: todos los partidos de la regular, también los que no tienen
    # ninguna ausencia. Mínimos reales: Eoin 3,44 (2000); Wyatt 2,87 (2012; no tiene 2013 ni 2024+); Eoin con motivo
    # 1,95 (2001; 2022 viene sin comentarios).
    per_game = """SELECT g.season FROM fact_game g LEFT JOIN fact_player_game_absence a USING (game_id)
                  WHERE g.season_type = 'regular' AND g.season BETWEEN {lo} AND {hi} {skip} GROUP BY 1
                  HAVING COUNT(a.game_id) FILTER (WHERE {cond}) / COUNT(DISTINCT g.game_id) < {min}"""
    assert q(gold, per_game.format(lo=1997, hi=2026, skip="", cond="a.source = 'eoin'", min=3.0)) == []
    assert q(gold, per_game.format(lo=2006, hi=2023, skip="AND g.season <> 2013", cond="a.source = 'wyatt'",
                                   min=2.5)) == []
    assert q(gold, per_game.format(lo=1997, hi=2026, skip="AND g.season <> 2022",
                                   cond="a.source = 'eoin' AND a.reason IS NOT NULL", min=1.5)) == []


def test_absences_regressions_from_review(gold):
    """Casos de la revisión de Codex de la PR #3."""
    # B1: entraron unos segundos sin estadísticas (sustituciones en el jugada a jugada y hoopR): participan
    five = ("John Konchar", "Max Christie", "Lonnie Walker IV", "Shaquille Harrison", "Wenyen Gabriel")
    played = q(gold, f"""SELECT COUNT(*) FROM fact_player_game WHERE game_id = '0042200151'
                         AND player_name IN {five}""")[0][0]
    absent = q(gold, f"""SELECT COUNT(*) FROM fact_player_game_absence WHERE game_id = '0042200151'
                         AND player_name IN {five}""")[0][0]
    assert (played, absent) == (5, 0)
    # B2: Eoin sin equipo (2001, 2022): el equipo sale de la localía
    finals = {r[0] for r in q(gold, "SELECT player_name FROM fact_player_game_absence WHERE game_id = '0042100406'")}
    assert {"Moses Moody", "Jonathan Kuminga", "Daniel Theis", "James Wiseman"} <= finals
    phx = {r[0] for r in q(gold, "SELECT player_name FROM fact_player_game_absence WHERE game_id = '0022101229'")}
    assert {"Chris Paul", "Devin Booker"} <= phx
    # I1: nadie ausente de un equipo el mismo día que juega con otro; ni de un equipo en el que no estuvo
    assert q(gold, """SELECT COUNT(*) FROM fact_player_game_absence a JOIN fact_player_game p
                      USING (nba_person_id, game_date) WHERE a.franchise_id <> p.franchise_id""")[0][0] == 0
    # 0040200111 (playoffs de 2003) trae en origen la plantilla de 2003-04: solo quedan los que estaban en el equipo
    rival = {r[0] for r in q(gold, "SELECT player_name FROM fact_player_game_absence WHERE game_id = '0040200111'")}
    assert rival == {"Dan Gadzuric", "Jason Caffey", "Anthony Johnson", "Brandon Armstrong"}


def test_participation_and_absences_second_round(gold):
    """Segunda y tercera ronda (Codex y Antigravity, PR #3)."""
    # Nadie juega con dos equipos el mismo día (por ID y fecha, sin el nombre). Excepción: Hawks-Heat 0020700367 del
    # 19-12-2007, cuyos últimos 51,9 s se repitieron en marzo de 2008 con Shawn Marion ya en MIA (real).
    twice = q(gold, """SELECT nba_person_id, game_date FROM fact_player_game
                       GROUP BY nba_person_id, game_date HAVING COUNT(DISTINCT franchise_id) > 1 ORDER BY 2""")
    assert [(p, str(d)[:10]) for p, d in twice] == [(1890, "2007-12-19")]
    # Alias (T-05): dos IDs NBA de un mismo player_id nunca juegan el mismo día, ni salen dos veces en un partido
    two_ids = q(gold, """SELECT COUNT(*) FROM (SELECT player_id, game_date FROM fact_player_game
                         WHERE player_id IS NOT NULL GROUP BY ALL HAVING COUNT(DISTINCT nba_person_id) > 1)""")
    assert two_ids[0][0] == 0
    for table in ("fact_player_game", "fact_player_game_absence"):
        assert q(gold, f"""SELECT COUNT(*) FROM (SELECT game_id, player_id FROM {table} WHERE player_id IS NOT NULL
                           GROUP BY ALL HAVING COUNT(*) > 1)""")[0][0] == 0, table
    # No juegan: técnicas desde el banquillo y DNP con hoopR "no jugó" (Blount, sin minutos en Eoin); ni un DNP
    # explícito por una sustitución anulada en el jugada a jugada de 1997-98
    fake = (("0022000695", "Giannis Antetokounmpo"), ("0021900380", "Devin Booker"),
            ("0042000153", "Montrezl Harrell"), ("0020800460", "Mark Blount"), ("0029600280", "Shane Heal"),
            ("0029600896", "Hubert Davis"), ("0029700125", "Horacio Llamas"), ("0029700714", "Keith Closs"))
    assert q(gold, f"SELECT COUNT(*) FROM fact_player_game WHERE (game_id, player_name) IN {fake}")[0][0] == 0
    assert q(gold, f"SELECT COUNT(*) FROM fact_player_game_absence WHERE (game_id, player_name) IN {fake}")[0][0] == 8
    # Sí juegan: unos segundos con 0 minutos en Eoin y minutos vacíos en hoopR (2006-2013), o con un nombre que ESPN
    # escribe distinto
    real = (("0040700306", "Eddie House"), ("0040700306", "Arron Afflalo"), ("0021200875", "Timofey Mozgov"),
            ("0021200244", "Gustavo Ayon"))
    assert q(gold, f"SELECT COUNT(*) FROM fact_player_game WHERE (game_id, player_name) IN {real}")[0][0] == 4
    assert q(gold, f"SELECT COUNT(*) FROM fact_player_game_absence WHERE (game_id, player_name) IN {real}")[0][0] == 0
    # Revisiones finales: lesionados toda la 2025-26 con 0 minutos en Eoin y fuera del box score de ESPN no juegan
    # (8 filas); las ausencias de nombres que ESPN escribe distinto (KJ Martin, Isaac Austin) se conservan; y el
    # partido que Eoin pone en el lado equivocado pasa al equipo de BBRef (Marciulionis, DEN)
    out_2026 = ("Kyrie Irving", "Tyrese Haliburton", "Fred VanVleet", "Dante Exum", "Thomas Sorber")
    assert q(gold, f"""SELECT COUNT(*) FROM fact_player_game WHERE season = 2026 AND season_type = 'regular'
                       AND player_name IN {out_2026}""")[0][0] == 0
    assert q(gold, """SELECT COUNT(*) FROM fact_player_game WHERE season = 2026 AND player_name LIKE 'Nikola %ri%ic'
                      AND team_abbr = 'ATL'""")[0][0] == 0
    assert q(gold, """SELECT COUNT(*) FROM fact_player_game_absence
                      WHERE (game_id = '0022100037' AND player_name LIKE 'Kenyon Martin%')
                         OR (game_id = '0020000303' AND player_name LIKE '% Austin')""")[0][0] == 2
    assert q(gold, """SELECT team_abbr FROM fact_player_game WHERE game_id = '0029600070'
                      AND player_id = 'marcisa01'""") == [("DEN",)]
    giannis = q(gold, """SELECT COUNT(*) FROM fact_player_game WHERE player_id = 'antetgi01' AND season = 2021
                         AND season_type = 'regular'""")[0][0]
    assert giannis == 61
    # Conservan sus ausencias, por tipo de temporada (un total podría esconder la pérdida de una):
    # novatos lesionados todo el año, fichajes que solo juegan playoffs, pasos intermedios de un traspaso
    # (A -> B -> C) y jugadores con un año de draft erróneo en origen
    kept = {(n, t): c for n, t, c in q(gold, """
        SELECT player_name, season_type, COUNT(*) FROM fact_player_game_absence
        WHERE (player_name, season, team_abbr) IN (('Joel Embiid', 2015, 'PHI'), ('Chet Holmgren', 2023, 'OKC'),
              ('Shaquille Harrison', 2023, 'LAL'), ('Russell Westbrook', 2023, 'UTA'), ('Kenny Anderson', 1998, 'TOR'),
              ('Justin Holiday', 2023, 'HOU'), ('Alonzo Mourning', 2005, 'TOR'), ('Randell Jackson', 1999, 'WAS'),
              ('Reggie Hanson', 1998, 'BOS'))
        GROUP BY 1, 2""")}
    assert kept[("Joel Embiid", "regular")] > 70 and kept[("Chet Holmgren", "regular")] > 70
    assert (kept[("Shaquille Harrison", "regular")], kept[("Shaquille Harrison", "play_in")],
            kept[("Shaquille Harrison", "playoffs")]) == (1, 1, 8)
    assert q(gold, """SELECT COUNT(*) FROM fact_player_game_absence
                      WHERE game_id = '0022201228' AND player_name = 'Shaquille Harrison'""")[0][0] == 1
    assert kept[("Russell Westbrook", "regular")] == 4 and kept[("Alonzo Mourning", "regular")] == 5
    assert kept[("Kenny Anderson", "regular")] >= 1 and kept[("Justin Holiday", "regular")] >= 1
    assert kept[("Randell Jackson", "regular")] == 15 and kept[("Reggie Hanson", "regular")] == 6


def test_player_games_reconcile_with_bbref_season_totals(gold):
    """Partidos por jugador y temporada = los de Basketball-Reference (3ª revisión de Codex de la PR #3).

    1997-2026, en las dos direcciones (también jugadores que BBRef no tiene esa temporada, como un lesionado todo el
    año): solo difieren 11 temporadas de jugador sobre unas 20.600, con un partido de más cada una. Son filas en las
    que el jugada a jugada y los 0 minutos de Eoin dicen que jugó y hoopR y BBRef que no. Desde T-05 todos los
    jugadores de temporadas cerradas tienen cruce NBA-BBRef. Antes de 1997 Eoin confunde a jugadores con el mismo ID: se quitan los
    partidos en equipos en los que BBRef no tiene al jugador (Greg Smith, HOU 1974).
    """
    by_player = """WITH b AS (SELECT season, season_type, player_id, COUNT(*) AS n FROM fact_player_game
                              WHERE player_id IS NOT NULL AND season BETWEEN {lo} AND {hi}
                                AND season_type IN ('regular', 'playoffs') GROUP BY ALL),
                        s AS (SELECT s.season, s.season_type, s.player_id, s.g
                              FROM fact_player_season s JOIN dim_player d USING (player_id)
                              WHERE s.is_season_total AND d.nba_person_id IS NOT NULL
                                AND s.season BETWEEN {lo} AND {hi})
                   SELECT COUNT(*), COALESCE(SUM(ABS(COALESCE(n, 0) - COALESCE(g, 0))), 0),
                          COUNT(*) FILTER (WHERE COALESCE(n, 0) < COALESCE(g, 0)),
                          COUNT(*) FILTER (WHERE g IS NULL)
                   FROM b FULL JOIN s USING (season, season_type, player_id)
                   WHERE COALESCE(n, 0) <> COALESCE(g, 0)"""
    seasons, games, missing, not_in_bbref = q(gold, by_player.format(lo=1997, hi=paths.LAST_COMPLETE_SEASON))[0]
    assert seasons <= 12 and games <= 12 and missing == 0 and not_in_bbref == 0
    # ningún partido en un equipo en el que BBRef no tiene a ese jugador esa temporada
    stray = q(gold, f"""
        SELECT COUNT(*) FROM fact_player_game p
        WHERE p.player_id IS NOT NULL AND p.season <= {paths.LAST_COMPLETE_SEASON}
          AND p.season_type IN ('regular', 'playoffs')
          AND EXISTS (SELECT 1 FROM fact_player_season s WHERE s.player_id = p.player_id AND s.season = p.season
                      AND s.season_type = p.season_type)
          AND NOT EXISTS (SELECT 1 FROM fact_player_season s WHERE s.player_id = p.player_id AND s.season = p.season
                          AND s.season_type = p.season_type AND s.team_abbr = p.team_abbr)""")[0][0]
    assert stray == 0
    assert q(gold, """SELECT team_abbr, COUNT(*) FROM fact_player_game WHERE player_id = 'smithgr01' AND season = 1974
                      GROUP BY 1""") == [("POR", 67)]


def test_conferences_and_eras(gold):
    rows = q(gold, """SELECT team_abbr, conference, division, conference_rank FROM dim_team_season
                      WHERE season = 2018 AND team_abbr IN ('HOU', 'GSW') ORDER BY 1""")
    assert rows == [("GSW", "West", "Pacific", 2), ("HOU", "West", "Southwest", 1)]
    assert q(gold, "SELECT COUNT(*) FROM dim_team_season WHERE season >= 1971 AND conference IS NULL")[0][0] == 0
    assert q(gold, "SELECT COUNT(conference) FROM dim_team_season WHERE season < 1971")[0][0] == 0
    assert q(gold, "SELECT COUNT(conference_rank) FROM dim_team_season WHERE NOT season_complete")[0][0] == 0
    eras = q(gold, "SELECT era, MIN(season), MAX(season) FROM dim_season GROUP BY 1 ORDER BY 1")
    assert [(e, lo) for e, lo, _ in eras] == [(0, 1947), (1, 1974), (2, 1980), (3, 1997)]


def test_final_standings_every_season(gold):
    """Clasificación final de todas las temporadas completas (BBRef 1947-2026), con el mismo balance
    que fact_team_season y un único primero de liga o empatados con el mismo % de victorias."""
    # 1955 BLB está en la dimensión pero sin temporada (la liga anuló su balance): solo se exige a quien la jugó
    missing = q(gold, """SELECT COUNT(*) FROM dim_team_season d
                         JOIN fact_team_season f ON f.season = d.season AND f.team_abbr = d.team_abbr
                                                 AND f.season_type = 'regular'
                         WHERE d.season_complete
                           AND (d.division IS NULL OR d.division_rank IS NULL OR d.league_rank IS NULL)""")[0][0]
    assert missing == 0
    standings = gold.execute("SELECT * FROM read_parquet(?)", [str(paths.SILVER_DIR / "team_standings.parquet")]).df()
    regular = gold.execute("SELECT season, team_abbr, w, l FROM fact_team_season WHERE season_type = 'regular'").df()
    both = standings.merge(regular, on=["season", "team_abbr"], suffixes=("", "_ts"))
    assert len(both) == len(standings)
    assert ((both["w"] != both["w_ts"]) | (both["l"] != both["l_ts"])).sum() == 0
    # 1985 Atlántico: BOS 1.º; Medio Oeste: UTA 4.º y SAS 5.º con el mismo 41-41 (desempate de BBRef); en la
    # conferencia, con los desempates oficiales, UTA 6.º y SAS 7.º (por delante LAL, DEN, HOU, DAL y POR)
    rows = q(gold, """SELECT team_abbr, division, division_rank, conference_rank FROM dim_team_season
                      WHERE season = 1985 AND team_abbr IN ('BOS', 'UTA', 'SAS') ORDER BY 1""")
    assert rows == [("BOS", "Atlantic", 1, 1), ("SAS", "Midwest", 5, 7), ("UTA", "Midwest", 4, 6)]
    # 2016 Este: MIA, ATL, BOS y CHO con 48-34. MIA, campeón de división, 3.º; los otros tres, por sus
    # enfrentamientos: ATL 4.º, BOS 5.º y CHO 6.º (las cabezas de serie reales)
    rows = q(gold, """SELECT team_abbr, conference_rank FROM dim_team_season
                      WHERE season = 2016 AND conference = 'East' AND conference_rank BETWEEN 3 AND 6
                      ORDER BY conference_rank""")
    assert rows == [("MIA", 3), ("ATL", 4), ("BOS", 5), ("CHO", 6)]
    # los desempates deshacen todos los empates de conferencia
    assert q(gold, """SELECT COUNT(*) FROM (SELECT season, conference, conference_rank FROM dim_team_season
                      WHERE conference_rank IS NOT NULL GROUP BY ALL HAVING COUNT(*) > 1)""")[0][0] == 0
    # 1950: tres grupos (Central, Eastern, Western) y sin conferencias
    assert q(gold, "SELECT COUNT(DISTINCT division) FROM dim_team_season WHERE season = 1950")[0][0] == 3
    # 1996: los Bulls de 72-10 son 1.º de liga
    assert q(gold, "SELECT league_rank FROM dim_team_season WHERE season = 1996 AND team_abbr = 'CHI'")[0][0] == 1
    # puesto por balance, no cabeza de serie: 2021 GSW (39-33) 8.º y MEM (38-34) 9.º aunque el play-in los cruzara;
    # 2005 DAL (58-24) 3.º y SEA (52-30) 4.º aunque SEA fuera cabeza de serie 3 como campeón de división
    rows = q(gold, """SELECT season, team_abbr, conference_rank FROM dim_team_season
                      WHERE (season = 2021 AND team_abbr IN ('GSW', 'MEM'))
                         OR (season = 2005 AND team_abbr IN ('DAL', 'SEA')) ORDER BY 1, 3""")
    assert rows == [(2005, "DAL", 3), (2005, "SEA", 4), (2021, "GSW", 8), (2021, "MEM", 9)]


def test_conference_tiebreaks_in_special_seasons(gold):
    """Desempates de conferencia en temporadas especiales: el campeón de división real (2003), el play-in de la
    burbuja (2020) y los equipos con plaza de cada época."""
    from src.silver.standings import season_games

    # 2003 Medio Oeste: SAS y DAL, 60-22 y 2-2 entre ellos. Con las reglas actuales DAL ganaría la división (18-6 en
    # ella, por 17-7), pero el campeón de división es el real: SAS, 1.º de la conferencia como en la realidad
    rows = q(gold, """SELECT team_abbr, division_rank, conference_rank FROM dim_team_season
                      WHERE season = 2003 AND team_abbr IN ('SAS', 'DAL') ORDER BY 3""")
    assert rows == [("SAS", 1, 1), ("DAL", 2, 2)]
    # 2020 Oeste: POR (35-39) 8.º; MEM y PHO (34-39) 9.º y 10.º, por balance y no por el play-in POR-MEM
    rows = q(gold, """SELECT team_abbr, conference_rank FROM dim_team_season
                      WHERE season = 2020 AND team_abbr IN ('POR', 'MEM', 'PHO') ORDER BY 2""")
    assert rows == [("POR", 8), ("MEM", 9), ("PHO", 10)]

    def eligible(season: int) -> tuple[set[str], set[str]]:
        teams = gold.execute("SELECT * FROM read_parquet(?) WHERE season = ?",
                             [str(paths.SILVER_DIR / "team_standings.parquet"), season]).df()
        games = gold.execute("""SELECT season_type, team_abbr, opp_team_abbr, win, pts, opp_pts FROM read_parquet(?)
                                WHERE season = ?""", [str(paths.SILVER_DIR / "team_games.parquet"), season]).df()
        postseason = set(games.loc[games["season_type"].isin(["playoffs", "play_in"]), "team_abbr"])
        return postseason, season_games(teams, games[games["season_type"] == "regular"], postseason).eligible

    # equipos con plaza: los de postemporada y los empatados con alguno de ellos en su conferencia
    postseason, plaza = eligible(2016)
    assert len(postseason) == 16 and plaza == postseason
    postseason, plaza = eligible(2020)  # MEM jugó el play-in; PHO, empatado con MEM, también cuenta
    assert {"POR", "MEM"} <= postseason and plaza == postseason | {"PHO"}
    postseason, plaza = eligible(1971)  # se clasificaba por división: BOS (44-38) no; PHO (48-34, como LAL) sí
    assert plaza == postseason | {"PHO"} and "BOS" not in plaza


def test_unrecorded_player_minutes_are_null(gold):
    """8ª revisión: Baylor 1960 (64 puntos), Mikan 1952 y Chamberlain 1969 no tienen minutos registrados."""
    rows = q(gold, """SELECT minutes FROM fact_player_game
                      WHERE game_id IN ('0025900025', '0025100002', '0026800352') AND pts >= 60""")
    assert len(rows) == 3 and all(r[0] is None for r in rows)
    all_zero = q(gold, """SELECT COUNT(*) FROM (SELECT game_id, franchise_id FROM fact_player_game GROUP BY ALL
                                               HAVING COUNT(minutes) > 0 AND MAX(minutes) = 0)""")[0][0]
    assert all_zero == 0


def test_opponent_gaps_do_not_erase_complete_team_stats(gold):
    """3ª revisión: los partidos dudosos de IND 1994 y ORL 1996 no deben borrar las estadísticas completas de ATL."""
    atl = gold.execute("""SELECT season, fg, fg3, ft, pts FROM fact_team_season
                          WHERE team_abbr = 'ATL' AND season IN (1994, 1996) AND season_type = 'playoffs' ORDER BY season""").fetchall()
    assert atl == [(1994, 384, 31, 195, 994), (1996, 336, 76, 179, 927)]


def test_draft_keys_exactly_as_documented(gold):
    """Las dos claves del contrato, comprobadas por separado y tal cual están escritas."""
    numbered = q(gold, """SELECT COUNT(*) FROM (SELECT season, overall_pick FROM fact_draft_pick
                          WHERE overall_pick IS NOT NULL GROUP BY ALL HAVING COUNT(*) > 1)""")[0][0]
    unnumbered = q(gold, """SELECT COUNT(*) FROM (SELECT season, COALESCE(round, -1), player_name FROM fact_draft_pick
                            WHERE overall_pick IS NULL GROUP BY ALL HAVING COUNT(*) > 1)""")[0][0]
    nulls = q(gold, "SELECT COUNT(*) FROM fact_draft_pick WHERE overall_pick IS NULL AND player_name IS NULL")[0][0]
    assert (numbered, unnumbered, nulls) == (0, 0, 0)


def test_playoff_only_player_is_crossed_to_nba_id(gold):
    assert q(gold, "SELECT nba_person_id FROM dim_player WHERE player_id = 'vildolu01'")[0][0] == 1630492


def test_game_minutes_are_regulation_plus_overtimes(gold):
    bad = q(gold, """
        SELECT COUNT(*) FROM (SELECT game_id FROM fact_team_game GROUP BY 1
                              HAVING COUNT(DISTINCT game_minutes) > 1 OR MAX((game_minutes - 48) % 5) > 0
                                  OR COUNT(game_minutes) = 1)
    """)[0][0]
    assert bad == 0


def test_player_ratings_and_main_team_present(gold):
    """off_rtg/def_rtg existen desde 1974 (se perdían al renombrar) y ningún traspasado se queda con equipo 'TOT'."""
    n = q(gold, "SELECT COUNT(off_rtg), COUNT(def_rtg) FROM obt_player_season WHERE season >= 1978 AND mp >= 500")[0]
    total = q(gold, "SELECT COUNT(*) FROM obt_player_season WHERE season >= 1978 AND mp >= 500")[0][0]
    assert n[0] / total > 0.99 and n[1] / total > 0.99
    assert q(gold, "SELECT COUNT(*) FROM obt_player_season WHERE team_abbr = 'TOT' OR main_team_abbr IS NULL")[0][0] == 0


def test_incomplete_season_has_unknown_player_awards(gold):
    """5ª revisión: en la temporada en curso los premios individuales son desconocidos (NULL), no false."""
    rows = gold.execute("""SELECT COUNT(*), COUNT(mvp), COUNT(dpoy), COUNT(roy), COUNT(all_star),
                                  BOOL_AND(NOT season_complete)
                           FROM obt_player_season WHERE season = ?""", [paths.LAST_COMPLETE_SEASON + 1]).fetchone()
    assert rows[0] > 0 and rows[1:] == (0, 0, 0, 0, True)
    complete = q(gold, """SELECT COUNT(*) FROM obt_player_season WHERE season_complete
                          AND (mvp IS NULL OR dpoy IS NULL OR roy IS NULL OR all_star IS NULL)""")[0][0]
    assert complete == 0
    # un MVP por temporada desde 1956 (primera edición del premio) hasta la última completa
    mvps = q(gold, "SELECT COUNT(*), COUNT(DISTINCT season), MIN(season) FROM obt_player_season WHERE mvp")[0]
    assert mvps == (paths.LAST_COMPLETE_SEASON - 1956 + 1,) * 2 + (1956,)


def test_player_per_game_averages(gold):
    """Promedios por partido de regular y playoffs = total / partidos, con valores conocidos de BBRef."""
    for prefix in ("", "po_"):
        for stat in ("pts", "trb", "ast", "stl", "blk", "tov", "pf"):
            bad = q(gold, f"""SELECT COUNT(*) FROM obt_player_season
                              WHERE {prefix}{stat} IS NOT NULL AND {prefix}g > 0
                                AND ({prefix}{stat}_per_g IS NULL
                                     OR ABS({prefix}{stat}_per_g * {prefix}g - {prefix}{stat}) > 1e-6)""")[0][0]
            assert bad == 0, f"{prefix}{stat}_per_g"
            # sin el total no se inventa el promedio
            assert q(gold, f"SELECT COUNT(*) FROM obt_player_season WHERE {prefix}{stat} IS NULL AND {prefix}{stat}_per_g IS NOT NULL")[0][0] == 0
    # LeBron 2015-16: regular 25,3 pts · 7,4 reb · 6,8 ast; playoffs 26,3 · 9,5 · 7,6 en 21 partidos
    row = q(gold, """SELECT ROUND(pts_per_g, 1), ROUND(trb_per_g, 1), ROUND(ast_per_g, 1),
                            po_g, ROUND(po_pts_per_g, 1), ROUND(po_trb_per_g, 1), ROUND(po_ast_per_g, 1),
                            po_stl, po_blk, po_tov
                     FROM obt_player_season WHERE season = 2016 AND player_id = 'jamesle01'""")[0]
    assert row[:7] == (25.3, 7.4, 6.8, 21, 26.3, 9.5, 7.6)
    assert all(v is not None for v in row[7:])
    # los que no jugaron playoffs no tienen promedios de playoffs
    assert q(gold, "SELECT COUNT(*) FROM obt_player_season WHERE po_g IS NULL AND po_pts_per_g IS NOT NULL")[0][0] == 0


def test_official_triple_doubles(gold):
    """Recuento de Basketball-Reference, solo de temporada regular y desde que hay rebotes. El de un traspasado es la suma
    de sus equipos (Jason Kidd, 2008: NJN y DAL)."""
    assert q(gold, """SELECT player_id, SUM(triple_doubles) FROM fact_player_season
                      WHERE is_season_total AND player_id IN ('roberos01', 'johnsma02', 'kiddja01') GROUP BY 1 ORDER BY 1""") == [
        ("johnsma02", 138), ("kiddja01", 107), ("roberos01", 181)]
    assert q(gold, """SELECT MIN(season), COUNT(DISTINCT season_type) FROM fact_player_season
                      WHERE triple_doubles IS NOT NULL""") == [(1951, 1)]
    assert q(gold, """SELECT player_id, season FROM fact_player_season WHERE season_type = 'regular' GROUP BY 1, 2
                      HAVING COUNT(*) > 1 AND SUM(triple_doubles) FILTER (WHERE stint = 0)
                                              <> SUM(triple_doubles) FILTER (WHERE stint > 0)""") == []


def test_obt_has_every_playoff_stat(gold):
    """Cada estadística de jugador-temporada está en la OBT para regular (sin prefijo) y para playoffs (po_), con los
    mismos valores que fact_player_season (LeBron 2016 en playoffs: 21 partidos, PER, WS/48 y por 100 posesiones)."""
    fact = [r[0] for r in q(gold, "DESCRIBE fact_player_season")]
    obt = {r[0] for r in q(gold, "DESCRIBE obt_player_season")}
    keys = {"season", "season_type", "lg", "player_id", "player_name", "team_abbr", "is_season_total", "n_teams",
            "stint", "age", "pos", "experience"}
    stats = [c for c in fact if c not in keys]
    assert [c for c in stats if c not in obt] == []
    stats.remove("triple_doubles")   # el recuento oficial es solo de temporada regular
    assert [c for c in stats if f"po_{c}" not in obt] == []
    diff = q(gold, f"""
        SELECT COUNT(*) FROM obt_player_season o
        JOIN fact_player_season f ON f.season = o.season AND f.player_id = o.player_id AND f.season_type = 'playoffs'
        WHERE {' OR '.join(f'f.{c} IS DISTINCT FROM o.po_{c}' for c in stats)}""")[0][0]
    assert diff == 0


def test_every_player_has_a_dim_row(gold):
    assert q(gold, "SELECT COUNT(DISTINCT player_id) FROM fact_player_season WHERE player_id NOT IN (SELECT player_id FROM dim_player)")[0][0] == 0


def test_salaries_not_duplicated(gold):
    """La fuente antigua duplica 2021-22: Curry 2022 cobró 45.780.966, no el doble."""
    dup = q(gold, """SELECT COUNT(*) FROM (SELECT season, player_name, salary FROM fact_salary
                     WHERE source = 'kaggle_loganlauton' GROUP BY ALL HAVING COUNT(*) > 1)""")[0][0]
    assert dup == 0
    assert q(gold, "SELECT salary FROM obt_player_season WHERE season = 2022 AND player_id = 'curryst01'")[0][0] == 45_780_966


def test_no_mojibake_in_names(gold):
    for table in ("fact_player_season", "fact_salary", "dim_player"):
        n = q(gold, f"SELECT COUNT(*) FROM {table} WHERE player_name LIKE '%Ã%' OR player_name LIKE '%Ä%' OR player_name LIKE '%*%'")[0][0]
        assert n == 0, f"{table}: {n} nombres mal codificados"


def test_exports_are_strict_json():
    def reject(token):
        raise ValueError(f"valor no JSON: {token}")

    files = sorted(paths.GOLD_EXPORTS.glob("*.json"))
    assert files
    for f in files:
        json.loads(f.read_text(encoding="utf-8"), parse_constant=reject)


def test_1954_round_robin_is_separate_from_knockout(gold):
    df = gold.execute("SELECT stage, round_name, winner_abbr, loser_abbr, series_result FROM fact_playoff_series WHERE season = 1954").df()
    knockout = df[df["stage"] == "knockout"]
    assert set(knockout["round_name"]) == {"Conference Finals", "Finals"}
    assert len(knockout) == 3
    assert (df.loc[df["stage"] == "round_robin", "round_name"] == "Round Robin").all()
    won = q(gold, "SELECT playoff_series_won FROM obt_team_season WHERE season = 1954 AND team_abbr = 'MNL'")[0][0]
    assert won == 2


def test_playoff_team_wins_equal_series_games(gold):
    """Las victorias de playoffs de cada equipo cuadran con las series."""
    bad = q(gold, """
        WITH s AS (
            SELECT season, winner_franchise_id AS f, winner_wins AS w FROM fact_playoff_series
            UNION ALL SELECT season, loser_franchise_id, loser_wins FROM fact_playoff_series
        )
        SELECT COUNT(*) FROM (SELECT season, f, SUM(w) AS w FROM s GROUP BY ALL) s
        JOIN fact_team_season t ON t.season = s.season AND t.franchise_id = s.f AND t.season_type = 'playoffs'
        WHERE s.w <> t.w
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


def test_all_star_team_is_one_he_played_for(gold):
    """El equipo de cada All-Star es uno de los suyos de esa temporada; solo Magic Johnson (1992) no la jugó."""
    outside = q(gold, """
        SELECT a.season, a.player_id, a.team_abbr FROM fact_all_star a
        WHERE NOT EXISTS (SELECT 1 FROM fact_player_season s WHERE s.season = a.season AND s.player_id = a.player_id
                          AND s.season_type = 'regular' AND s.stint > 0 AND s.team_abbr = a.team_abbr)""")
    assert outside == [(1992, "johnsma02", "LAL")]
    teams = dict(q(gold, """SELECT player_id || a.season, a.team_abbr FROM fact_all_star a
                            JOIN fact_player_season s USING (season, player_id)
                            WHERE s.season_type = 'regular' AND s.stint = 0"""))
    assert len(teams) == 35     # traspasados esa temporada
    # antes o después de su traspaso; Harden (2022) y Durant (2023), lesionados, aún no habían debutado con su equipo nuevo
    expected = {"hardeja012022": "PHI", "duranke012023": "PHO",
                "paytoga012003": "SEA", "mutomdi012001": "ATL", "cartevi012005": "NJN", "couside012017": "SAC",
                "vucevni012021": "ORL", "hardeja012021": "BRK", "irvinky012023": "DAL", "davisan022025": "DAL",
                "chambwi011965": "SFW", "scolafr011953": "BLB"}
    assert {k: teams[k] for k in expected} == expected


def test_finals_mvp_one_per_season_from_the_finals(gold):
    """Un MVP de las Finales por temporada desde 1969, con ficha, del equipo campeón; solo Jerry West (1969) es del
    que perdió la final."""
    rows = q(gold, """
        SELECT f.season, f.player_id, f.team_abbr, d.champion_abbr, d.runner_up_abbr, p.player_id IS NOT NULL
        FROM fact_finals_mvp f JOIN dim_season d USING (season) LEFT JOIN dim_player p USING (player_id)
        ORDER BY f.season""")
    assert [r[0] for r in rows] == list(range(1969, paths.LAST_COMPLETE_SEASON + 1))
    assert all(r[5] for r in rows)
    assert [r[:3] for r in rows if r[2] != r[3]] == [(1969, "westje01", "LAL")]
    assert rows[0][4] == "LAL"
    by_player = dict(q(gold, "SELECT player_id, list(season ORDER BY season) FROM fact_finals_mvp GROUP BY 1"))
    assert by_player["jordami01"] == [1991, 1992, 1993, 1996, 1997, 1998]
    assert by_player["leonaka01"] == [2014, 2019]   # con SAS y con TOR
    assert len(by_player["jamesle01"]) == 4


def test_salaries_cover_1991_to_last_season(gold):
    seasons = {r[0] for r in q(gold, "SELECT DISTINCT season FROM fact_salary")}
    assert set(range(1991, paths.LAST_COMPLETE_SEASON + 1)) <= seasons


def test_player_xref_coverage(gold):
    rate = q(gold, "SELECT AVG(CASE WHEN nba_person_id IS NOT NULL THEN 1 ELSE 0 END) FROM dim_player WHERE to_season >= 1997")[0][0]
    assert rate > 0.97


def test_every_completed_season_game_has_a_bbref_player(gold):
    """T-05: todos los partidos de temporadas cerradas tienen player_id. Solo quedan sin cruce novatos de la temporada
    en curso que aún no tienen ficha en Basketball-Reference."""
    # sin cruce solo quien no ha jugado ninguna temporada cerrada: los novatos de 2027 que BBRef aún no tiene (lista
    # explícita, para que perder un cruce de la temporada en curso también falle; revisar al actualizar los datos)
    assert q(gold, f"""SELECT COUNT(*) FROM fact_player_game
                       WHERE nba_person_id IN (SELECT nba_person_id FROM fact_player_game WHERE player_id IS NULL)
                         AND season <= {paths.LAST_COMPLETE_SEASON}""")[0][0] == 0
    unmatched = {r[0] for r in q(gold, "SELECT DISTINCT nba_person_id FROM fact_player_game WHERE player_id IS NULL")}
    # Khalifa Diop, Nate Bittle, Zack Austin, Tyler Bilodeau, Ernest Udeh Jr.
    assert unmatched == {1631215, 1642927, 1643113, 1643548, 1643640}
    # los 34 cruces de T-05, fijados como regresión: letras que NFKD no descompone, apodos y orden del nombre
    # (equipo + temporada) e IDs NBA duplicados en origen (alias: el segundo ID no cambia dim_player)
    cases = {76901: "gudmupe01", 201600: "asikom01", 202353: "pleisti01",
             1917: "zhizhwa01", 2369: "richano01", 2403: "hilarne01", 2775: "seungha01", 2825: "kutluib01",
             76298: "budkowa01", 76479: "crossch01", 76521: "davisdw01", 76671: "englewa01", 77035: "hoefech01",
             77248: "kerrre01", 77272: "kingma01", 77325: "kupeccj01", 77510: "mcclate01", 77743: "obriera01",
             78291: "tanensi01", 78448: "walthis01", 79635: "watsobo01", 201146: "jianlyi01", 201180: "yuesu01",
             201937: "rubiori01", 202357: "bjeline01", 202711: "bogdabo02", 600014: "gilmoar01",
             1626245: "feliccr01", 1642905: "yangha01",
             1272: "rambiku01", 77741: "obanned01", 78412: "vaughlo01", 78493: "werdaro01", 78655: "cokerjo01"}
    # cada ID, en todas sus filas, con un único player_id y ninguna fila sin cruce
    rows = q(gold, """SELECT nba_person_id, MIN(player_id), COUNT(DISTINCT player_id), COUNT(*) - COUNT(player_id)
                      FROM fact_player_game WHERE nba_person_id IN (SELECT unnest(?)) GROUP BY 1""", [list(cases)])
    assert len(cases) == 34 and {r[0]: r[1] for r in rows} == cases
    assert all(r[2] == 1 and r[3] == 0 for r in rows)
    assert q(gold, "SELECT nba_person_id FROM dim_player WHERE player_id = 'obanned01'") == [(709,)]
    assert q(gold, "SELECT COUNT(*) = COUNT(DISTINCT player_id) FROM dim_player")[0][0]


def test_playoff_on_off_matches_the_box_score(gold):
    """+/- en pista y On-Off de playoffs (T-50): todos los que jugaron desde 1997 y solo ellos, con sus minutos y el +/-
    de su box score. Medido: 6.078 de 6.098 con el mismo +/-, y el resto, a 1 o 2 puntos (partidos que no pasan las
    validaciones de los quintetos y dos en los que la rotación oficial y el box score no dan el mismo). Los minutos, a 1,25 por partido como mucho: los de BBRef van redondeados (Travis
    Knight, 2001: 1 minuto por unos segundos)."""
    # Tyson Chandler, 2020: BBRef le da un partido de 0 minutos (dos tiros libres), sin ningún tramo en pista
    missing = q(gold, """SELECT f.season, f.player_id, f.mp FROM fact_player_season f
                         LEFT JOIN fact_player_playoff_on_off o USING (season, player_id, team_abbr)
                         WHERE f.season_type = 'playoffs' AND f.season >= 1997 AND o.season IS NULL""")
    assert missing == [(2020, "chandty01", 0.0)]
    n, same, worst, minutes = q(gold, """
        WITH box AS (SELECT season, player_id, SUM(plus_minus) AS pm FROM fact_player_game
                     WHERE season_type = 'playoffs' GROUP BY ALL)
        SELECT COUNT(*), AVG((pm = on_pts - on_opp_pts)::INT), MAX(ABS(pm - (on_pts - on_opp_pts))),
               MAX(ABS(f.mp - on_minutes) / f.g)
        FROM fact_player_playoff_on_off JOIN box USING (season, player_id)
        JOIN fact_player_season f USING (season, player_id, team_abbr) WHERE f.season_type = 'playoffs'""")[0]
    assert n == q(gold, "SELECT COUNT(*) FROM fact_player_playoff_on_off")[0][0]
    assert same > 0.995 and worst <= 2 and minutes < 1.5
    # con él y sin él suman lo de su equipo en esos playoffs
    assert q(gold, """
        WITH t AS (SELECT season, team_abbr, SUM(pts) AS pts, SUM(opp_pts) AS opp_pts FROM fact_team_game
                   WHERE season_type = 'playoffs' GROUP BY ALL)
        SELECT COUNT(*) FROM fact_player_playoff_on_off JOIN t USING (season, team_abbr)
        WHERE on_pts + off_pts <> pts OR on_opp_pts + off_opp_pts <> opp_pts""") == [(0,)]


def test_on_off_formula_matches_basketball_reference(gold):
    """La misma cuenta en temporada regular da lo que publica Basketball-Reference (fact_player_season_pbp), con 500
    minutos o más. Desde 2001: en 1997-2000 esa fuente es menos precisa (Andrew DeClercq, -9,8 en 2000: en su box score
    suma -164 puntos, que en 3.637 posesiones de ataque son -3,1)."""
    on, net, worst = q(gold, f"""
        SELECT AVG(ABS(o.on_court_plus_minus_per_100_poss - b.on_court_plus_minus_per_100_poss)),
               AVG(ABS(o.net_plus_minus_per_100_poss - b.net_plus_minus_per_100_poss)),
               MAX(ABS(o.net_plus_minus_per_100_poss - b.net_plus_minus_per_100_poss))
        FROM ({on_off_sql("regular")}) o JOIN fact_player_season_pbp b USING (season, player_id, team_abbr)
        JOIN fact_player_season f USING (season, player_id, team_abbr)
        WHERE f.season_type = 'regular' AND f.mp >= 500 AND season BETWEEN 2001 AND {paths.LAST_COMPLETE_SEASON}""")[0]
    assert on < 0.25 and net < 0.3 and worst < 2.5, (on, net, worst)


def test_lineup_stints(gold):
    """Quintetos en pista (T-38): cada partido reconstruido cuadra con su marcador y su duración, el primer tramo son
    los titulares del box score y la cobertura y la validación por temporada no bajan de lo medido."""
    persons = ", ".join(f"{s}_nba_person_{k}" for s in ("home", "away") for k in range(1, 6))
    # cada partido: puntos de sus tramos = marcador final, del segundo 0 al final de su último periodo, sin huecos y
    # con la fecha del partido
    broken = q(gold, """
        WITH s AS (SELECT game_id, SUM(home_pts) AS h, SUM(away_pts) AS a, SUM(duration_seconds) AS d,
                          MIN(start_seconds) AS st, MAX(end_seconds) AS en, MAX(period) AS p,
                          MIN(game_date) AS d1, MAX(game_date) AS d2
                   FROM fact_lineup_stint GROUP BY 1)
        SELECT COUNT(*) FROM s JOIN fact_game g USING (game_id)
        WHERE h <> g.home_pts OR a <> g.away_pts OR st <> 0 OR en <> 2880 + 300 * GREATEST(p - 4, 0)
           OR ABS(d - en) > 1e-6 OR d1 <> g.game_date OR d2 <> g.game_date""")
    assert broken[0][0] == 0
    # el marcador al empezar cada tramo es el del final del anterior
    jumps = q(gold, """SELECT COUNT(*) FROM (
        SELECT home_score_start - LAG(home_score_start + home_pts) OVER w AS dh,
               away_score_start - LAG(away_score_start + away_pts) OVER w AS da
        FROM fact_lineup_stint WINDOW w AS (PARTITION BY game_id ORDER BY stint_number)) WHERE dh <> 0 OR da <> 0""")
    assert jumps[0][0] == 0
    # primer tramo = los diez titulares del box score (en los partidos que tienen diez). En parte es por construcción:
    # si falta un titular del primer periodo, fill_starters prefiere a los del box score
    first = q(gold, f"""
        WITH f AS (SELECT game_id, UNNEST([{persons}]) AS nba_person_id FROM fact_lineup_stint WHERE stint_number = 1),
        b AS (SELECT game_id, nba_person_id FROM fact_player_game WHERE starter),
        ten AS (SELECT game_id FROM b GROUP BY 1 HAVING COUNT(*) = 10)
        SELECT AVG(hit::INT) FROM (SELECT game_id, COUNT(b.nba_person_id) = 10 AS hit
                                   FROM f LEFT JOIN b USING (game_id, nba_person_id)
                                   WHERE game_id IN (SELECT game_id FROM ten) GROUP BY 1)""")[0][0]
    assert first == 1
    # cobertura (partidos con tramos / partidos de fact_game) y validación. Medido en 1997-2027: cobertura 99,96 %
    # (faltan 2 sin jugada a jugada, 6 con un marcador que no cuadra y 8 con un cambio sin resolver, todos de la
    # regular); game_validated 99,5 % y possessions_validated 99,99 %
    games = """SELECT g.season, g.season_type, s.game_id IS NOT NULL AS covered, s.game_validated AS gv,
                      s.possessions_validated AS pv
               FROM fact_game g LEFT JOIN (SELECT DISTINCT game_id, game_validated, possessions_validated
                                           FROM fact_lineup_stint) s USING (game_id)
               WHERE g.season >= 1997"""
    # temporada regular de las temporadas acabadas, con los datos oficiales de los partidos que no validan sin ellos
    # (T-44): medido, las dos validaciones en 35.379 de 35.546 (99,5 %); la peor, 1996-97, con el 95,7 %. Antes eran
    # 34.501 (97,1 %) y 2022-23 se quedaba en el 92,4 %. Va lo primero para que su mensaje diga qué falta
    regular = f"""SELECT season, COALESCE(gv AND pv, FALSE) AS ok FROM ({games})
                  WHERE season_type = 'regular' AND season <= {paths.LAST_COMPLETE_SEASON}"""
    download = ("faltan en Bronze los datos oficiales de la temporada regular: "
                "`python -m src.ingestion.download_nba_rotations --games failing` y otra vez el pipeline")
    assert q(gold, f"SELECT AVG(ok::INT) FROM ({regular})")[0][0] > 0.992, download
    assert q(gold, f"SELECT season, AVG(ok::INT) FROM ({regular}) GROUP BY 1 HAVING AVG(ok::INT) < 0.95") == [], download
    total = q(gold, f"SELECT AVG(covered::INT), AVG(gv::INT), AVG(pv::INT) FROM ({games})")[0]
    assert total[0] > 0.999 and total[1] > 0.99 and total[2] > 0.995
    assert q(gold, "SELECT MIN(season), MAX(season) FROM fact_lineup_stint")[0] == (1997, paths.LAST_COMPLETE_SEASON + 1)
    # por temporada (los playoffs, con ~85 partidos, admiten más margen; el play-in, con 6, no se mira por separado)
    low = q(gold, f"""SELECT season, season_type, AVG(covered::INT), AVG(gv::INT), AVG(pv::INT) FROM ({games}) GROUP BY ALL
                      HAVING (season_type = 'regular' AND (AVG(covered::INT) < 0.98 OR AVG(gv::INT) < 0.92
                                                           OR AVG(pv::INT) < 0.96))
                          OR (season_type = 'playoffs' AND (AVG(covered::INT) < 0.95 OR AVG(gv::INT) < 0.9
                                                            OR AVG(pv::INT) < 0.8))""")
    assert low == []
    # 2019-20: once partidos incompletos en Eoin salen del jugada a jugada de stats.nba.com (T-47)
    lost = q(gold, f"SELECT season_type, COUNT(*) FROM ({games}) WHERE season = 2020 AND NOT covered GROUP BY 1")
    assert lost == [], ("falta en Bronze el jugada a jugada de 2019-20: `python -m src.ingestion.download_nba_pbp` y otra "
                        "vez el pipeline")
    recovered = q(gold, """SELECT game_id, BOOL_AND(game_validated AND possessions_validated) FROM fact_lineup_stint
                           WHERE list_contains(?, game_id) GROUP BY 1""", [list(NBA_PBP_GAMES)])
    assert dict(recovered) == dict.fromkeys(NBA_PBP_GAMES, True)          # y los once pasan las dos validaciones
    # playoffs y play-in de las temporadas acabadas, con la rotación y las posesiones oficiales (Bronze
    # nba_api_games/): medido, los 2.477 partidos con tramos y las dos validaciones en 2.468 (99,6 %; 3 de los 9 que
    # fallan, por un jugador que sigue en pista tras su expulsión); el peor año, 2014-15, con 79 de 81. Sin la rotación
    # oficial (Bronze sin descargar) eran 2.380 de 2.471 (96,3 %) y 2000-01 se quedaba en 59 de 71: este test lo detecta
    post = f"""SELECT season, covered, gv AND pv AS ok FROM ({games})
               WHERE season_type <> 'regular' AND season <= {paths.LAST_COMPLETE_SEASON}"""
    covered, ok = q(gold, f"SELECT AVG(covered::INT), AVG(ok::INT) FILTER (WHERE covered) FROM ({post})")[0]
    assert covered == 1 and ok > 0.99                 # para comparar series hacen falta todos los partidos
    worst = q(gold, f"SELECT season, AVG(ok::INT) FROM ({post}) WHERE covered GROUP BY 1 HAVING AVG(ok::INT) < 0.9")
    assert worst == []


# --- errores de la fuente en los box scores de jugador (T-54, src/silver/box_scores.py) --------------------------------
def _season_sums(gold, table, games, where, columns=("pts", "fg", "ft")):
    return {tuple(r[:4]): tuple(r[4:]) for r in q(gold, f"""
        SELECT player_id, season, season_type, team_abbr, {games}, {', '.join(f'SUM({c})' for c in columns)}
        FROM {table} WHERE {where} AND player_id IS NOT NULL AND season < 1997 GROUP BY ALL""")}


def test_box_score_corrections_are_applied_and_square_the_season_totals(gold):
    """Cada corrección suelta está hecha. Los jugadores cuyas líneas cambian de dueño o de equipo suman justo sus totales
    oficiales con ese equipo (a Major Jones, en 1985, le falta un partido); y los que cambian de valor, también, menos los
    de `off`: a cuatro les faltan partidos sin box, y a los demás, puntos, canastas o tiros libres de otra fecha. El
    motivo de su fila lo dice, y solo el de las suyas (revisión de Codex de la PR #31)."""
    # puntos, canastas y tiros libres de más (o de menos) sobre los totales oficiales
    off = {("senesge01", 1953): (-133, -55, -23), ("risenar01", 1954): (-106, -37, -32), ("yardlge01", 1954): (-79, -30, -19),
           ("chrisca01", 1954): (-40, -11, -18), ("brianfr01", 1955): (-6, -2, -2), ("lloydea01", 1959): (2, 1, 0),
           ("mccarjo01", 1959): (-2, -1, 0), ("bayloel01", 1959): (-1, 0, -1), ("gueriri01", 1959): (-1, 0, -1),
           ("shuege01", 1959): (-1, 0, -1), ("hattove01", 1961): (-2, -1, 0), ("sandeto01", 1961): (0, -2, -1),
           ("arizipa01", 1962): (-1, 0, -1), ("dischte01", 1963): (0, -1, 2), ("heinsto01", 1963): (1, 1, -1),
           ("howelba01", 1963): (-1, 0, -1), ("kerrre01", 1963): (1, 0, 1), ("attleal01", 1964): (-1, 0, -1),
           ("joneskc01", 1964): (-1, 0, -1), ("morelja01", 1964): (-1, 0, -1), ("phillga01", 1964): (1, 0, 1),
           ("sandeto01", 1964): (1, 1, -1), ("warlebe01", 1964): (-1, 0, -1)}
    lines = {(g, p): (s, st, t) for g, p, s, st, t in q(gold, """
        SELECT game_id, player_id, season, season_type, team_abbr FROM fact_player_game WHERE player_id IS NOT NULL""")}
    moved, changed, says_off = set(), set(), set()
    for game, player, fix, value, reason in load_corrections().itertuples(index=False):
        if fix == "null":
            who, params = ("", [game]) if player == "*" else ("AND player_id = ?", [game, player])
            *known, n = q(gold, f"SELECT {', '.join(f'COUNT({c})' for c in value.split())}, COUNT(*) FROM fact_player_game "
                                f"WHERE game_id = ? {who}", params)[0]
            assert not any(known) and n > 0, (game, player)
        elif fix == "set":
            columns = {name: int(number) if number else None for name, _, number in (c.partition("=") for c in value.split())}
            assert q(gold, f"SELECT {', '.join(columns)} FROM fact_player_game WHERE game_id = ? AND player_id = ?",
                     [game, player]) == [tuple(columns.values())], (game, player)
            changed.add((player, *lines[game, player]))
            if "de otra fecha" in reason:
                says_off.add((player, lines[game, player][0]))
        elif fix == "team":
            assert lines[game, player][2] == value, (game, player)
            moved.add((player, *lines[game, player]))
        else:
            assert (game, player) not in lines, (game, player)
            if fix == "player":
                moved |= {(p, *lines[game, value]) for p in (player, value)}
    boxes = _season_sums(gold, "fact_player_game", "COUNT(*)", "TRUE")
    official = _season_sums(gold, "fact_player_season", "SUM(g)", "stint > 0")
    assert len(moved) == 32 and moved <= set(official) and changed <= set(official)
    assert [k[0] for k in moved if boxes[k] != official[k]] == ["jonesma01"]
    diff = {k: tuple(a - b for a, b in zip(boxes[k][1:], official[k][1:], strict=True)) for k in changed}
    assert len(changed) == 84 and {k[:2]: d for k, d in diff.items() if any(d)} == off
    assert says_off == set(off)


def test_corrected_scores_and_missing_lines_complete_the_team_and_the_player(gold):
    """Los marcadores corregidos están; y cada línea recuperada es justo lo que le faltaba a su equipo en ese partido (los
    puntos, las canastas y los tiros libres cuadran) y a su jugador en sus totales oficiales, en todas las columnas que
    conocemos de todos sus partidos, sin que les falte ninguno."""
    for score in load_score_corrections().itertuples():
        assert q(gold, "SELECT home_pts, away_pts, home_win, source FROM fact_game WHERE game_id = ?", [score.game_id]) == [
            (score.home_pts, score.away_pts, score.home_pts > score.away_pts, "eoin+reference_fix")], score.game_id
    lines = load_missing_lines()
    columns = list(lines.columns[3:])
    gold.register("missing", lines)
    try:
        # los minutos que no constan en el fichero los puede completar recover_minutes
        same = " AND ".join(["(m.minutes IS NULL OR p.minutes = m.minutes)", *(f"p.{c} IS NOT DISTINCT FROM m.{c}" for c in columns[1:])])
        assert q(gold, f"""SELECT COUNT(*), COUNT(*) FILTER (WHERE {same})
                           FROM missing m LEFT JOIN fact_player_game p USING (game_id, player_id, team_abbr)""") == [(178, 178)]
        assert q(gold, """SELECT DISTINCT game_id FROM fact_player_game p JOIN fact_team_game t USING (game_id, franchise_id)
                          WHERE (game_id, t.team_abbr) IN (SELECT (game_id, team_abbr) FROM missing) GROUP BY game_id, franchise_id
                          HAVING SUM(p.pts) <> ANY_VALUE(t.pts) OR SUM(p.fg) <> ANY_VALUE(t.fg) OR SUM(p.ft) <> ANY_VALUE(t.ft)""") == []
        players = q(gold, f"""
            SELECT player_id, COUNT(*) - ANY_VALUE(b.g),
                   {', '.join(f"CASE WHEN COUNT(p.{c}) = COUNT(*) THEN SUM(p.{c}) - ANY_VALUE(b.{'mp' if c == 'minutes' else c}) END"
                              for c in columns)}
            FROM fact_player_game p JOIN (FROM fact_player_season WHERE stint > 0) b USING (player_id, season, season_type, team_abbr)
            WHERE (player_id, season, season_type, team_abbr) IN (SELECT (player_id, season, season_type, g.team_abbr)
                                                                  FROM missing m JOIN fact_player_game g USING (game_id, player_id))
            GROUP BY player_id, season, season_type, team_abbr""")
    finally:
        gold.unregister("missing")
    assert len(players) == 40 and [r[:2] for r in players if r[1]] == []
    wrong = [(r[0], c, d) for r in players for c, d in zip(columns, r[2:]) if d]
    assert wrong == []


def test_players_add_up_to_the_score(gold):
    """Los jugadores de cada equipo suman los puntos del marcador en los 143.512 equipos-partido con box de jugadores,
    menos 42 que no se pueden arreglar con pruebas: 38 de antes de 1965, y cuatro después (docs/TAREAS.md). Antes de T-54
    eran 524."""
    boxes = q(gold, """SELECT game_id, season, SUM(p.pts) <> ANY_VALUE(t.pts)
                       FROM fact_player_game p JOIN fact_team_game t USING (game_id, franchise_id, season)
                       GROUP BY game_id, franchise_id, season""")
    off = [(g, s) for g, s, wrong in boxes if wrong]
    assert len(boxes) >= 143_512 and len(off) <= 42
    assert {g for g, s in off if s >= 1965} == {"0027100160", "0027800130", "0029600070", "0029800661"}


def test_lines_the_source_left_half_done(gold):
    """Líneas sin minutos en equipos que sí los tienen, casi todas de 1985 (revisión de Codex de la PR #31). George Johnson
    recupera los minutos de sus 65 partidos, que suman justo los 800 oficiales, y con él otros 15 jugadores. A Eddie
    Johnson, en Kansas City, no le cuadran, y sus 0 no se creen: le faltan 83 robos."""
    recovered = [("johnsge02", 1985, "NJN"), ("thompmy01", 1985, "POR"), ("jonesca01", 1985, "CHI"), ("willifr01", 1986, "WSB"),
                 ("aingeda01", 1985, "BOS"), ("parisro01", 1985, "BOS"), ("mchalke01", 1985, "BOS"), ("paxsoji02", 1985, "POR"),
                 ("kerseje01", 1985, "POR"), ("baileja01", 1985, "NYK"), ("jonesch01", 1985, "WSB"), ("glennmi01", 1985, "ATL"),
                 ("johnsge03", 1986, "WSB"), ("willibu01", 1986, "NJN"), ("jonesan01", 1989, "DAL"), ("rambiku01", 1991, "PHO")]
    for of_player in recovered:
        assert q(gold, """SELECT COUNT(*) - COUNT(p.minutes), SUM(p.minutes) - ANY_VALUE(s.mp)
                          FROM fact_player_game p JOIN fact_player_season s USING (player_id, season, season_type, team_abbr)
                          WHERE s.stint > 0 AND season_type = 'regular' AND player_id = ? AND season = ? AND team_abbr = ?""",
                 list(of_player)) == [(0, 0)], of_player
    # triples intentados: el único de George Johnson fue el que metió en 0028400127 (los otros 45 partidos en los que
    # la fuente da los suyos son 0 de verdad), y Charles Jones, en 0028400099, metió sus 3 tiros, todos de dos
    assert q(gold, """SELECT COUNT(*) FILTER (WHERE fg3a = 0), SUM(fg3a), SUM(fg3) FROM fact_player_game
                      WHERE player_id = 'johnsge02' AND season = 1985 AND season_type = 'regular'""") == [(45, 0, 1)]
    assert q(gold, """SELECT player_id, fga, fg3a FROM fact_player_game WHERE (game_id = '0028400032' AND player_id = 'johnsge02')
                      OR (game_id = '0028400099' AND player_id = 'jonesch02') ORDER BY 1""") == [("johnsge02", 0, 0), ("jonesch02", 3, 0)]
    assert q(gold, """SELECT COUNT(*), COUNT(minutes), SUM(minutes) FROM fact_player_game
                      WHERE player_id = 'johnsge02' AND season = 1985 AND season_type = 'regular'""") == [(65, 65, 800)]
    assert q(gold, """SELECT pts, minutes, trb, ast, stl, fg3a FROM fact_player_game
                      WHERE game_id = '0028400126' AND player_id = 'johnsed03'""") == [(35, None, None, None, None, None)]


def test_no_copied_lines_left(gold):
    """Clay Johnson, 32 puntos en 0 minutos el día que Magic Johnson metió 32. No queda ninguna que delaten a la vez el
    marcador y los totales oficiales. Las de `real` se parecen a una copia y no lo son."""
    copies = [("0028200159", "johnscl02"), ("0028200213", "johnscl02"), ("0027900252", "jonesdw01"), ("0027900268", "jonesdw01"),
              ("0027800044", "johnsol01"), ("0028100882", "johnsge03"), ("0025800004", "joneskc01"),
              ("0025800041", "joneskc01"), ("0025800093", "johnsan01"), ("0026000061", "radovfr01"), ("0047600021", "wilsobo03"), ("0048200035", "corzida01")]
    real = [("0028200159", "johnsma02"), ("0028100882", "johnscl01"), ("0046200321", "beatyze01"), ("0026300102", "meschto01"),
            ("0029800661", "vaughda02"), ("0025800041", "swainbe01"), ("0025800093", "johnsne01"), ("0027400624", "jacksgr01")]
    found = set(q(gold, "SELECT game_id, player_id FROM fact_player_game WHERE list_contains(?, game_id)", [[g for g, _ in copies + real]]))
    assert not found & set(copies) and set(real) <= found
    lines = gold.execute("SELECT * FROM fact_player_game WHERE season <= 1999").df()
    games = gold.execute("SELECT * FROM fact_game").df()
    assert len(drop_copied_lines(lines, games, gold.execute("SELECT * FROM fact_player_season WHERE stint > 0").df())) == len(lines)
    # antes de 1997, todos con su total oficial en ese equipo (BBRef no tiene a Frank Radovich en BOS en 1961)
    assert q(gold, """SELECT DISTINCT player_id, season, team_abbr FROM fact_player_game p WHERE season < 1997 AND player_id IS NOT NULL
                      AND NOT EXISTS (FROM fact_player_season s WHERE s.stint > 0 AND (s.player_id, s.season, s.season_type, s.team_abbr)
                                                                                     = (p.player_id, p.season, p.season_type, p.team_abbr))""") == []


def test_unrecorded_zeros_and_impossible_marks_are_null(gold):
    """Antes de 1997, un 0 en minutos, salvo que se demuestre (Anthony Jones: sus compañeros suman ya los 240 y él, sus 131
    oficiales); antes de 1984, un equipo entero a 0, salvo que los partidos del equipo sumen al menos su total
    oficial de la temporada, o los del propio jugador, justo el suyo; más de 8 faltas; y lo que no puede ser: puntos que no salen de sus canastas o
    más minutos que el partido."""
    assert q(gold, "SELECT game_id, player_id FROM fact_player_game WHERE season < 1997 AND minutes = 0") == [("0028800623", "jonesan01")]
    assert q(gold, """SELECT COUNT(*) FROM fact_player_game p JOIN fact_team_game t USING (game_id, franchise_id)
                      WHERE p.pf > 8 OR p.pts < 2 * p.fg + p.ft OR p.pts > 3 * p.fg + p.ft
                         OR (p.season < 1997 AND p.minutes > t.game_minutes)""") == [(0,)]
    for c in UNRECORDED_IF_WHOLE_TEAM_ZERO:
        unproven = q(gold, f"""
            WITH p AS (SELECT *, SUM({c}) OVER (PARTITION BY game_id, franchise_id) AS game,
                              SUM({c}) OVER (PARTITION BY season, season_type, team_abbr) AS team,
                              SUM({c}) OVER (PARTITION BY player_id, season, season_type, team_abbr) AS own
                       FROM fact_player_game WHERE season < 1984),
            o AS (SELECT player_id, season, season_type, team_abbr, {c} AS own, SUM({c}) OVER (PARTITION BY season, season_type, team_abbr) AS team
                  FROM fact_player_season WHERE stint > 0)
            SELECT COUNT(*) FROM p LEFT JOIN o USING (player_id, season, season_type, team_abbr)
            WHERE p.{c} = 0 AND p.game = 0 AND NOT COALESCE(p.team >= o.team, FALSE) AND NOT COALESCE(p.own = o.own, FALSE)""")
        assert unproven == [(0,)], c
    # a Guerin, en 1960, le sobran 5 faltas, y los 4 partidos a 0 son los que no traen las de nadie
    assert q(gold, """SELECT COUNT(*) FILTER (WHERE pf = 0), COUNT(*) FILTER (WHERE pf IS NULL) FROM fact_player_game
                      WHERE player_id = 'gueriri01' AND season = 1960 AND season_type = 'regular'""") == [(0, 4)]
    # Finales de 1981: a Archibald no le falta ningún tapón en los playoffs; a Bird, sí (revisión de Codex de la PR #31)
    assert q(gold, """SELECT player_id, blk FROM fact_player_game WHERE game_id = '0048000053'
                      AND player_id IN ('architi01', 'birdla01') ORDER BY 1""") == [("architi01", 0), ("birdla01", None)]
    # MIL 1983 suma 534 tapones y su total oficial es 532: sus dos partidos a 0 son reales, también los del equipo
    assert q(gold, """SELECT t.blk, SUM(p.blk) FROM fact_team_game t JOIN fact_player_game p USING (game_id, franchise_id)
                      WHERE t.game_id IN ('0028200786', '0028200397') AND t.team_abbr = 'MIL' GROUP BY t.game_id, t.blk""") == [(0, 0)] * 2
    # West, 49 puntos en 1965; Mikan, 0 rebotes en 1951. Desde 1984 y 1997, los ceros son reales: Indiana en 1995 y Prosper
    assert q(gold, "SELECT minutes, pts FROM fact_player_game WHERE game_id = '0046400321' AND player_name = 'Jerry West'") == [(None, 49)]
    assert q(gold, """SELECT SUM(stl) FROM fact_player_game WHERE game_id = '0049400062' AND team_abbr = 'IND'""") == [(0,)]
    assert q(gold, """SELECT minutes FROM fact_player_game WHERE game_id = '0042300171' AND player_name LIKE '%Prosper'""") == [(0,)]
    # y en los equipos: sin robos o tapones antes de 1984, solo si lo dicen sus jugadores
    assert q(gold, """SELECT COUNT(*) FILTER (WHERE trb = 0 OR ast = 0 OR pf = 0),
                             COUNT(*) FILTER (WHERE season < 1984 AND ((stl = 0 AND NOT list_contains(filled_from_players, 'stl'))
                                                                       OR (blk = 0 AND NOT list_contains(filled_from_players, 'blk'))))
                      FROM fact_team_game""") == [(0, 0)]
