from __future__ import annotations

import os

import duckdb
import pytest

from src.common import paths

os.environ.pop("OPENAI_API_KEY", None)  # ningún test puede gastar saldo del LLM, aunque la clave esté en el entorno


@pytest.fixture(scope="session")
def gold():
    """Conexión de solo lectura a Gold. Los tests `data` se saltan si Gold no está construido."""
    if not paths.GOLD_DB.exists():
        pytest.skip("Gold no construido: ejecuta python -m src.pipeline")
    con = duckdb.connect(str(paths.GOLD_DB), read_only=True)
    yield con
    con.close()
