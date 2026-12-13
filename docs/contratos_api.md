# Contrato de la API (borrador v1)

API REST (FastAPI, `src/api/`) sobre Gold y las salidas de ML (`docs/contratos_ml.md`). La web y el servidor MCP
solo consumen esta API. La API y la web las hace Claude (T-13 y siguientes), así que el JSON exacto de cada respuesta
se fija en T-13 con un esquema Pydantic por endpoint, que es el contrato. Este documento fija las rutas, las reglas
y el contenido. Cambiar una respuesta ya publicada exige una PR revisada por Codex.

## Reglas

- Todo `GET` y de solo lectura, salvo `POST /chat` (el agente). Prefijo `/api/v1`, JSON en `snake_case`,
  porcentajes en 0–1, fechas ISO (`2007-11-14`).
- Conexión a DuckDB con `read_only=True` y consultas parametrizadas. Nada de SQL recibido del cliente.
- Listas paginadas con `?limit=` (por defecto 50, máximo 500) y `?offset=`; respuesta `{"items": [...], "total": n}`.
- Errores: `404 {"detail": "..."}` si no existe; `422` si un parámetro no es válido.
- `season` = año de cierre; `season_type` ∈ {regular, playoffs, play_in}.

## Endpoints

| Ruta | Funcionalidad | Devuelve |
|---|---|---|
| `GET /seasons` | F4 | temporadas con época, campeón y `season_complete` |
| `GET /games?date=2007-11-14` | F4 | partidos del día: `game_id`, equipos, marcador, `season_type`, `series_id` |
| `GET /games/{game_id}` | F4 | partido + box score de los dos equipos (`teams[]`, `players[]`) + ausencias (`absences[]`) |
| `GET /players?q=lillard` | F4 | búsqueda por nombre: `player_id`, nombre, temporadas |
| `GET /players/{player_id}` | F4 | bio + temporadas (`regular`, `playoffs`) + premios |
| `GET /players/{player_id}/similar?season=2016` | F7 | 10 vecinos con `similarity` |
| `GET /teams/{team_abbr}/{season}` | F4 | balance, conferencia, puesto, plantilla con sus estadísticas, series de playoffs |
| `GET /playoffs/{season}` | F1, F4 | cuadro: series con ronda, equipos, resultado y partidos |
| `GET /playoffs/{season}/odds?scenario=base&from_game=0041700306` | F1, F6 | probabilidades por ronda de cada equipo. Sin `from_game`, desde el inicio; con él, desde ese partido. Rondas que no existían esa temporada: `null`. Escenario no disponible (`available = false`): `200` con `available: false`, `unavailable_reason` y sin probabilidades |
| `GET /playoffs/series/{series_id}/importance` | F8 | importancia de cada jugador en la serie y dificultad |
| `GET /playoffs/{season}/title-run` | F8 | jugadores más determinantes del campeón |
| `GET /leaders/{season}?stat=pts&per=game&season_type=regular` | F4, F5 | líderes de una estadística de una lista cerrada (`pts`, `trb`, `ast`, `stl`, `blk`, `fg3`, `per`, `ws`, `bpm`…). `per ∈ {game, total}` (por defecto `game`); en promedios, solo jugadores con el mínimo oficial de partidos de esa época (en totales, todos). `season_type ∈ {regular, playoffs}`; `play_in` o una estadística que no existía en esa época → `422` |
| `GET /awards/{award}/{season}?weight_stats=0.7` | F2, F3 | `award ∈ {mvp, dpoy}`, `season ≥ 1974`, `weight_stats ∈ {0.0, 0.1, …, 1.0}` (otro valor → `422`). Top 25 para ese reparto de pesos (la web muestra 10) y, al lado, la votación real cuando existe (DPOY: desde 1983). Traspasados: estadística `TOT` y `teams[]` con sus equipos reales (Durant 2023: BRK y PHO), nunca un enlace a `TOT` |
| `GET /whatif/scenarios` | F6 | escenarios con `available` y `unavailable_reason` (p. ej. Lillard por Curry en 2020 y 2021: sin playoffs de GSW) |
| `GET /archetypes?season=2016` | F7 | puntos del mapa de arquetipos |
| `POST /chat` | F5 | `{"messages": [...]}` → respuesta del agente (en streaming), con las herramientas MCP que usó y sus argumentos. Sin estado en el servidor; límite de longitud y de peticiones por minuto |

## Ejemplo de respuesta: `GET /games?date=2007-11-14`

```json
{
  "items": [
    {"game_id": "0020700123", "season": 2008, "season_type": "regular", "game_date": "2007-11-14",
     "home": {"team_abbr": "BOS", "pts": 101}, "away": {"team_abbr": "NJN", "pts": 86}, "series_id": null}
  ],
  "total": 1
}
```
(Valores ilustrativos: la forma es el contrato; los datos reales salen de Gold.)

## Herramientas MCP (F5)

El servidor MCP (`src/mcp_server/`) expone las mismas consultas como herramientas con argumentos tipados:
`search_player`, `player_season_stats`, `game_box_score`, `games_on_date`, `playoff_bracket`, `season_leaders`
(= `/leaders`), `award_ranking`, `series_importance`. RAG solo sobre el glosario y las notas de datos.
