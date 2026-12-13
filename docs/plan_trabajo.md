# Plan de trabajo multi-IA — NBA Cortex

Tres IAs trabajan en el mismo repositorio. La fuente común de instrucciones es `AGENTS.md`.
Este documento dice **quién hace qué, quién revisa a quién y cómo se coordinan**.

## 1. Roles

| IA | Rol principal | Por qué esta IA | Áreas que posee |
|---|---|---|---|
| **Claude Code** | Líder técnico · Ingeniería de datos · Backend y agente | Tareas largas y autónomas, orquestación de subagentes. MCP es un protocolo de Anthropic. | `src/ingestion`, `src/silver`, `src/gold`, `src/quality`, `src/api`, `src/mcp_server`, `src/agent`, Docker |
| **Codex** | Ingeniero de ML · Tests · Revisor principal | Código algorítmico y numérico, `/review` integrado. | `src/ml` (arquetipos, probabilidad de victoria, Montecarlo, what-if), estrategia de tests, auditoría OWASP |
| **Antigravity** (hasta el 28-12-2026) | Frontend · QA en navegador · Documentación · Segunda revisora | Agente con navegador integrado para probar la web; Gemini, modelo multimodal (vídeo, imágenes, presentaciones). | `web/` (con datos de ejemplo), `docs/memoria`, borrador de la presentación y del vídeo |

**Antigravity caduca el 28-12-2026.** Hasta entonces se usa a fondo: memoria (T-03), web con datos de ejemplo (T-14),
borrador de presentación (T-35) y segunda revisión de todas las PR. Lo que no esté terminado el 28-12 pasa a Claude
(web) o a Claude/Codex (documentación), con el estado anotado en `docs/TAREAS.md`.

## 2. Matriz de revisión cruzada

Ninguna IA aprueba su propio código. El autor abre la PR y el revisor deja sus hallazgos como comentarios con `fichero:línea`.

| Autor ↓ / Revisor → | Claude Code | Codex | Antigravity (hasta el 28-12) |
|---|---|---|---|
| Claude Code (datos, API, MCP, web desde el 29-12) | — | **Revisor** | **Segunda revisora** |
| Codex (ML, tests) | **Revisor** | — | **Segunda revisora** |
| Antigravity (web, docs) | **Revisor** | Revisa la seguridad del front | — |

- Antes de abrir la PR, Claude pasa su subagente `reviewer` (no cuenta como revisión cruzada).
- Cada PR tiene **como máximo 2 rondas** de revisión externa; lo que quede se apunta como tarea en `docs/TAREAS.md`.
- Codex se lanza por CLI (`codex exec`, solo lectura). Antigravity no tiene CLI: la persona le pega el prompt que
  prepara Claude y devuelve el resultado.
- Si las dos revisoras discrepan, decide la persona.

La persona es quien hace el *merge* final a `main`.

## 3. Contratos entre áreas (lo que permite trabajar en paralelo)

```
Bronze ──Claude──▶ Silver ──Claude──▶ Gold (DuckDB) ──▶ Codex: src/ml ──▶ data/ml/*.parquet
                                            │                                   │
                                            └──────▶ Claude: API REST + servidor MCP ◀─┘
                                                              │
                                     web/mock/*.json ──▶ web/ (Antigravity hasta el 28-12, luego Claude)
```

- **Producto**: qué se construye y con qué método, en `docs/producto.md` (decisiones cerradas por la persona).
- **ML solo lee Gold** (`read_only=True`) y escribe en `data/ml/` con la forma de `docs/contratos_ml.md`. Si le falta
  una columna, la pide en `docs/TAREAS.md`; no toca Silver ni Gold.
- **La web solo consume la API** o, mientras no exista, `web/mock/` con la misma forma JSON (`docs/contratos_api.md`).
- Esquema de Gold: `docs/contratos_gold.md`. Cambiarlo exige una PR revisada por Codex, porque es quien lo consume.

## 4. Flujo de una tarea

1. Se toma una tarea de `docs/TAREAS.md` y se pone en estado `en curso` con el nombre de la IA.
2. Se crea una rama `<ia>/<id>-<slug>`, en un *worktree* si otra IA está trabajando en paralelo.
3. Se implementa con tests. Los hooks bloquean escribir en `data/` y hacer push a `main`. El hook de tests impide terminar si los tests están en rojo.
4. Se abre la PR. El revisor de la matriz aplica la skill `cross-review`.
5. Se corrigen los hallazgos, la persona hace el *merge* y la tarea queda en estado `hecha`.

## 5. Harness por herramienta

| Componente | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Instrucciones | `CLAUDE.md` → `@AGENTS.md` | `AGENTS.md` | `AGENTS.md` + `GEMINI.md` + `.agents/rules/` |
| Roles (subagentes) | `.claude/agents/` explorer · implementer · reviewer | `.codex/agents/` ml-engineer · test-engineer · reviewer | `.agents/agents/` frontend-dev · browser-qa · docs-writer |
| Skills | `.claude/skills/` (copia sincronizada) | `.agents/skills/` | `.agents/skills/` |
| Hooks | `.claude/settings.json` | `.codex/hooks.json` | `.agents/hooks.json` |
| Hooks comunes (cualquier IA) | `.githooks/pre-commit` y `pre-push` (git, deterministas) | ← | ← |

