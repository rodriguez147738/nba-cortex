# NBA Cortex

Plataforma de inteligencia deportiva NBA (1947–2026). Proyecto Capstone del programa *Desarrollador 10X con IA* (IIA).

- **Arquetipos de jugadores**: clustering sobre métricas por 100 posesiones.
- **Multiverso de los anillos**: simulación Montecarlo de playoffs frente al campeón real.
- **Laboratorio del GM**: impacto contrafactual de un traspaso.
- **AI General Manager**: agente LLM con un servidor MCP propio que consulta los datos y los modelos.

## Estado

| Capa | Estado |
|---|---|
| Bronze: ingesta de 6 fuentes (Kaggle, nba_api, hoopR, Basketball-Reference) | ✅ |
| Silver: limpieza, deduplicación y contratos Pandera | ✅ |
| Gold: modelo dimensional + OBT en DuckDB | ✅ |
| ML, API, MCP, agente y web | ver `docs/TAREAS.md` |

## Puesta en marcha

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
git config core.hooksPath .githooks          # hooks comunes (tests y protección de datos)

# 1. Bronze (descargas; ~6,6 GB)
.venv\Scripts\python.exe -m src.ingestion.download_kaggle
.venv\Scripts\python.exe -m src.ingestion.download_hoopr
.venv\Scripts\python.exe -m src.ingestion.nba_api_client
.venv\Scripts\python.exe -m src.ingestion.download_playoffs_nba_api
.venv\Scripts\python.exe -m src.ingestion.scrape_bbref      # ~25 min, respeta el límite de BBRef

# 2. Silver + Gold (+ docs/contratos_gold.md y docs/cobertura_datos.md)
.venv\Scripts\python.exe -m src.pipeline

# 3. Tests
.venv\Scripts\python.exe -m pytest -m "not data"   # unitarios
.venv\Scripts\python.exe -m pytest -m data         # invariantes de Gold
```

## Documentación

- `AGENTS.md`: instrucciones para Claude Code, Codex y Antigravity.
- `docs/plan_trabajo.md` y `docs/TAREAS.md`: reparto del trabajo entre las tres IAs y tablero de tareas.
- `docs/arquitectura_datos.md`: qué fuente gana en cada dato, limpieza y cruces.
- `docs/contratos_gold.md`: tablas Gold (contrato con ML y API).
- `docs/cobertura_datos.md`: cobertura por temporada, en regular y playoffs.
- `docs/catalogo_datos_bronze.md`: inventario de Bronze.
