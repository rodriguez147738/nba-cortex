# Tablero de tareas

Estados: `pendiente` · `en curso (<IA>)` · `en revisión (<revisor>)` · `hecha`.
Una tarea se considera hecha cuando tiene la PR integrada y los tests en verde.

## Fase 0 — Fundaciones (12–14 dic)
| ID | Tarea | Responsable | Revisor | Estado |
|---|---|---|---|---|
| T-00 | Repositorio, harness multi-IA, hooks | Claude | Codex | hecha |
| T-01 | Auditoría de cobertura RS/PO 1947–2026 y relleno de huecos | Claude | Codex | hecha |
| T-02 | Capas Silver y Gold + contratos Pandera + tests de datos | Claude | Codex | hecha (PR #1) |
| T-03 | **Memoria breve del Capstone (entrega el 22 dic, final del día)** | Antigravity | Claude | pendiente |
| T-04 | Ampliar los tests de datos de Gold (invariantes y casos límite) | Codex | Claude | pendiente |
| T-05 | Cruce de IDs de box score: 39 jugadores (≈8.000 actuaciones, 0,55 %) sin `player_id` por variantes de nombre (Nene Hilario, Johnny Kerr) o ID NBA duplicado en origen (Ed O'Bannon 709/77741). Tabla de alias muchos-a-uno `nba_person_id → player_id` | Claude | Codex | pendiente |

## Fase 1 — Modelos (dic–ene)
| ID | Tarea | Responsable | Revisor | Estado |
|---|---|---|---|---|
| T-10 | Arquetipos de jugadores: PCA/UMAP + K-Means/GMM sobre `gold.obt_player_season` | Codex | Claude | pendiente |
| T-11 | Modelo de probabilidad de victoria por partido (LogReg/RF/XGBoost/MLP + Brier) | Codex | Claude | pendiente |
| T-12 | Simulador Montecarlo de playoffs (10.000 simulaciones vectorizadas) | Codex | Claude | pendiente |
| T-13 | Modelo contrafactual de traspaso (*what-if*) | Codex | Claude | pendiente |

## Fase 2 — Producto
| ID | Tarea | Responsable | Revisor | Estado |
|---|---|---|---|---|
| T-20 | Contrato de la API (`docs/contratos_api.md`) | Claude | Antigravity | pendiente |
| T-21 | API FastAPI de solo lectura sobre Gold | Claude | Codex | pendiente |
| T-22 | Servidor MCP (FastMCP) con 5 herramientas | Claude | Codex | pendiente |
| T-23 | Agente orquestador (LangGraph) + RAG | Claude | Codex | pendiente |
| T-30 | Web: Mapa de ADN (clusters) | Antigravity | Claude | pendiente |
| T-31 | Web: Multiverso de los anillos | Antigravity | Claude | pendiente |
| T-32 | Web: Laboratorio del GM | Antigravity | Claude | pendiente |
| T-33 | Web: chat del AI General Manager | Antigravity | Claude | pendiente |

## Fase 3 — Entrega
| ID | Tarea | Responsable | Revisor | Estado |
|---|---|---|---|---|
| T-40 | Observabilidad (Langfuse) y seguridad (OWASP LLM) | Codex | Claude | pendiente |
| T-41 | Docker Compose y despliegue | Claude | Antigravity | pendiente |
| T-42 | Presentación y guion del vídeo | Antigravity | Claude | pendiente |
