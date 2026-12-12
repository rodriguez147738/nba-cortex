---
name: run-pipeline
description: >
  Cómo reconstruir las capas Silver y Gold y comprobar que salen bien. Úsala tras cambiar src/silver o src/gold
  o tras descargar datos nuevos a Bronze.
---
1. Silver + Gold: `.venv\Scripts\python.exe -m src.pipeline` (tarda unos minutos; lee ~6 GB de Bronze).
   Solo una capa: `--layer silver` o `--layer gold`.
2. Cada tabla Silver se valida con su esquema Pandera de `src/silver/schemas.py` (lazy=True): si falla, el
   pipeline se detiene y muestra las filas que rompen el contrato. No relajes el esquema sin entender la causa.
3. Comprueba: `.venv\Scripts\python.exe -m pytest -m data -q`
4. Regenera el informe de cobertura: `.venv\Scripts\python.exe -m src.quality.coverage_report`
   (escribe docs/cobertura_datos.md). Revisa que 1947-2026 esté completo en regular y playoffs.
5. Las salidas (data/silver/*.parquet, data/gold/nba_cortex.duckdb) no se versionan en git.
