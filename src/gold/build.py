"""Capa Gold: modelo dimensional + One Big Tables (OBT) en DuckDB (data/gold/nba_cortex.duckdb).

- Dimensiones: dim_season, dim_franchise, dim_team_season, dim_player.
- Hechos: fact_game, fact_team_game, fact_player_game, fact_player_game_absence, fact_lineup_stint,
  fact_player_season(+_shooting, +_pbp), fact_player_playoff_on_off, fact_team_season,
  fact_playoff_series, fact_award_vote, fact_finals_mvp, fact_all_league, fact_all_star, fact_draft_pick, fact_salary,
  fact_payroll.
- OBT listas para ML y la web: obt_player_season (una fila por jugador y temporada regular) y
  obt_team_season (una fila por equipo y temporada con su resultado en playoffs).
- Exportaciones JSON pequeñas para el frontend en data/gold/exports/.
Contrato documentado en docs/contratos_gold.md.
"""
from __future__ import annotations

import time

import duckdb

from src.common import paths
from src.common.bronze import sql_path

FACTS_FROM_SILVER = {
    "fact_team_game": "team_games",
    "fact_player_game": "player_games",
    "fact_player_game_absence": "player_game_absences",
    "fact_lineup_stint": "lineup_stints",
    "fact_player_season": "player_seasons",
    "fact_player_season_shooting": "player_season_shooting",
    "fact_player_season_pbp": "player_season_pbp",
    "fact_team_season": "team_seasons",
    "fact_playoff_series": "playoff_series",
    "fact_award_vote": "award_votes",
    "fact_finals_mvp": "finals_mvp",
    "fact_all_league": "all_league_teams",
    "fact_all_star": "all_star_selections",
    "fact_draft_pick": "draft_picks",
    "fact_salary": "player_salaries",
    "fact_payroll": "team_payrolls",
}

# Épocas según lo que se registraba (docs/producto.md): los modelos usan en cada temporada todo lo disponible.
ERAS = [  # (primera temporada, id, nombre)
    (1947, 0, "E0 básico (puntos, tiros, rebotes, asistencias)"),
    (1974, 1, "E1 + robos, tapones, rebotes ofensivos/defensivos, BPM; pérdidas desde 1978"),
    (1980, 2, "E2 + triples"),
    (1997, 3, "E3 + +/-, zonas de tiro, on/off y ausencias"),
]


def _era_case(field: str) -> str:
    """CASE SQL con la época de t.season: su número (field='id') o su descripción (field='name')."""
    whens = []
    for first, era_id, name in reversed(ERAS):
        value = str(era_id) if field == "id" else "'" + name.replace("'", "''") + "'"
        whens.append(f"WHEN t.season >= {first} THEN {value}")
    return "CASE " + " ".join(whens) + " END"


