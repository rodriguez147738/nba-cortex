---
name: run-tests
description: >
  Cómo ejecutar e interpretar los tests pytest del proyecto. Úsala antes de dar un cambio por hecho.
---
1. Tests rápidos (sin datos, < 30 s): `.venv\Scripts\python.exe -m pytest -m "not data" -q`
2. Tests de datos (necesitan Silver/Gold construidos): `.venv\Scripts\python.exe -m pytest -m data -q`
3. Si falla, lee solo el primer error y su traza; no reescribas el test para que pase salvo que el test esté mal.
4. Marcadores: `data` (lee data/silver o data/gold), `slow` (> 30 s), `network` (necesita internet).
5. Un test nuevo de datos usa la fixture `gold` de `tests/conftest.py` (conexión DuckDB en solo lectura).
