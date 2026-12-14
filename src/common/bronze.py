"""Registro de vistas DuckDB sobre los ficheros Bronze, con tipos y nulos explícitos.

Nunca se usa ignore_errors=true: una fila que no se puede leer debe romper el pipeline, no desaparecer.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import paths

# SQL reutilizable: temporada y tipo a partir del ID oficial NBA (texto de 10 dígitos)
GID = "LPAD(CAST({col} AS VARCHAR), 10, '0')"
SEASON_FROM_GID = (
    "CASE WHEN CAST(SUBSTR({gid}, 4, 2) AS INTEGER) >= 46 THEN 1901 + CAST(SUBSTR({gid}, 4, 2) AS INTEGER) "
    "ELSE 2001 + CAST(SUBSTR({gid}, 4, 2) AS INTEGER) END"
)
TYPE_FROM_GID = (
    "CASE SUBSTR({gid}, 3, 1) WHEN '2' THEN 'regular' WHEN '4' THEN 'playoffs' WHEN '5' THEN 'play_in' END"
)


def gid(col: str) -> str:
    return GID.format(col=col)


def season_sql(col: str) -> str:
    return SEASON_FROM_GID.format(gid=gid(col))


def type_sql(col: str) -> str:
    return TYPE_FROM_GID.format(gid=gid(col))


def sql_path(path) -> str:
    """Ruta como literal SQL. DuckDB no admite parámetros en las funciones de tabla de una vista o macro,
    así que se escapa la comilla simple (una carpeta con apóstrofo rompería la consulta o la alteraría)."""
    return "'" + path.as_posix().replace("'", "''") + "'"


def _csv(path, **opts) -> str:
    extra = "".join(f", {k}={v}" for k, v in opts.items())
    return f"read_csv({sql_path(path)}, header=true, sample_size=-1{extra})"


def sumitro(name: str) -> str:
    """Tablas de Sumitro (Basketball-Reference): usan 'NA' como nulo."""
    return _csv(paths.SUMITRO / f"{name}.csv", nullstr="'NA'")


def eoin(name: str) -> str:
    return _csv(paths.EOIN / f"{name}.csv")


def wyatt(name: str) -> str:
    return _csv(paths.WYATT / "csv" / f"{name}.csv")


def salaries(name: str) -> str:
    return _csv(paths.SALARIES / f"{name}.csv")


def bbref(folder: str, pattern: str = "*.csv") -> str:
    return _csv(paths.BBREF / folder / pattern, union_by_name="true", nullstr="''")


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order = false")
    return con


def in_file_order(con: duckdb.DuckDBPyConnection, sql: str) -> pd.DataFrame:
    """Ejecuta `sql` (lectura y filtro de un fichero, sin ORDER BY) devolviendo las filas en el orden del fichero.

    `connect()` desactiva `preserve_insertion_order` por rendimiento y, así, DuckDB lee un CSV grande por bloques en
    paralelo y puede desordenarlo. Hace falta cuando el orden de las filas es un dato: el de los equipos de un
    traspasado en Basketball-Reference (`stint`). Restaura la configuración anterior al terminar.
    """
    previous = con.execute("SELECT current_setting('preserve_insertion_order')").fetchone()[0]
    con.execute("SET preserve_insertion_order = true")
    try:
        return con.execute(sql).df()
    finally:
        con.execute(f"SET preserve_insertion_order = {'true' if previous else 'false'}")
