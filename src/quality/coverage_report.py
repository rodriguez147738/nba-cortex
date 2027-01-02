"""Informe de cobertura de datos (Gold) por temporada y tipo: genera docs/cobertura_datos.md.

Compara lo que hay con lo que debería haber:
  - Partidos de temporada regular esperados = suma de partidos de los equipos (balances oficiales BBRef) / 2.
  - Playoffs: una Final por temporada y campeón verificado contra data/reference.
Uso: python -m src.quality.coverage_report
"""
from __future__ import annotations

from datetime import date

import duckdb

import pandas as pd

from src.common import paths

PER_SEASON = """
WITH rs_expected AS (
    SELECT season, SUM(w + l) / 2 AS expected_rs_games, COUNT(*) AS rs_teams
    FROM fact_team_season WHERE season_type = 'regular' GROUP BY season
),
games AS (
    SELECT season,
           COUNT(*) FILTER (WHERE season_type = 'regular') AS rs_games,
           COUNT(*) FILTER (WHERE season_type = 'playoffs') AS po_games,
           COUNT(*) FILTER (WHERE season_type = 'play_in') AS play_in_games
    FROM fact_game GROUP BY season
),
pg AS (
    SELECT season,
           COUNT(DISTINCT game_id) FILTER (WHERE season_type = 'regular') AS rs_games_with_player_box,
           COUNT(DISTINCT game_id) FILTER (WHERE season_type = 'playoffs') AS po_games_with_player_box
    FROM fact_player_game GROUP BY season
),
ps AS (
    SELECT season,
           COUNT(*) FILTER (WHERE season_type = 'regular' AND is_season_total) AS rs_players,
           COUNT(*) FILTER (WHERE season_type = 'playoffs') AS po_players,
           COUNT(*) FILTER (WHERE season_type = 'playoffs' AND ws IS NOT NULL) AS po_players_adv
    FROM fact_player_season GROUP BY season
),
ts AS (SELECT season, COUNT(*) AS po_teams FROM fact_team_season WHERE season_type = 'playoffs' GROUP BY season),
ser AS (SELECT season, COUNT(*) AS po_series FROM fact_playoff_series GROUP BY season),
aw AS (SELECT season, COUNT(DISTINCT award) AS awards FROM fact_award_vote GROUP BY season),
al AS (SELECT season, COUNT(*) FILTER (WHERE selection_type IN ('All-NBA', 'All-BAA')) AS all_nba FROM fact_all_league GROUP BY season),
sal AS (SELECT season, COUNT(*) AS salaries FROM fact_salary GROUP BY season)
SELECT d.season, d.season_complete, d.n_teams,
       g.rs_games, e.expected_rs_games, g.rs_games - e.expected_rs_games AS rs_games_diff,
       pg.rs_games_with_player_box, ps.rs_players,
       g.po_games, pg.po_games_with_player_box, ts.po_teams, ser.po_series, ps.po_players, ps.po_players_adv,
       g.play_in_games, d.champion_abbr, aw.awards, al.all_nba, sal.salaries
FROM dim_season d
LEFT JOIN games g USING (season) LEFT JOIN rs_expected e USING (season) LEFT JOIN pg USING (season)
LEFT JOIN ps USING (season) LEFT JOIN ts USING (season) LEFT JOIN ser USING (season)
LEFT JOIN aw USING (season) LEFT JOIN al USING (season) LEFT JOIN sal USING (season)
ORDER BY d.season
"""


def _fmt(v) -> str:
    if v is None or pd.isna(v):
        return "—"
    if isinstance(v, bool):
        return "sí" if v else "no"
    if isinstance(v, float) and v.is_integer() or isinstance(v, int) or hasattr(v, "__index__"):
        return f"{int(v):,}".replace(",", ".")
    if isinstance(v, float):
        return f"{v:.0f}"
    return str(v)


def _ranges(seasons: list[int]) -> str:
    """[1997, 1998, 1999, 2003] -> '1997–1999, 2003'."""
    out, start, prev = [], None, None
    for s in sorted(seasons):
        if start is None:
            start = prev = s
        elif s == prev + 1:
            prev = s
        else:
            out.append(f"{start}–{prev}" if prev > start else f"{start}")
            start = prev = s
    if start is not None:
        out.append(f"{start}–{prev}" if prev > start else f"{start}")
    return ", ".join(out) or "ninguna"


STARTER_COVERAGE = """
SELECT season, AVG(CASE WHEN starter IS NOT NULL THEN 1 ELSE 0 END) AS share
FROM fact_player_game WHERE season_type = 'regular' GROUP BY season
"""
GS_COVERAGE = """
SELECT season, AVG(CASE WHEN gs IS NOT NULL THEN 1 ELSE 0 END) AS share
FROM fact_player_season WHERE season_type = 'regular' AND is_season_total GROUP BY season
"""