DIMENSIONS = {
    "dim_player": "SELECT * FROM silver('players')",
    # Clasificación derivada de los partidos jugados (no del indicador de origen). NULL en la temporada en curso.
    # Clasificación final (silver.team_standings, BBRef 1947-2026; puestos por balance). Sin conferencias antes de 1971
    # (la "división" de entonces era el grupo de la liga). La temporada en curso hereda la conferencia y la división de
    # la anterior (no cambian desde 2004-05), nunca los puestos.
    "dim_team_season": """
        WITH tg AS (
            SELECT season, franchise_id,
                   BOOL_OR(season_type = 'playoffs') AS po, BOOL_OR(season_type = 'play_in') AS pi
            FROM silver('team_games') GROUP BY ALL
        ), st AS (SELECT * FROM silver('team_standings'))
        SELECT x.*,
               CASE WHEN x.season_complete THEN COALESCE(tg.po, FALSE) END AS made_playoffs,
               CASE WHEN x.season_complete THEN COALESCE(tg.pi, FALSE) END AS played_play_in,
               COALESCE(st.conference, CASE WHEN NOT x.season_complete THEN prev.conference END) AS conference,
               COALESCE(st.division, CASE WHEN NOT x.season_complete THEN prev.division END) AS division,
               st.conference_rank, st.division_rank, st.league_rank
        FROM silver('team_seasons_xref') x
        LEFT JOIN tg USING (season, franchise_id)
        LEFT JOIN st ON st.season = x.season AND st.franchise_id = x.franchise_id
        LEFT JOIN st prev ON prev.season = x.season - 1 AND prev.franchise_id = x.franchise_id
    """,
    "dim_franchise": """
        SELECT franchise_id,
               ARG_MAX(team_abbr, season) AS current_abbr, ARG_MAX(team_name, season) AS current_name,
               MIN(season) AS first_season, MAX(season) AS last_season,
               COUNT(DISTINCT team_abbr) AS n_abbreviations,
               MAX(season) >= {last} AS active
        FROM silver('team_seasons_xref') GROUP BY franchise_id
    """,
    "dim_season": """
        WITH g AS (
            SELECT season,
                   COUNT(*) FILTER (WHERE season_type = 'regular') AS games_regular,
                   COUNT(*) FILTER (WHERE season_type = 'playoffs') AS games_playoffs,
                   COUNT(*) FILTER (WHERE season_type = 'play_in') AS games_play_in
            FROM silver('games') GROUP BY season
        ), n AS (  -- equipos con balance oficial (1955: Baltimore desapareció y su balance se anuló)
            SELECT season, COUNT(*) AS n_teams FROM silver('team_seasons') WHERE season_type = 'regular' GROUP BY season
        )
        SELECT t.season, ANY_VALUE(t.lg) AS league, BOOL_AND(t.season_complete) AS season_complete,
               n.n_teams, g.games_regular, g.games_playoffs, g.games_play_in,
               c.champion_abbr, c.runner_up_abbr, c.finals_result, c.verified_vs_reference AS champion_verified,
               t.season >= 1980 AS has_three_point_line, t.season >= 1974 AS has_possession_stats,
               """ + _era_case("id") + """ AS era, """ + _era_case("name") + """ AS era_name
        FROM silver('team_seasons_xref') t
        LEFT JOIN g USING (season)
        LEFT JOIN n USING (season)
        LEFT JOIN silver('champions') c USING (season)
        GROUP BY t.season, n.n_teams, g.games_regular, g.games_playoffs, g.games_play_in, c.champion_abbr,
                 c.runner_up_abbr, c.finals_result, c.verified_vs_reference
        ORDER BY t.season
    """,
}

# Cada partido de playoffs, con la eliminatoria a la que pertenece (misma temporada, misma pareja, dentro de las
# fechas de la serie y misma fase: la liguilla de 1954 se separa por el dígito 9 del ID). NULL fuera de playoffs.
FACT_GAME = """
SELECT g.*, s.series_id
FROM silver('games') g
LEFT JOIN silver('playoff_series') s
  ON g.season_type = 'playoffs' AND s.season = g.season
 AND LEAST(g.home_team_abbr, g.away_team_abbr) = LEAST(s.winner_abbr, s.loser_abbr)
 AND GREATEST(g.home_team_abbr, g.away_team_abbr) = GREATEST(s.winner_abbr, s.loser_abbr)
 AND g.game_date BETWEEN s.start_date AND s.end_date
 AND (s.stage = 'round_robin') = (SUBSTR(g.game_id, 8, 1) = '9')
"""


SEASON_TYPES = ("regular", "playoffs", "play_in")


