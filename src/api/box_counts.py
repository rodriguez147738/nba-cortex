"""Lo que no está en los totales de cada temporada y se cuenta partido a partido en los box scores: victorias, dobles-dobles
y triples-dobles de cada jugador, en cada temporada y equipo.

En los box scores de antes de 1980 faltan partidos (casi todos, de antes de 1960) y después, los de algún jugador suelto; y
hasta los años setenta hay partidos sin los rebotes o las asistencias de alguien. Por eso cada cuenta lleva la de sus
partidos dudosos (`<cuenta>_missing`): los que no tienen box score y, en los dobles-dobles y triples-dobles, aquellos en los
que lo que no se apuntó podría completarlos. Estos dos solo se cuentan desde que se registran los rebotes (1951): antes son 0,
también los de puntos y asistencias que constan (Dick McGuire tiene dos en 1950).

Se cuentan equipo a equipo, y nunca más partidos que los de sus totales: en la temporada en curso los box scores llegan más
lejos, y los de Don Henriksen con Rochester en 1955 no tapan los 14 de Baltimore, que se anularon. La excepción es quien
solo cuadra con sus totales si se cuentan todos: a Bobby Lewis le constan 73 partidos en 1970, pero los minutos y los puntos
son los de 78.
"""
from __future__ import annotations

# Desempates por un puesto en los playoffs (1950, 1956 y 1957): la fuente los da como de temporada regular, pero los totales
# no los cuentan. En 1948 hubo dos más y en 1950 otro, sin box score
TIEBREAKERS = "'0024900563', '0025500289', '0025500290', '0025600289', '0025600290'"
# De cada cuenta, cuándo suma un partido y cuándo no se sabe. `tens`: en cuántas de las cinco (puntos, rebotes, asistencias,
# robos y tapones) llegó a 10; `blank`: cuántas de las tres primeras no constan. Los robos y los tapones que no constan (no se
# registraban hasta 1974, y hasta 1983 faltan en muchos partidos) no hacen dudoso un partido: casi nunca llegan a 10, y
# avisar de todos taparía los que sí lo son
COUNTS = {
    "wins": ("win", "false"),
    "double_doubles": ("tens >= 2", "tens < 2 AND tens + blank >= 2"),
    "triple_doubles": ("tens >= 3", "tens < 3 AND tens + blank >= 3"),
}


def _sums() -> str:
    return ", ".join(f"count(*) FILTER (WHERE {hit}) AS {name}, count(*) FILTER (WHERE {doubt}) AS {name}_doubt"
                     for name, (hit, doubt) in COUNTS.items())


def _columns() -> str:
    columns = []
    for name in COUNTS:
        value = f"coalesce(t.{name}, 0) - coalesce(o.{name}, 0)"
        missing = f"greatest(s.g - coalesce(t.n, 0), 0) + coalesce(t.{name}_doubt, 0) - coalesce(o.{name}_doubt, 0)"
        if name != "wins":
            value, missing = (f"CASE WHEN s.trb IS NULL THEN 0 ELSE {sql} END" for sql in (value, missing))
        columns += [f"{value} AS {name}", f"{missing} AS {name}_missing"]
    return ", ".join(columns)


# Una fila por jugador, temporada y equipo (`stint` 0 es el total de un traspasado). Parámetros: el tipo de temporada, dos
# veces. Si hay más box scores que partidos, sobran los últimos de la temporada en curso. En las terminadas, el que trae
# justo lo que le sobra al jugador sobre su total; si ninguno, los que no tienen minutos, y si no, también los últimos. Pero
# si con todos cuadra lo demás (los minutos, con uno de margen por el redondeo), no sobra ninguno de los que jugó
BOX_COUNTS = f"""
    WITH stints AS (
        SELECT player_id, season, team_abbr, g, pts, fg, ft, trb, ast, mp
        FROM fact_player_season WHERE season_type = ? AND stint > 0
    ), lines AS (
        SELECT player_id, season, team_abbr, win, game_id, game_date, coalesce(minutes, 0) AS mp, coalesce(pts, 0) AS pts,
               coalesce(fg, 0) AS fg, coalesce(ft, 0) AS ft, coalesce(trb, 0) AS trb, coalesce(ast, 0) AS ast,
               {' + '.join(f'coalesce(CAST({c} >= 10 AS INTEGER), 0)' for c in ('pts', 'trb', 'ast', 'stl', 'blk'))} AS tens,
               {' + '.join(f'CAST({c} IS NULL AS INTEGER)' for c in ('pts', 'trb', 'ast'))} AS blank
        FROM (SELECT b.player_id, b.season, b.team_abbr, b.win, b.game_id, b.game_date, b.minutes, b.pts, b.fg, b.ft, b.trb,
                     b.ast, b.stl, b.blk
              FROM fact_player_game b WHERE b.season_type = ? AND b.game_id NOT IN ({TIEBREAKERS}))
    ), sums AS (
        SELECT player_id, season, team_abbr, count(*) AS n, sum(pts) AS pts, sum(fg) AS fg, sum(ft) AS ft,
               sum(trb) AS trb, sum(ast) AS ast, sum(mp) AS mp, {_sums()}
        FROM lines GROUP BY player_id, season, team_abbr
    ), left_over AS (
        SELECT l.player_id, l.season, l.team_abbr, l.win, l.tens, l.blank
        FROM lines l JOIN stints s USING (player_id, season, team_abbr) JOIN sums t USING (player_id, season, team_abbr)
        JOIN dim_season d USING (season)
        WHERE t.n > s.g
        QUALIFY row_number() OVER (PARTITION BY l.player_id, l.season, l.team_abbr ORDER BY
            d.season_complete AND coalesce(l.pts = t.pts - s.pts AND l.fg = t.fg - s.fg AND l.ft = t.ft - s.ft, false),
            d.season_complete AND l.mp = 0, l.game_date, l.game_id) > s.g
            AND NOT coalesce(d.season_complete AND l.mp > 0 AND t.pts = s.pts AND t.fg = s.fg AND t.ft = s.ft
                AND t.trb = s.trb AND t.ast = s.ast AND abs(t.mp - s.mp) <= 1, false)
    ), left_over_sums AS (
        SELECT player_id, season, team_abbr, {_sums()} FROM left_over GROUP BY player_id, season, team_abbr
    )
    SELECT s.player_id, s.season, s.team_abbr, {_columns()}
    FROM stints s LEFT JOIN sums t USING (player_id, season, team_abbr)
    LEFT JOIN left_over_sums o USING (player_id, season, team_abbr)"""


def counted(season_type: str) -> tuple[str, ...]:
    """Las cuentas que salen de los box scores. Los triples-dobles de temporada regular, no: hay recuento oficial."""
    return tuple(c for c in COUNTS if not (c == "triple_doubles" and season_type == "regular"))


def box_counts_by(keys: str, where: str = "true") -> str:
    """SQL de las cuentas sumadas por `keys`, solo de las filas de `where` (columnas de `BOX_COUNTS`, nunca del cliente)."""
    sums = ", ".join(f"CAST(sum({c}) AS DOUBLE) AS {c}, sum({c}_missing) AS {c}_missing" for c in COUNTS)
    return f"SELECT {keys}, {sums} FROM ({BOX_COUNTS}) WHERE {where} GROUP BY {keys}"