def build_report() -> str:
    con = duckdb.connect(str(paths.GOLD_DB), read_only=True)
    df = con.execute(PER_SEASON).df()
    tables = con.execute(
        "SELECT table_name, estimated_size FROM duckdb_tables() ORDER BY table_name"
    ).df()
    champ = con.execute(
        "SELECT COUNT(*) FILTER (WHERE champion_abbr IS NOT NULL), COUNT(*), COUNT(*) FILTER (WHERE champion_verified), "
        "LIST(season ORDER BY season) FILTER (WHERE champion_verified IS NULL) FROM dim_season WHERE season_complete"
    ).fetchone()
    starters = con.execute(STARTER_COVERAGE).df()
    gs = con.execute(GS_COVERAGE).df()
    con.close()
    starter_seasons = _ranges(starters.loc[starters["share"] >= 0.95, "season"].astype(int).tolist())
    gs_seasons = _ranges(gs.loc[gs["share"] >= 0.99, "season"].astype(int).tolist())

    complete = df[df["season_complete"]]
    rs_gap = complete[complete["rs_games_diff"].fillna(-1) != 0]
    lines = [
        "# Cobertura de datos — Gold (`data/gold/nba_cortex.duckdb`)",
        "",
        f"Generado el {date.today().isoformat()} con `python -m src.quality.coverage_report`. No editar a mano.",
        "",
        "## Resumen",
        "",
        f"- Temporadas completas: **{complete['season'].min()}–{complete['season'].max()}** ({len(complete)}), "
        f"más la temporada en curso {df[~df['season_complete']]['season'].tolist()} marcada como incompleta.",
        f"- Campeones: **{champ[0]}/{champ[1]}** temporadas completas con campeón; {champ[2]} verificados contra "
        f"`data/reference/nba_champions_reference.csv`"
        + (f" (sin referencia todavía: {', '.join(map(str, champ[3]))})" if champ[3] else "") + ".",
        f"- Partidos de temporada regular: {_fmt(int(complete['rs_games'].sum()))} de {_fmt(int(complete['expected_rs_games'].sum()))} esperados "
        f"según los balances oficiales. Temporadas con diferencia: {len(rs_gap)}"
        + (f" ({', '.join(f'{int(r.season)}: {int(r.rs_games_diff):+d}' for r in rs_gap.itertuples())})" if len(rs_gap) else "") + ".",
        f"- Partidos de playoffs: {_fmt(int(complete['po_games'].sum()))} en {_fmt(int(complete['po_series'].sum()))} series.",
        f"- Estadísticas de jugador por temporada: regular {_fmt(int(complete['rs_players'].sum()))} y playoffs {_fmt(int(complete['po_players'].sum()))} filas.",
        "",
        "## Límites conocidos (no son huecos: los datos no existen en ninguna fuente)",
        "",
        "- Box score individual partido a partido: incompleto antes de ~1983 y en algunos partidos antiguos; los agregados por temporada "
        "(Basketball-Reference) sí están completos desde 1947.",
        "- Rebotes ofensivos/defensivos, robos y tapones: desde 1974 (1973-74). Pérdidas de los jugadores: desde 1978. Triples: desde 1980.",
        "- Métricas por 100 posesiones y BPM/VORP: desde 1974. Distribución de tiro y on/off: desde 1997.",
        "- Salarios: desde 1991. Votaciones MVP desde 1956; DPOY/6º hombre desde 1983; MIP desde 1986; Clutch desde 2023.",
        "- Playoffs de 1954: la primera fase fue una liguilla (round robin); se guarda como series `stage = round_robin`, "
        "aparte de las eliminatorias.",
        f"- Titulares partido a partido (`fact_player_game.starter`, ≥ 95 % de filas conocidas, temporada regular): "
        f"{starter_seasons}. En el resto la marca es nula salvo en los equipos-partido con exactamente 5 titulares.",
        f"- Titularidades por temporada (`fact_player_season.gs`, ≥ 99 % conocidas, temporada regular): {gs_seasons}.",
        "- Diferencias de ±2 partidos en 1948, 1950, 1956 y 1957: desempates de división que llevan ID de temporada regular "
        "pero no cuentan en los balances oficiales. En 1954 falta 1 partido de temporada regular en todas las fuentes.",
        "",
        "## Tablas Gold",
        "",
        "| Tabla | Filas aprox. |",
        "|---|---:|",
        *[f"| `{r.table_name}` | {_fmt(int(r.estimated_size))} |" for r in tables.itertuples()],
        "",
        "## Detalle por temporada",
        "",
        "RS = temporada regular · PO = playoffs · *box* = partidos con box score de jugadores.",
        "",
        "| Temporada | Equipos | RS partidos | RS esperados | Dif. | RS con box | RS jugadores | PO partidos | PO con box "
        "| PO equipos | PO series | PO jugadores | PO con avanzadas | Play-in | Campeón | Premios | All-NBA/BAA | Salarios |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for r in df.itertuples():
        season = f"{r.season}" + ("" if r.season_complete else " (en curso)")
        # En la temporada en curso los balances y los partidos se descargan en momentos distintos: no se comparan.
        expected, diff = (r.expected_rs_games, r.rs_games_diff) if r.season_complete else (None, None)
        cells = [season, r.n_teams, r.rs_games, expected, diff, r.rs_games_with_player_box,
                 r.rs_players, r.po_games, r.po_games_with_player_box, r.po_teams, r.po_series, r.po_players,
                 r.po_players_adv, r.play_in_games, r.champion_abbr, r.awards, r.all_nba, r.salaries]
        lines.append("| " + " | ".join(_fmt(c) for c in cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    out = paths.DOCS_DIR / "cobertura_datos.md"
    out.write_text(build_report(), encoding="utf-8", newline="\n")  # LF también en Windows (git diff --check)
    print(f"Informe escrito en {out}")


if __name__ == "__main__":
    main()
