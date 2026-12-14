"""Routers de la API, uno por recurso. Parámetros comunes: paginación `?limit=` (1-500, 50) y `?offset=`."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

import duckdb
from fastapi import Depends, Query

from src.api.db import get_db


@dataclass(frozen=True)
class Pagination:
    limit: int
    offset: int


def pagination(limit: Annotated[int, Query(ge=1, le=500)] = 50,
               offset: Annotated[int, Query(ge=0)] = 0) -> Pagination:
    return Pagination(limit, offset)


Db = Annotated[duckdb.DuckDBPyConnection, Depends(get_db)]
PageParams = Annotated[Pagination, Depends(pagination)]