def on_off_sql(season_type: str) -> str:
    """+/- en pista y On-Off por 100 posesiones de cada jugador y equipo en un tipo de temporada, con los quintetos
    (fact_lineup_stint) y las fórmulas de Basketball-Reference: el rating ofensivo de su equipo menos el del rival con él
    en pista, y esa diferencia menos la misma sin él. Sin él cuentan todos los partidos de su equipo, también los que no
    jugó. En temporada regular da casi lo mismo que fact_player_season_pbp (desde 2001, 0,2 puntos de diferencia media con
    500 minutos o más y 0,6 con menos; en 1997-2000 esa fuente es menos precisa): así se comprueba en los tests. Gold
    solo guarda los playoffs, que esa fuente no trae."""
    if season_type not in SEASON_TYPES:  # va escrito en el SQL: solo los de esta lista
        raise ValueError(f"season_type desconocido: {season_type!r}")

    def side(own: str, opp: str) -> str:
        five = ", ".join(f"{own}_player_{k}" for k in range(1, 6))
        return f"""SELECT season, {own}_team_abbr AS team_abbr, [{five}] AS five, duration_seconds AS seconds,
                          {own}_pts AS pts, {opp}_pts AS opp_pts, {own}_poss AS poss, {opp}_poss AS opp_poss
                   FROM fact_lineup_stint WHERE season_type = '{season_type}'"""

    counts = ("pts", "opp_pts", "poss", "opp_poss")
    sums = ", ".join(["SUM(seconds) AS seconds", *(f"SUM({c})::BIGINT AS {c}" for c in counts)])
    on = ", ".join(f"p.{c} AS on_{c}" for c in counts)
    off = ", ".join(f"t.{c} - p.{c} AS off_{c}" for c in counts)

    def margin(where: str) -> str:
        return (f"(100.0 * {where}_pts / NULLIF({where}_poss, 0) "
                f"- 100.0 * {where}_opp_pts / NULLIF({where}_opp_poss, 0))")

    return f"""
        WITH side AS ({side("home", "away")} UNION ALL {side("away", "home")}),
             team AS (SELECT season, team_abbr, {sums} FROM side GROUP BY season, team_abbr),
             player AS (SELECT season, team_abbr, player_id, {sums}
                        FROM (SELECT * EXCLUDE (five), UNNEST(five) AS player_id FROM side)
                        WHERE player_id IS NOT NULL GROUP BY season, team_abbr, player_id),
             split AS (SELECT season, player_id, team_abbr, p.seconds / 60 AS on_minutes, {on},
                              (t.seconds - p.seconds) / 60 AS off_minutes, {off}
                       FROM player p JOIN team t USING (season, team_abbr))
        SELECT *, {margin("on")} AS on_court_plus_minus_per_100_poss,
               {margin("on")} - {margin("off")} AS net_plus_minus_per_100_poss
        FROM split ORDER BY season, player_id, team_abbr"""