Las skills canónicas viven en `.agents/skills/`. `python scripts/sync_skills.py` las copia a `.claude/skills/` y un test comprueba que ambas copias están sincronizadas.

Los scripts de hooks están en `scripts/hooks/`, son de Python y no dependen de la herramienta. Hay dos:
- `guard.py`: bloquea escribir en `data/` y en secretos, y hacer push a `main`.
- `fast_tests.py`: ejecuta los tests rápidos y devuelve el código 2 si fallan.

> Los hooks de Codex y Antigravity siguen el formato de las diapositivas del curso. Comprueba en cada herramienta que se cargan; si alguno no lo hace, los hooks de git (`.githooks/`) siguen protegiendo el repositorio.

## 6. Prompts para arrancar cada IA (copiar y pegar)

Cada IA arranca sin contexto: el prompt dice dónde está todo, qué está decidido y cuándo ha terminado.

**Cualquier revisora — revisión de una PR** (Codex por CLI o Antigravity pegando el texto; sustituir `<rama>`):
> Lee AGENTS.md y aplica la skill cross-review (.agents/skills/cross-review/SKILL.md) a la rama `<rama>` contra `main`
> (`git diff main...<rama>`). El contexto de la PR está en su descripción y en docs/producto.md. No edites ficheros.
> Ejecuta `pytest -m "not data"` y, si Gold está construido, `pytest -m data`. Has terminado cuando devuelvas los
> hallazgos por gravedad (bloqueante / importante / menor) con fichero:línea y un caso que lo demuestre, o «Sin
> hallazgos», y un veredicto: APRUEBA o NO APRUEBA.

**Codex — T-10 y T-11, variables por época y modelo de partido** (rama `codex/T-10-T-11-modelo-partido`, con el subagente ml-engineer):
> Lee AGENTS.md, docs/producto.md (F1, F2, F3), docs/contratos_ml.md y docs/contratos_gold.md. Crea src/ml/features.py
> con team_strength, player_impact y player_defense (variables de cada época según dim_season.era, estandarizadas
> dentro de la temporada) y src/ml/game_model.py, que entrena un modelo de probabilidad de victoria por partido con
> validación temporal y escribe data/ml/game_model/predictions.parquet con la forma del contrato. Compara regresión
> logística y XGBoost con Brier y log-loss por época. Solo lee Gold con read_only=True; la temporada en curso no
> entrena ni evalúa. Añade tests en tests/test_ml_*.py (unitarios con datos sintéticos y @pytest.mark.data). Has
> terminado cuando los tests estén en verde y la PR describa las métricas por época.

**Codex — T-04, ampliar los tests de datos** (rama `codex/T-04-tests-gold`, con el subagente test-engineer):
> Lee AGENTS.md, docs/contratos_gold.md y tests/test_gold_data.py. Añade tests @pytest.mark.data para invariantes que
> aún no se comprueban, por ejemplo: totales de jugador de playoffs = suma de su box score desde 1997; victorias de
> temporada regular de fact_team_season = victorias en fact_game desde 1958; ningún jugador con más minutos que su equipo;
> obt_team_season.champion único por temporada. No cambies código de src/. Si un invariante falla, déjalo como xfail con el
> motivo y abre una tarea en docs/TAREAS.md. Has terminado cuando pytest -m data esté en verde o en xfail documentado.

**Antigravity — T-03, memoria breve del Capstone (entrega el 22 de diciembre, final del día)** (rama `ag/T-03-memoria`, con el subagente docs-writer):
> Lee AGENTS.md, README.md, docs/producto.md, docs/plan_trabajo.md, docs/arquitectura_datos.md y
> docs/cobertura_datos.md. Escribe en docs/memoria/memoria_capstone.md una memoria breve (2-3 páginas) con: problema y
> objetivo, datos (cifras reales de docs/cobertura_datos.md y docs/contratos_gold.md), las 8 funcionalidades de
> docs/producto.md (qué hace cada una y con qué método, sin prometer resultados que aún no existen), la arquitectura
> (Medallion → ML → API/MCP → web), cómo se aplica cada bloque del curso, el uso de 3 IAs con harness compartido y
> revisión cruzada, y el calendario hasta el 28-01-2027. Sin inventar cifras. Has terminado cuando el documento esté
> escrito y hayas listado al final las afirmaciones que conviene verificar.

**Antigravity — T-14, web con datos de ejemplo** (rama `ag/T-14-web-mock`, con los subagentes frontend-dev y browser-qa; terminar antes del 28-12):
> Lee AGENTS.md, docs/producto.md (F4) y docs/contratos_api.md. Crea en web/ una web de consulta con diseño propio
> (no copies el aspecto de ninguna web existente) con las páginas: día (partidos de una fecha), partido (box score de
> los dos equipos y ausencias), jugador (temporadas y premios), equipo-temporada y cuadro de playoffs. Lee los datos de
> web/mock/*.json, que tienen exactamente la forma JSON de las respuestas de docs/contratos_api.md; si aún no existen,
> crea unos pocos de ejemplo con esa forma y márcalos como ficticios. Toda la lectura de datos pasa por un único módulo
> (web/src/api.*) para cambiar luego a la API real sin tocar las páginas. Pruébala en el navegador. Has terminado
> cuando las 5 páginas funcionen con los mocks, haya capturas en la PR y README de web/ explique cómo arrancarla.
