"""Aplicación FastAPI. Arranque local: `uvicorn src.api.main:app --reload` → http://127.0.0.1:8000/docs

Variables de entorno (opcionales):
- NBA_CORTEX_GOLD_DB: ruta del DuckDB de Gold (por defecto data/gold/nba_cortex.duckdb).
- NBA_CORTEX_ML_DIR: carpeta de las salidas de los modelos (por defecto data/ml; docs/contratos_ml.md).
- NBA_CORTEX_CORS_ORIGINS: orígenes permitidos separados por comas (por defecto el servidor de Vite, localhost:5173).
- OPENAI_API_KEY: la clave del LLM del chat (cómo ponerla: README.md; el resto de sus opciones, en
  src/agent/openai_llm.py). Sin ella, `POST /chat` responde 503 y el resto funciona.
- NBA_CORTEX_CHAT_PER_MINUTE, NBA_CORTEX_CHAT_PER_CLIENT y NBA_CORTEX_CHAT_PER_DAY: cuántas preguntas admite el chat
  (src/api/limits.py).

La API abre Gold en solo lectura al arrancar y lo mantiene abierto: para reconstruir Gold con el pipeline hay que
pararla antes (en Windows el fichero queda bloqueado) y arrancarla después, que es cuando lee los datos nuevos. Las
salidas de los modelos (parquet) se leen en cada petición: si faltan, sus rutas responden 503 y el resto funciona.
`GET /health` (fuera de /api/v1, para orquestadores) comprueba que Gold responde.
"""
from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.agent.agent import Agent
from src.agent.service import open_agent
from src.api import db
from src.api.limits import ChatLimits
from src.api.routes import (
    Db,
    award_winners,
    career_leaders,
    chat,
    draft,
    franchises,
    game_highs,
    games,
    leaders,
    odds,
    players,
    playoffs,
    season_highs,
    seasons,
    selections,
    teams,
)
from src.common import paths

PREFIX = "/api/v1"
DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
AgentFactory = Callable[[FastAPI], AbstractAsyncContextManager[Agent | None]]


def create_app(gold_db: Path | None = None, ml_dir: Path | None = None,
               agent: AgentFactory | None = open_agent) -> FastAPI:
    """Con `agent` a None, sin chat: así la arranca el servidor MCP, que solo quiere las consultas."""
    # `or`: una variable vacía también recurre a la ruta por defecto (Path("") sería el directorio actual)
    db_path = gold_db or Path(os.environ.get("NBA_CORTEX_GOLD_DB") or paths.GOLD_DB)
    ml_path = ml_dir or Path(os.environ.get("NBA_CORTEX_ML_DIR") or paths.DATA_DIR / "ml")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.ml_dir = ml_path
        app.state.chat_limits = ChatLimits.from_env()
        app.state.db = db.connect(db_path)
        try:
            async with agent(app) if agent else nullcontext() as app.state.agent:
                yield
        finally:
            app.state.db.close()

    app = FastAPI(title="NBA Cortex API", version="1.0.0", lifespan=lifespan,
                  description="API de solo lectura sobre Gold. Contrato: docs/contratos_api.md")
    origins = [o.strip() for o in os.environ.get("NBA_CORTEX_CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["*"],
                       expose_headers=["Retry-After"])  # sin esto, la web no puede leer cuánto esperar
    for module in (seasons, games, players, teams, franchises, playoffs, odds, leaders, career_leaders, season_highs,
                   game_highs, draft, award_winners, selections, chat):
        app.include_router(module.router, prefix=PREFIX)

    @app.get("/health", tags=["estado"])
    def health(database: Db) -> dict[str, str]:
        seasons = db.scalar(database, "SELECT COUNT(*) FROM dim_season")
        return {"status": "ok", "gold": f"{seasons} temporadas"}

    return app


app = create_app()
