# NBA Cortex · web

Web de consulta de NBA Cortex (tarea T-14): React 19 + Vite + TypeScript sobre la API de solo lectura de `src/api/`.
No guarda datos propios: todo sale de la API, y la API sale de Gold.

## Arrancar

Hacen falta Node.js 22 o posterior y el entorno de Python del proyecto con Gold construido. Desde la raíz del repo:

```powershell
# 1. la API (puerto 8000)
.venv\Scripts\python.exe -m uvicorn src.api.main:app --port 8000

# 2. la web (otra terminal; la primera vez, npm --prefix web install)
npm --prefix web run dev
```

La web queda en http://127.0.0.1:5173. Vite reenvía `/api` y `/health` a la API (`NBA_CORTEX_API` cambia el destino,
por defecto `http://127.0.0.1:8000`).

## Páginas

| Ruta | Qué muestra |
|---|---|
| `/` | Temporadas por décadas, con su campeón, y accesos rápidos |
| `/temporada/:season` | Clasificación por conferencias (o divisiones antes de 1971), campeón, líderes y premios; flechas y selector para ir a otra temporada |
| `/dia/:date` (`/dia` = último día con partidos) | Partidos del día, con paso al día anterior y siguiente con partidos |
| `/partido/:gameId` | Marcador, estadísticas de equipo, box score y bajas |
| `/jugador/:playerId` | Ficha, palmarés (con los anillos y los quintetos ideales), dos tablas de temporadas, la básica y la de avanzadas, cada una en temporada regular o playoffs y en promedios o totales (con el total de los traspasados y la carrera al pie), y votaciones |
| `/equipo/:teamAbbr/:season` | Balance, puesto, rendimiento, series de playoffs y plantilla |
| `/playoffs/:season` (`?desde=<partido>`) y `/playoffs/:season/:seriesId` | Cuadro de playoffs con las probabilidades del simulador de superar cada ronda, desde el inicio o desde un día; partidos de una serie con la probabilidad de ganarla antes de cada uno, y promedios de cada jugador de los dos equipos |
| `/lideres/:season` (`/lideres` = última temporada terminada) | Líderes por estadística (las básicas, en promedio o total, y todas las avanzadas) y fase; flechas y selector para ir a otra temporada |
| `/draft/:season` (`/draft` = el último) | Elecciones del draft de ese año, con el equipo de la temporada siguiente; paso al anterior y al siguiente y selector de año |
| `/premios?ver=` | Campeones y premios: todo por temporada, solo los campeones con su MVP de las Finales (`campeones`) o un premio (`mvp`, `finals_mvp`, `dpoy`, `roy`, `smoy`, `mip`, `clutch_poy`), con el 2.º y el 3.º de cada votación y sus votos al 1.º |
| `/premios?ver=&temporada=` | Quintetos (`all_nba`, `all_defense`, `all_rookie`) o All-Star (`all_star`) de una temporada; sin `temporada`, la última |
| `/historicos` (`?en=temporada`, `?en=partido`) | Récords de toda la carrera, de una temporada (promedios) o de un partido: el número 1 de cada estadística, en dos columnas, temporada regular y playoffs |
| `/historicos/:phase` (`regular` o `playoffs`; `?en=`, `?stat=`, `?desde=`) | Los cinco primeros de cada estadística; con `stat`, la lista completa, de 50 en 50 |
| `/equipos` | Las franquicias actuales y las que desaparecieron, con sus campeonatos y su balance |
| `/equipos/:teamAbbr` (`?ver=lideres`, `?ver=premios`; en los líderes, `?fase=playoffs`, `?stat=`, `?desde=`) | La historia de una franquicia (vale cualquiera de sus abreviaturas): títulos, sus temporadas, sus líderes o los premios de sus jugadores |
| `/chat` | Preguntas al agente (F5): la respuesta según la escribe y cada consulta que hace, con enlace a la página de esos datos. La conversación se conserva al ir a otra página y se pierde al recargar |
| `/buscar?q=` | Búsqueda de jugadores |

## Comandos

| Comando | Para qué |
|---|---|
| `npm --prefix web test` | Tests de componentes y páginas (Vitest + Testing Library, API simulada) |
| `npm --prefix web run typecheck` | Comprobación de tipos (`tsc -b`) |
| `npm --prefix web run lint` | oxlint, sin avisos permitidos |
| `npm --prefix web run e2e` | Pruebas de extremo a extremo con Playwright contra la API, el Gold y la salida del simulador reales |
| `npm --prefix web run build` | Compilación de producción en `web/dist` |

Las pruebas de extremo a extremo arrancan la API y la web si no lo están. Además de Gold, necesitan la salida del
simulador (`data/ml/playoff_sim/odds.parquet`, con `python -m src.ml.playoff_sim`), y `NBA_CORTEX_PYTHON` con la ruta
del Python del entorno (por defecto usan `python` del PATH) y usan el Edge de Windows; en otro sistema,
`PLAYWRIGHT_CHANNEL=chrome`.

## Tipos de la API

`src/api/types.gen.ts` se genera a partir del OpenAPI de la API; no se edita a mano. Tras cambiar
`src/api/schemas.py`:

```powershell
.venv\Scripts\python.exe -m src.api.typescript
```

`tests/test_api.py` falla si el fichero no está al día.

## Chat

Necesita la clave del LLM en la API (README de la raíz); sin ella, la página dice que no está configurado. Cada pregunta
gasta saldo: los tests y las pruebas de Playwright simulan la respuesta y nunca preguntan de verdad.

La respuesta la escribe un modelo, así que se trata como texto no fiable: `ChatTurn.tsx` solo pinta párrafos, listas,
tablas y énfasis; ni enlaces, ni imágenes, ni HTML. Los enlaces a la web los pone `lib/chat.ts` a partir de las consultas
que hizo el agente, después de validar sus argumentos.

## Estructura

- `src/api/`: cliente (`client.ts`), lectura de la respuesta del chat (`chat.ts`), hook con caché (`useApi.ts`) y tipos generados.
- `src/pages/`: una página por ruta. `src/components/`: tabla ordenable, enlaces, buscador, estados de carga y error.
- `src/lib/`: formato en español, etiquetas y lógica sin React (clasificación, cuadro, traspasos…), con sus tests.
- `src/test/`: preparación de los tests, API simulada y fixtures tipados.
- `e2e/`: pruebas de Playwright.
