# NBA Cortex

Plataforma de inteligencia deportiva NBA (1947–2026). Proyecto Capstone del programa *Desarrollador 10X con IA* (IIA).

Ocho funcionalidades (detalle y decisiones en `docs/producto.md`):

1. **Simulación de playoffs** partido a partido, desde el inicio o desde un partido concreto.
2. **MVP** sin votantes: estadística frente a clasificación con un barrido de pesos (desde 1974).
3. **DPOY** con el mismo método (desde 1974).
4. **Web de consulta**: partidos de un día, box scores, jugadores, equipos y cuadros de playoffs.
5. **Agente LLM** con un servidor MCP propio que consulta los datos y los modelos.
6. **Laboratorio *what-if***: Chris Paul sano en 2018, Lillard en lugar de Curry…
7. **Jugadores similares** y arquetipos.
8. **Importancia de cada jugador en cada serie de playoffs**, ponderada por la dificultad de la serie.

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
.venv\Scripts\python.exe -m src.ingestion.download_nba_rotations   # ~2 h: rotación oficial de playoffs y play-in
.venv\Scripts\python.exe -m src.ingestion.download_nba_pbp   # 1 min: 11 partidos de 2019-20 incompletos en Eoin

# 2. Silver + Gold (+ docs/contratos_gold.md y docs/cobertura_datos.md)
.venv\Scripts\python.exe -m src.pipeline
# rotación oficial de los partidos de temporada regular cuyos quintetos no validan (~1 h; salen del Silver recién
# construido), y otra vez el pipeline para usarla
.venv\Scripts\python.exe -m src.ingestion.download_nba_rotations --games failing
.venv\Scripts\python.exe -m src.pipeline

# 3. Tests
.venv\Scripts\python.exe -m pytest -m "not data"   # unitarios
.venv\Scripts\python.exe -m pytest -m data         # invariantes de Gold

# 4. API (http://127.0.0.1:8000/docs) y web (http://127.0.0.1:5173)
.venv\Scripts\python.exe -m uvicorn src.api.main:app --env-file .env   # sin el agente, sobra --env-file
npm --prefix web install
npm --prefix web run dev
```

### La clave del agente

El agente usa un LLM de OpenAI y necesita una clave con saldo; sin ella, todo lo demás funciona. Se crea en
https://platform.openai.com/api-keys y se pone en un fichero `.env` en la raíz del proyecto, que git ignora:

```
OPENAI_API_KEY=sk-...
```

Para probarlo sin la web: `.venv\Scripts\python.exe -m src.agent "¿Quién ganó el MVP de 2015-16?"`. Cada pregunta gasta
saldo: la API admite por cliente 6 por minuto y 50 al día, y 200 al día en total (`docs/contratos_api.md`, «Chat»). En
la cuenta de OpenAI conviene poner además un límite de gasto.

## Documentación

- `AGENTS.md`: instrucciones para Claude Code, Codex y Antigravity.
- `docs/producto.md`: las 8 funcionalidades, sus métodos y las decisiones cerradas.
- `docs/contratos_ml.md` y `docs/contratos_api.md`: salidas de los modelos y rutas de la API.
- `docs/plan_trabajo.md` y `docs/TAREAS.md`: reparto del trabajo entre las tres IAs y tablero de tareas.
- `docs/arquitectura_datos.md`: qué fuente gana en cada dato, limpieza y cruces.
- `docs/contratos_gold.md`: tablas Gold (contrato con ML y API).
- `docs/cobertura_datos.md`: cobertura por temporada, en regular y playoffs.
- `docs/catalogo_datos_bronze.md`: inventario de Bronze.
