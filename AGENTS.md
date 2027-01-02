# NBA Cortex — Instrucciones para agentes

Fuente única de instrucciones para **Claude Code, Codex y Antigravity**. `CLAUDE.md` solo importa este fichero.
Proyecto Capstone del programa *Desarrollador 10X con IA* (IIA): plataforma de inteligencia NBA con simulación de
playoffs, MVP y DPOY sin votantes, web de consulta, agente LLM con MCP, *what-if*, jugadores similares e importancia
por serie. Las 8 funcionalidades y sus decisiones están en `docs/producto.md`.

## Stack
- Python 3.12 · pandas · DuckDB · Pandera · PyArrow · pytest
- Datos: Lakehouse Medallion local en `data/` (Bronze → Silver → Gold). Gold = `data/gold/nba_cortex.duckdb`.
- API: FastAPI de solo lectura sobre Gold (`src/api/`, contrato en `docs/contratos_api.md` y `src/api/schemas.py`).
- Web: React 19 + Vite + TypeScript en `web/` (Vitest + Testing Library, Playwright, oxlint), solo consume la API.
- ML: scikit-learn y XGBoost (`src/ml/`); PyTorch, en fases siguientes.
- Servidor MCP: FastMCP 4 (`src/mcp_server/`), herramientas de solo lectura sobre la API (`docs/contratos_api.md`).
- Agente: bucle propio sobre las herramientas MCP (`src/agent/`) con OpenAI (Responses API), en `POST /chat`.

## Comandos
- Entorno: `.venv\Scripts\python.exe` (Windows). Instalar: `pip install -r requirements.txt -r requirements-dev.txt`
- Tests rápidos (unitarios, sin datos): `python -m pytest -m "not data"`
- Tests de datos (necesitan Silver/Gold construidos): `python -m pytest -m data`
- Pipeline completo Silver + Gold: `python -m src.pipeline`  (solo Silver: `--layer silver`; solo Gold: `--layer gold`)
- Informe de cobertura de datos: `python -m src.quality.coverage_report`
- API local: `uvicorn src.api.main:app --reload` → http://127.0.0.1:8000/docs
- Servidor MCP (stdio; lo lanza el cliente): `python -m src.mcp_server`
- Agente en la consola: `python -m src.agent "pregunta"`; su examen: `python -m src.agent.evaluation`. **Gastan saldo del
  LLM**: solo con permiso del usuario. Los tests usan un LLM de mentira y nunca salen a la red.
- Web (Node.js 22+, siempre desde la raíz con `--prefix web`): `npm --prefix web install`, `npm --prefix web run dev`
  → http://127.0.0.1:5173 (necesita la API en marcha). Tests: `npm --prefix web test`, `run typecheck`, `run lint` y
  `run e2e` (Playwright contra la API real). Tras cambiar `src/api/schemas.py`: `python -m src.api.typescript`.

## Estructura
- `src/ingestion/` descargas a Bronze (Kaggle, nba_api, hoopR, Basketball-Reference).
- `src/silver/` limpieza, deduplicación y conformado. `src/silver/schemas.py` = contratos Pandera.
- `src/gold/` modelo dimensional + OBTs en DuckDB.
- `src/api/` API FastAPI (un router por recurso en `routes/`, esquemas de respuesta en `schemas.py`).
- `src/mcp_server/` servidor MCP: una herramienta por consulta, llamando a la API en el mismo proceso (sin SQL propio).
- `src/agent/` agente LLM: `agent.py` (el bucle), `openai_llm.py` (lo único que depende del proveedor), `prompt.py`. Lo que
  sabe explicar sale de `docs/glosario.md`.
- `web/` web de consulta: páginas en `src/pages/`, lógica sin React en `src/lib/`, tipos generados en
  `src/api/types.gen.ts` (no se editan a mano). Ver `web/README.md`.
- `src/quality/` auditorías e informe de cobertura. `tests/` pytest. `data/reference/` datos de referencia versionados.
- `docs/` catálogo, cobertura, contratos de Gold y reparto de trabajo (`docs/plan_trabajo.md`).

## Convenciones de datos (obligatorias)
- `season` = **año de cierre** de la temporada (2026 = temporada 2025-26). La temporada en curso (2027) se marca `season_complete = false`.
- `season_type` ∈ {`regular`, `playoffs`, `play_in`}. Nunca mezclar tipos en una misma fila agregada.
- IDs: `player_id` = ID de Basketball-Reference (p. ej. `jamesle01`); `nba_person_id` = ID oficial NBA. Cruce en `silver.player_xref`.
  Equipos: `team_abbr` = abreviatura de Basketball-Reference de esa temporada; `franchise_id` = ID NBA estable de la franquicia.
- Solo NBA/BAA (se excluye la ABA). Jugadores traspasados: la fila `TOT`/`2TM` es el total de la temporada (`is_season_total = true`).
- Columnas en `snake_case`, porcentajes en escala 0–1.

## Reglas de trabajo
- Rama por tarea: `claude/<tarea>`, `codex/<tarea>`, `ag/<tarea>`. Nunca hacer push a `main`; se integra por PR.
- **Revisión cruzada**: ninguna IA aprueba su propio código. Ver la matriz en `docs/plan_trabajo.md`.
- Todo cambio en `src/` trae tests. No se da por terminado sin `pytest -m "not data"` en verde.
- Commits con Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`).
- Consultas SQL siempre parametrizadas; las conexiones de lectura a Gold usan `read_only=True`.

## No tocar
- `data/bronze/` es inmutable (verdad histórica): solo lo escriben los scripts de `src/ingestion/`.
- `data/silver/` y `data/gold/` se regeneran con el pipeline: no editarlos a mano.
- `.env`, `secrets/`, claves de API. Nunca subir datos (`data/` está en `.gitignore`, salvo `data/reference/`).
