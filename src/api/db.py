"""Acceso a Gold: una conexión DuckDB de solo lectura por proceso y un cursor por petición.

DuckDB no permite usar la misma conexión desde varios hilos a la vez (FastAPI atiende las rutas síncronas en un
pool de hilos), pero sí un cursor por hilo. Todas las consultas van parametrizadas: nada de SQL del cliente.
"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
from fastapi import HTTPException, Request


def connect(db_path: Path) -> duckdb.DuckDBPyConnection:
    if not db_path.exists():
        raise FileNotFoundError(f"No existe {db_path}: construye Gold con python -m src.pipeline")
    return duckdb.connect(str(db_path), read_only=True)


def get_db(request: Request) -> Iterator[duckdb.DuckDBPyConnection]:
    """Dependencia de FastAPI: un cursor propio para cada petición."""
    cur = request.app.state.db.cursor()
    try:
        yield cur
    finally:
        cur.close()


def rows(db: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    cur = db.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def one(db: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None, *,
        not_found: str) -> dict[str, Any]:
    found = rows(db, sql, params)
    if not found:
        raise HTTPException(status_code=404, detail=not_found)
    return found[0]


def scalar(db: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> Any:
    return db.execute(sql, params or []).fetchone()[0]