OBT_TEAM_SEASON = """
WITH rs AS (SELECT * FROM fact_team_season WHERE season_type = 'regular'),
     po AS (SELECT * FROM fact_team_season WHERE season_type = 'playoffs'),
     wins AS (
        SELECT season, winner_franchise_id AS franchise_id, COUNT(*) FILTER (WHERE round_name <> 'Round Robin') AS series_won
        FROM fact_playoff_series GROUP BY ALL
     ),
     finals AS (SELECT season, winner_franchise_id AS champ, loser_franchise_id AS runner FROM fact_playoff_series WHERE depth_from_finals = 0)
SELECT rs.season, rs.lg, rs.team_abbr, rs.team_name, rs.franchise_id, d.season_complete,
       rs.g, rs.w, rs.l, rs.win_pct, rs.mov, rs.srs, rs.off_rtg, rs.def_rtg, rs.net_rtg, rs.pace,
       rs.efg_pct, rs.tov_pct, rs.orb_pct, rs.ft_per_fga, rs.opp_efg_pct, rs.opp_tov_pct, rs.drb_pct, rs.opp_ft_per_fga,
       rs.ts_pct, rs.fg3a_rate, rs.fta_rate, rs.avg_age, rs.attendance,
       d.made_playoffs, d.played_play_in,
       -- temporada en curso: el resultado de playoffs aún no existe (NULL, no 0/false: serían etiquetas falsas)
       CASE WHEN d.season_complete THEN COALESCE(wins.series_won, 0) END AS playoff_series_won,
       CASE WHEN d.season_complete THEN f.champ IS NOT NULL OR f2.runner IS NOT NULL END AS reached_finals,
       CASE WHEN d.season_complete THEN f.champ IS NOT NULL END AS champion,
       po.g AS po_g, po.w AS po_w, po.l AS po_l, po.mov AS po_mov, po.off_rtg AS po_off_rtg,
       po.def_rtg AS po_def_rtg, po.net_rtg AS po_net_rtg, po.pace AS po_pace,
       pay.payroll, pay.payroll_infl_adj
FROM rs
JOIN dim_team_season d ON d.season = rs.season AND d.team_abbr = rs.team_abbr
LEFT JOIN po ON po.season = rs.season AND po.franchise_id = rs.franchise_id
LEFT JOIN wins ON wins.season = rs.season AND wins.franchise_id = rs.franchise_id
LEFT JOIN finals f ON f.season = rs.season AND f.champ = rs.franchise_id
LEFT JOIN finals f2 ON f2.season = rs.season AND f2.runner = rs.franchise_id
LEFT JOIN fact_payroll pay ON pay.season = rs.season AND pay.team_abbr = rs.team_abbr
ORDER BY rs.season, rs.team_abbr
"""

# Estadísticas básicas que se promedian por partido (total / partidos jugados), en el orden de BBRef.
PER_GAME_STATS = ("pts", "trb", "orb", "drb", "ast", "stl", "blk", "tov", "pf",
                  "fg", "fga", "fg3", "fg3a", "ft", "fta")
# Todas las estadísticas de jugador-temporada (totales, porcentajes, avanzadas y por 100 posesiones), en el orden de
# fact_player_season. En la OBT se copian con prefijo po_ para playoffs, igual que las de temporada regular.
# test_obt_has_every_playoff_stat comprueba que no falte ninguna si se añaden columnas a fact_player_season.
PLAYOFF_STATS = (
    "fg", "fga", "fg3", "fg3a", "fg2", "fg2a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf",
    "pts", "fg_pct", "fg3_pct", "fg2_pct", "efg_pct", "ft_pct", "per", "ts_pct", "fg3a_rate", "fta_rate", "orb_pct",
    "drb_pct", "trb_pct", "ast_pct", "stl_pct", "blk_pct", "tov_pct", "usg_pct", "ows", "dws", "ws", "ws_per_48",
    "obpm", "dbpm", "bpm", "vorp", "fg_per100", "fga_per100", "fg3_per100", "fg3a_per100", "fg2_per100",
    "fg2a_per100", "ft_per100", "fta_per100", "orb_per100", "drb_per100", "ast_per100", "stl_per100", "blk_per100",
    "tov_per100", "pf_per100", "pts_per100", "trb_per100", "off_rtg", "def_rtg",
)


def _per_game(alias: str, prefix: str = "") -> str:
    """Columnas `<prefix><stat>_per_g` = total / partidos (NULL si el total no se registraba o g = 0)."""
    return ", ".join(f"{alias}.{c} / NULLIF({alias}.g, 0) AS {prefix}{c}_per_g" for c in PER_GAME_STATS)


def _playoff_columns() -> str:
    cols = ["po.g AS po_g", "po.gs AS po_gs", "po.mp AS po_mp", "po.mp / NULLIF(po.g, 0) AS po_mp_per_g",
            _per_game("po", "po_")]
    cols += [f"po.{c} AS po_{c}" for c in PLAYOFF_STATS]
    return ", ".join(cols)


