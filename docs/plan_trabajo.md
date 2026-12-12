# Plan de trabajo multi-IA — NBA Cortex

Tres IAs trabajan en el mismo repositorio. La fuente común de instrucciones es `AGENTS.md`.
Este documento dice **quién hace qué, quién revisa a quién y cómo se coordinan**.

## 1. Roles

| IA | Rol principal | Por qué esta IA | Áreas que posee |
|---|---|---|---|
| **Claude Code** | Líder técnico · Ingeniería de datos · Backend y agente | Tareas largas y autónomas, orquestación de subagentes. MCP es un protocolo de Anthropic. | `src/ingestion`, `src/silver`, `src/gold`, `src/quality`, `src/api`, `src/mcp_server`, `src/agent`, Docker |
| **Codex** | Ingeniero de ML · Tests · Revisor principal | Código algorítmico y numérico, `/review` integrado. | `src/ml` (arquetipos, probabilidad de victoria, Montecarlo, what-if), estrategia de tests, auditoría OWASP |
| **Antigravity** | Frontend · QA en navegador · Documentación | Agente con navegador integrado para probar la web; Gemini, modelo multimodal (vídeo, imágenes, presentaciones). | `web/`, pruebas E2E, `docs/memoria`, presentación y guion del vídeo |

## 2. Matriz de revisión cruzada

Ninguna IA aprueba su propio código. El autor abre la PR y el revisor deja sus hallazgos como comentarios con `fichero:línea`.

| Autor ↓ / Revisor → | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Claude Code (datos, API, MCP) | — | **Revisor** | Prueba la API desde la web |
| Codex (ML, tests) | **Revisor** | — | — |
| Antigravity (web, docs) | **Revisor** | Revisa la seguridad del front | — |

La persona es quien hace el *merge* final a `main`.

## 3. Contratos entre áreas (lo que permite trabajar en paralelo)

```
Bronze ──Claude──▶ Silver ──Claude──▶ Gold (DuckDB) ──▶ Codex: src/ml (lee solo Gold)
                                            │
                                            ├──▶ Claude: API REST + servidor MCP
                                            │              │
                                            └──▶ data/gold/exports/*.json ──▶ Antigravity: web/ (mock hasta que exista la API)
```

- **ML solo lee Gold** (`read_only=True`). Si le falta una columna, la pide en `docs/TAREAS.md`; no toca Silver.
- **La web solo consume la API** (o `data/gold/exports/` mientras la API no exista). El contrato de la API se acuerda en `docs/contratos_api.md` antes de implementarla.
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