OBT_PLAYER_SEASON = """
WITH rs AS (SELECT * FROM fact_player_season WHERE season_type = 'regular' AND is_season_total),
     main_team AS (  -- equipo con más minutos (para traspasados); sin minutos (1947-1951), con más partidos
        SELECT season, player_id, team_abbr AS main_team_abbr
        FROM fact_player_season WHERE season_type = 'regular' AND team_abbr <> 'TOT'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY season, player_id
                                   ORDER BY mp DESC NULLS LAST, g DESC NULLS LAST, team_abbr) = 1
     ),
     last_team AS (  -- último equipo de la temporada = el que juega los playoffs
        SELECT season, player_id, team_abbr AS playoff_team_abbr
        FROM fact_player_season WHERE season_type = 'playoffs'
     ),
     po AS (SELECT * FROM fact_player_season WHERE season_type = 'playoffs'),
     -- fila de temporada completa: la 'TOT' si fue traspasado, si no la única
     shoot AS (SELECT * FROM fact_player_season_shooting
               QUALIFY ROW_NUMBER() OVER (PARTITION BY season, player_id ORDER BY team_abbr = 'TOT' DESC) = 1),
     pbp AS (SELECT * FROM fact_player_season_pbp
             QUALIFY ROW_NUMBER() OVER (PARTITION BY season, player_id ORDER BY team_abbr = 'TOT' DESC) = 1),
     aw AS (
        SELECT season, player_id,
               MAX(award_share) FILTER (WHERE award = 'mvp') AS mvp_share,
               MAX(award_share) FILTER (WHERE award = 'dpoy') AS dpoy_share,
               BOOL_OR(winner AND award = 'mvp') AS mvp,
               BOOL_OR(winner AND award = 'dpoy') AS dpoy,
               BOOL_OR(winner AND award = 'roy') AS roy
        FROM fact_award_vote GROUP BY ALL
     ),
     al AS (
        SELECT season, player_id,
               MIN(team_number) FILTER (WHERE selection_type = 'All-NBA') AS all_nba_team,
               MIN(team_number) FILTER (WHERE selection_type = 'All-Defense') AS all_defense_team
        FROM fact_all_league GROUP BY ALL
     ),
     star AS (SELECT DISTINCT season, player_id, TRUE AS all_star FROM fact_all_star),
     sal AS (SELECT season, player_id, SUM(salary) AS salary FROM fact_salary WHERE player_id IS NOT NULL GROUP BY ALL)
SELECT rs.season, ds.season_complete, rs.player_id, rs.player_name, rs.lg, rs.n_teams, mt.main_team_abbr,
       COALESCE(mt.main_team_abbr, rs.team_abbr) AS team_abbr,
       rs.age, rs.pos, rs.experience, p.height_in, p.weight_lb, p.nba_person_id,
       rs.g, rs.gs, rs.mp, rs.mp / NULLIF(rs.g, 0) AS mp_per_g,
       {rs_per_game},
       rs.mp >= 500 AS qualified_500_min,
       rs.* EXCLUDE (season, season_type, lg, player_id, player_name, team_abbr, is_season_total, n_teams, stint,
                     age, pos, experience, g, gs, mp),
       sh.avg_dist_fga, sh.percent_fga_from_x0_3_range AS fga_share_0_3ft, sh.percent_fga_from_x3_10_range AS fga_share_3_10ft,
       sh.percent_fga_from_x10_16_range AS fga_share_10_16ft, sh.percent_fga_from_x16_3p_range AS fga_share_16ft_3p,
       sh.percent_fga_from_x3p_range AS fga_share_3p, sh.percent_assisted_x2p_fg AS assisted_fg2_share,
       sh.percent_assisted_x3p_fg AS assisted_fg3_share, sh.percent_corner_3s_of_3pa AS corner3_share,
       pb.pg_pct, pb.sg_pct, pb.sf_pct, pb.pf_pct, pb.c_pct,
       pb.on_court_plus_minus_per_100_poss, pb.net_plus_minus_per_100_poss,
       -- temporada en curso: los premios aún no existen (NULL, no false: serían etiquetas negativas falsas)
       CASE WHEN ds.season_complete THEN COALESCE(aw.mvp, FALSE) END AS mvp, aw.mvp_share,
       CASE WHEN ds.season_complete THEN COALESCE(aw.dpoy, FALSE) END AS dpoy, aw.dpoy_share,
       CASE WHEN ds.season_complete THEN COALESCE(aw.roy, FALSE) END AS roy, al.all_nba_team, al.all_defense_team,
       CASE WHEN ds.season_complete THEN COALESCE(star.all_star, FALSE) END AS all_star,
       sal.salary,
       lt.playoff_team_abbr, {po_columns}
FROM rs
JOIN dim_season ds USING (season)
LEFT JOIN dim_player p USING (player_id)
LEFT JOIN main_team mt USING (season, player_id)
LEFT JOIN last_team lt USING (season, player_id)
LEFT JOIN po USING (season, player_id)
LEFT JOIN shoot sh USING (season, player_id)
LEFT JOIN pbp pb USING (season, player_id)
LEFT JOIN aw USING (season, player_id)
LEFT JOIN al USING (season, player_id)
LEFT JOIN star USING (season, player_id)
LEFT JOIN sal USING (season, player_id)
ORDER BY rs.season, rs.player_id
""".format(rs_per_game=_per_game("rs"), po_columns=_playoff_columns())

EXPORTS = {
    "champions": "SELECT season, champion_abbr, runner_up_abbr, finals_result FROM dim_season WHERE champion_abbr IS NOT NULL ORDER BY season",
    "team_seasons": "SELECT season, season_complete, team_abbr, team_name, franchise_id, w, l, srs, off_rtg, def_rtg, net_rtg, pace, made_playoffs, played_play_in, playoff_series_won, champion FROM obt_team_season ORDER BY season, team_abbr",
    "franchises": "SELECT * FROM dim_franchise ORDER BY current_abbr",
}


def _silver_macro(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"CREATE OR REPLACE MACRO silver(t) AS TABLE SELECT * FROM read_parquet({sql_path(paths.SILVER_DIR)} || '/' || t || '.parquet')")


def build_gold() -> dict:
    paths.GOLD_DIR.mkdir(parents=True, exist_ok=True)
    tmp = paths.GOLD_DB.with_suffix(".tmp.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    _silver_macro(con)
    report: dict[str, int] = {}

    def create(name: str, sql: str) -> None:
        start = time.time()
        con.execute(f"CREATE OR REPLACE TABLE {name} AS {sql}")
        n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        report[name] = n
        print(f"  OK gold.{name:<30} {n:>10,} filas  ({time.time() - start:4.1f}s)")

    for name, sql in DIMENSIONS.items():
        create(name, sql.format(last=paths.LAST_COMPLETE_SEASON))
    create("fact_game", FACT_GAME)
    for name, table in FACTS_FROM_SILVER.items():
        create(name, f"SELECT * FROM silver('{table}')")
    create("fact_player_playoff_on_off", on_off_sql("playoffs"))
    create("obt_team_season", OBT_TEAM_SEASON)
    create("obt_player_season", OBT_PLAYER_SEASON)

    con.execute("DROP MACRO TABLE silver")
    con.execute("CHECKPOINT")
    con.close()
    paths.GOLD_DB.unlink(missing_ok=True)
    tmp.rename(paths.GOLD_DB)

    paths.GOLD_EXPORTS.mkdir(parents=True, exist_ok=True)
    ro = duckdb.connect(str(paths.GOLD_DB), read_only=True)
    for name, sql in EXPORTS.items():
        # to_json escribe los ausentes como null (json.dumps escribiría NaN, que no es JSON válido)
        text = ro.execute(sql).df().to_json(orient="records", force_ascii=False, date_format="iso")
        (paths.GOLD_EXPORTS / f"{name}.json").write_text(text, encoding="utf-8")
    ro.close()
    return report
