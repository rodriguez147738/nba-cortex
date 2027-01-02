# Tablero de tareas

Estados: `pendiente` · `en curso (<IA>)` · `en revisión (<revisor>)` · `hecha`.
Una tarea se considera hecha cuando tiene la PR integrada y los tests en verde. Qué es cada funcionalidad (F1–F8):
`docs/producto.md`.

**Fechas clave**: memoria breve el 22-12-2026 · Antigravity disponible hasta el 28-12-2026 (no se renueva: solo
memoria y revisiones) · entrega final el 28-01-2027.
**Revisión**: hasta el 28-12, las PR de Claude y Codex las revisan **Codex o Claude y además Antigravity** (máximo
2 rondas por PR). Desde el 29-12, solo la revisión cruzada Claude ↔ Codex.

## Fase 0 — Fundaciones y datos (hasta el 22 dic)
| ID | Tarea | Responsable | Revisor | Estado |
|---|---|---|---|---|
| T-00 | Repositorio, harness multi-IA, hooks | Claude | Codex | hecha |
| T-01 | Auditoría de cobertura RS/PO 1947–2026 y relleno de huecos | Claude | Codex | hecha |
| T-02 | Capas Silver y Gold + contratos Pandera + tests de datos | Claude | Codex | hecha (PR #1) |
| T-03 | **Memoria breve del Capstone (entrega el 22 dic, final del día)** | Antigravity | Claude | pendiente |
| T-04 | Ampliar los tests de datos de Gold (invariantes y casos límite) | Codex | Claude | pendiente |
| T-05 | Cruce de IDs de box score: 39 jugadores (≈8.000 actuaciones, 0,55 %) sin `player_id` por variantes de nombre (Nene Hilario, Johnny Kerr) o ID NBA duplicado en origen (Ed O'Bannon 709/77741). Tabla de alias muchos-a-uno `nba_person_id → player_id`. Resultado: 34 cruzados (3 por normalización de letras, 26 por equipo + temporada, 5 alias); quedan 5 novatos de 2027 sin ficha en BBRef | Claude | Codex | hecha (PR #4) |
| T-06 | Datos de fase 1: clasificaciones 1947–2026, ausencias por partido, `series_id`, épocas; `producto.md` y contratos de ML y API | Claude | Codex + Antigravity | hecha (PR #3) |
| T-07 | Notebook de exploración de Gold (`notebooks/exploracion_datos.ipynb`) | Claude | Codex | hecha (PR #3) |

## Fase 1 — Núcleo: partido, simulación, API y web (23 dic – 10 ene)
| ID | Tarea | F | Responsable | Revisor | Estado |
|---|---|---|---|---|---|
| T-10 | Variables por época (`src/ml/features.py`: fuerza de equipo, impacto, defensa) | F1-F3 | Codex | Claude | hecha (PR #5) |
| T-11 | Modelo de probabilidad de victoria por partido (LogReg/XGBoost + Brier por época, validación temporal) | F1 | Codex | Claude | hecha (PR #5) |
| T-12 | Simulador Montecarlo de playoffs partido a partido (10.000 simulaciones vectorizadas, formato de serie por época) | F1 | Codex | Claude | hecha (PR #11) |
| T-13 | API FastAPI de solo lectura: partidos, día, jugador, equipo, playoffs (`docs/contratos_api.md`) | F4 | Claude | Codex | hecha (PR #6) |
| T-14 | Web (React + Vite + TypeScript) sobre la API: día, partido, jugador, equipo-temporada, cuadro de playoffs | F4 | Claude | Codex | hecha (PR #7) |
| T-36 | Draft de cada año y campeones y premios (MVP, mejor defensor, novato, sexto hombre, más mejorado, Clutch): API (`/draft/{season}`, `/award-winners`) y web | F4 | Claude | Codex | hecha (PR #9) |
| T-37 | MVP de las Finales (BBRef, desde 1969): Bronze, `silver.finals_mvp`, `gold.fact_finals_mvp`, `/award-winners` y `/players/{id}`; en la web, en premios, campeones, temporada y palmarés | F4 | Claude | Codex | hecha (PR #10) |
| T-40 | Promedios por partido de cada jugador de los dos equipos en una serie de playoffs: API (`/playoffs/series/{series_id}/players`) y página de la serie | F4 | Claude | Codex | hecha (PR #14) |
| T-41 | Simulador en la web: API (`/playoffs/{season}/odds`, `/playoffs/series/{series_id}/odds`) sobre la salida de T-12; probabilidad de superar cada ronda en el cuadro, desde el inicio o desde un día, y la de ganar la serie antes de cada partido | F1 | Claude | Codex | hecha (PR #16) |
| T-42 | Anillos en el palmarés de cada jugador: API (`championships` en `/players/{player_id}`: las temporadas en las que estuvo en la plantilla del campeón en los playoffs, con su equipo) y web | F4 | Claude | Codex | hecha (PR #17) |
| T-43 | Totales y carrera en la ficha de cada jugador: API (totales de cada temporada y `career` en `/players/{player_id}`) y web (promedios o totales, con la carrera al pie, en temporada regular y playoffs) | F4 | Claude | Codex | hecha (PR #19) |
| T-45 | Web: selector para saltar a cualquier temporada en Líderes y en la página de cada temporada, como el del draft (componente común `YearPicker`) | F4 | Claude | Codex | hecha (PR #22) |
| T-46 | API y web: el 2.º y el 3.º de cada votación en la lista de cada premio (nombre, equipo y votos al 1.º), con el equipo al lado de cada jugador para que quepa todo (`runners_up` en `/award-winners`) | F4 | Claude | Codex | hecha (PR #22) |
| T-48 | API y web: quintetos All-NBA, All-Defensive y All-Rookie y All-Star de cada temporada, en el selector de premios (`/selections/{kind}`), con una tarjeta por quinteto o equipo y selector de temporada | F4 | Claude | Codex | hecha (PR #23) |
| T-49 | API y web: todas las avanzadas de cada jugador en su propia tabla de la ficha (OWS, DWS, OBPM, DBPM, USG%, ORtg, DRtg, +/- en pista...), en temporada regular o playoffs y en promedios o totales, con la carrera al pie; en la básica, los tiros anotados e intentados por partido y el eFG%. Las mismas avanzadas, en los líderes de cada temporada | F4 | Claude | Codex | hecha (PR #24) |
| T-50 | Gold, API y web: +/- en pista y On-Off de los playoffs desde 1997, calculados con los quintetos (`fact_player_playoff_on_off`), porque la fuente de los de temporada regular no los trae; en la ficha del jugador y en los líderes | F4 | Claude | Codex | hecha (PR #25) |
| T-54 | Datos: los errores de la fuente en los box scores de jugador antiguos se corrigen en Silver y no en la API (decisión del usuario): `null` donde el 0 es un dato que no se apuntó (Jerry West, 49 puntos «en 0 minutos» en 1965), también en los equipos; 284 líneas copiadas a un compañero que no jugó, 61 partidos apuntados a otro jugador o al equipo rival y las marcas falsas (`data/reference/box_score_corrections.csv`), 9 marcadores (`game_score_corrections.csv`) y 178 líneas que faltaban (`box_score_missing_lines.csv`). Los jugadores suman el marcador en todos los equipos-partido con box de jugadores menos 42 (eran 524). La API, el MCP y la web pierden los parches que tenían | F4 | Claude | Codex | hecha (PR #31) |
| T-55 | API y web: sección «Históricos» (`/historicos`), con los récords en temporada regular y en playoffs: los totales de toda la carrera (con las victorias), los mejores promedios de una temporada y las mejores marcas en un partido (`/career-leaders`, `/season-highs` y `/game-highs`). Nuevos mínimos de partidos, los mismos en Líderes: 55 en las temporadas de 82, 45 en 2020 y 2021, 42 en 2012, 30 en 1999 y el 65 % hasta 1967 | F4 | Claude | Codex | hecha (PR #29) |
| T-59 | Silver, Gold, API y web: triples-dobles y dobles-dobles en Históricos, de toda la carrera y de una temporada. Los triples-dobles de temporada regular son el recuento oficial de Basketball-Reference (`fact_player_season.triple_doubles`, columna nueva); los de playoffs y los dobles-dobles se cuentan en los box scores (`src/api/box_counts.py`), con los partidos antiguos en los que no se sabe | F4 | Claude | Codex | hecha (PR #34) |
| T-60 | Silver, Gold, API y web: sección «Equipos» (`/equipos`), con las 30 franquicias actuales y las 15 que desaparecieron. De cada una (`/franchises/{team_abbr}`): campeonatos, finales de conferencia ganadas, balance de cada temporada y hasta dónde llegó en los playoffs, líderes de siempre en temporada regular y en playoffs (las estadísticas de los históricos, solo con lo que hizo cada jugador con ella) y los premios, quintetos y All-Star de sus jugadores. `fact_all_star.team_abbr` (columna nueva): el equipo con el que jugaba cada uno el día del All-Star | F4 | Claude | Codex | hecha (PR #34) |

## Fase 2 — Inteligencia: premios, importancia y agente (5 – 20 ene)
| ID | Tarea | F | Responsable | Revisor | Estado |
|---|---|---|---|---|---|
| T-20 | MVP sin votantes desde 1974, barrido de pesos estadística/clasificación 100/0 … 0/100. Desde 1997 usar el ataque ya corregido de T-58 más la defensa A de T-57 | F2 | Codex | Claude | pendiente |
| T-21 | DPOY sin votantes desde 1974, mismo método. Desde 1997 usar defensa A de T-57 para evitar premiar la memoria de temporadas pasadas | F3 | Codex | Claude | pendiente |
| T-22 | Importancia por jugador y dificultad de cada serie en el camino al anillo. Usar lo observado en todos los partidos y tramos sin filtrar por validaciones (T-47), según posesiones jugadas. Desde 1997 usar ataque corregido + B solo como referencia previa, con menos peso para jugadores de primer y segundo año. Mostrar también el orden con v1 y dentro de cada posición | F8 | Codex | Claude | 1997–2026 hecha (PR #35). Anteriores en revisión (Claude) |
| T-23 | Servidor MCP (FastMCP) con las herramientas de `docs/contratos_api.md`; `award_ranking` y `series_importance` se añaden con T-20 a T-22 | F5 | Claude | Codex | hecha (PR #27) |
| T-24 | Agente LLM (GPT-6 Luna de OpenAI) + RAG del glosario y las notas de datos: `POST /chat` en streaming con topes de uso, las herramientas MCP que faltaban (históricos, franquicias y `search_notes`) y un examen de 22 preguntas | F5 | Claude | Codex | hecha (PR #37) |
| T-25 | Web: premios con deslizador de pesos e importancia por serie (el chat del agente, en T-62) | F2, F3, F8 | Claude | Codex | pendiente |
| T-62 | Web: chat con el agente (`/chat`), con la respuesta en streaming, las consultas que hace enlazadas a la página de la web con esos datos y la conversación al cambiar de página | F5 | Claude | Codex | en revisión (Codex) |
| T-38 | Quintetos en pista desde 1997 (1996-97): reconstruir del jugada a jugada de Bronze quién está en pista en cada tramo de cada partido (Eoin Moore como fuente principal y Wyatt para quien entra en las sustituciones del formato antiguo; hoopR no se usa directamente, por sus IDs de ESPN, solo a través del box score de `player_games`, que lo usa para saber quién jugó; en playoffs y play-in, la rotación y las posesiones oficiales de stats.nba.com, descargadas con nba_api por `src/ingestion/download_nba_rotations.py`). `silver.lineup_stints` y `gold.fact_lineup_stint`: partido, 5 + 5 jugadores, duración, posesiones y puntos a favor y en contra. Los titulares de cada periodo se deducen de quién aparece antes de ser sustituido; se valida contra los minutos y el +/- del box score (en playoffs y play-in, también contra el +/- de la rotación oficial) y contra las posesiones oficiales o la estimación del box score. Cobertura comprobada: 38.360 de los 38.378 partidos de Gold desde 1997 tienen jugada a jugada con sustituciones y un marcador final que cuadra; faltan 3 sin jugada a jugada y 15 con un marcador que no cuadra (9 de ellos, de 2019-20 con el jugada a jugada cortado en origen). Resultado: 38.287 partidos reconstruidos (99,76 %), 98,5 % validados por minutos y +/- y 99,0 % por posesiones (las dos a la vez, 97,4 %; en playoffs y play-in, con la rotación oficial, 99,6 %: fallan 10 de 2.475, 3 de ellos por un jugador que sigue en pista tras su expulsión) | F7, F8 | Claude | Codex | hecha (PR #18) |
| T-44 | Rotación y posesiones oficiales también en los partidos de temporada regular que no pasan las validaciones de los quintetos: `download_nba_rotations --games failing` los descarga (con los de la Copa NBA y los que no tienen estadísticas avanzadas, que paraban la descarga) y `lineup_stints` prueba en ellos la rotación oficial. Además, los puntos de cada tramo salen de lo que vale cada canasta y no del marcador de origen, que trae errores sueltos en 2017-18. Resultado: 35.370 de 35.546 partidos de temporada regular de 1997-2026 con las dos validaciones (99,5 %; antes, 34.501, el 97,1 %); ningún partido que ya validaba deja de hacerlo. Los 176 que quedan, con sus causas, en `docs/arquitectura_datos.md` | F7, F8 | Claude | Codex | hecha (PR #20) |
| T-47 | Quintetos de los once partidos de 2019-20 que `PlayByPlay.parquet` de Eoin no trae bien (nueve cortados a medias, entre ellos el quinto Boston-Miami de la final del Este, `0041900305`; uno con los cambios mal anotados, y el play-in Portland-Memphis, que no está): `src/ingestion/download_nba_pbp.py` baja su jugada a jugada de stats.nba.com y `lineup_stints` lo usa en lugar del de Eoin. Los once pasan las dos validaciones, y ya hay quintetos de los 2.440 partidos de playoffs desde 1997. Además, queda escrito que para comparar series (F8) se usan todos los partidos de playoffs, también los 8 que no pasan las validaciones | F8 | Claude | Codex | hecha (PR #21) |
| T-39 | RAPM por temporada desde 1997: regresión ridge sobre `fact_lineup_stint`, en `data/ml/rapm/`; señal adicional para la importancia por serie y los jugadores similares | F7, F8 | Codex | Claude | hecha (PR #26) |
| T-51 | Estimar el RAPM con información previa de BPM y de la temporada anterior. Conservar el RAPM puro de T-39 como referencia | F7, F8 | Codex | Claude | hecha (PR #28) |
| T-56 | RAPM combinado de cierre con BPM actual, BPM y RAPM puro anteriores. Validación y clasificación histórica desde 1997 | F7, F8 | Codex | Claude | hecha (PR #30) |
| T-57 | [RAPM defensivo](estudio_rapm_defensa.md) retrospectivo desde 1997 con validación temporal. A para premios y B para fichas y series. Mostrar incertidumbre (±1,7), menor fiabilidad con poca historia y efecto del contexto. Sin uso en el simulador. Primera prueba independiente en 2026-27 | F2, F3, F7, F8 | Codex | Claude | hecha (PR #32) |
| T-58 | [RAPM de cierre](estudio_rapm_defensa.md) con ataque corregido y defensas de T-57. Sumar A para MVP y B para fichas, series y ranking histórico. Agrupar diferencias pequeñas, advertir del sesgo por posición y comparar con la liga de cada año. Sin uso en el simulador. Primera prueba independiente en 2026-27 | F2, F7, F8 | Codex | Claude | hecha (PR #33) |
| T-52 | Evaluar la señal de ausencias en el simulador y compararla con v5.1 y con la PR #15 sobre los mismos partidos | F1, F6 | Codex | Claude | pendiente |
| T-53 | Si se publica el ranking de RAPM en la API o la web, explicar los mínimos de participación sobre las posesiones medias por equipo (45 % en el combinado, 20 % en la vista ampliada y 60 % en el puro) y permitir consultar a los excluidos | F4 | Claude | Codex | pendiente |

## Fase 3 — What-if, similares y entrega (15 – 28 ene)
| ID | Tarea | F | Responsable | Revisor | Estado |
|---|---|---|---|---|---|
| T-30 | Laboratorio *what-if* (Chris Paul 2018; Lillard por Curry 2015–2022) sobre el simulador | F6 | Codex | Claude | pendiente |
| T-31 | Jugadores similares y mapa de arquetipos | F7 | Codex | Claude | pendiente |
| T-32 | Web: what-if y similares | F6, F7 | Claude | Codex | pendiente |
| T-33 | Observabilidad y seguridad (OWASP LLM) | F5 | Codex | Claude | pendiente |
| T-34 | Docker Compose y despliegue | — | Claude | Codex | pendiente |
| T-35 | Presentación y guion del vídeo | — | Claude | Codex | pendiente |

## Pendientes de datos
- Seguimientos de Codex: discrepancias de robos y tapones en 1982-83; LAL con 15 robos frente a 11 pérdidas de PHI.
- Ausencias: en 2021-22 faltan los DNP por decisión técnica en origen; en 2001, 593 partidos sin ausencias.
- Inactivos desde 2023-24: la lista oficial de Wyatt acaba en 2022-23. Sin ella, el inactivo que no jugó ningún partido
  de los playoffs del campeón no tiene anillo en T-42 (Nikola Topić, OKC 2024-25, lesionado toda la temporada).
- Equipos-partido en los que los jugadores no suman el marcador y no se puede demostrar qué línea falla (42 tras T-54):
  - 20 de 1947 a 1954, sin totales con los que comparar (faltan box de otros partidos), y 18 de 1955 a 1964, casi todos por
    1 o 2 puntos, porque las diferencias con los totales oficiales se reparten entre varios jugadores. También CHI, `0027100160`.
  - `0027800130` (NJN-PHI, 1978-79): se jugó en dos fechas, y Money y Catchings, con los dos equipos; solo hay una línea
    por jugador y partido. `0025600004` (STL, 1956-57): faltan los 4 puntos de Bob Schafer, que BBRef cuenta en SYR.
  - `0029600070` (CLE-DEN, 10-11-1996): el marcador real es 101-86 y faltan los 7 puntos de Marciulionis. `0029800661` (NJN,
    1999): a David Vaughn le sobran 4. Corregirlos obliga a rehacer los quintetos (`fact_lineup_stint`).
- En 1985 siguen sin minutos 80 partidos de Eddie Johnson (KCK), 76 de Charles Jones (PHO), 35 de Ozell Jones (SAS) y 14 de
  Marques Johnson y Derek Smith (LAC): los huecos de sus equipos no suman justo sus minutos oficiales. Los 0 de esos
  partidos que no se pueden demostrar son nulos.
- Faltas, tiros libres intentados, rebotes o asistencias mal apuntados antes de 1997: en unos 80 casos, lo que le sobra o
  le falta al equipo (3 o más) coincide con lo que le sobra o le falta en la temporada a un solo jugador del partido. T-54
  solo corrige las 7 faltas de Adrian Smith (`0026600248`); el resto, por comprobar uno a uno.
- Tras integrar T-54 y reconstruir Gold: volver a generar `src.ml.game_model` y `src.ml.playoff_sim` (Codex, revisión de la PR
  #31). Los 9 marcadores cambian `po_margin`, `srs` o `recent_margin` en 61 partidos de antes de 1997. RAPM y quintetos, no.
- Ceros sin registrar que T-54 no detecta (revisiones de T-40), para conciliar en Silver con los totales de Basketball-Reference:
  - Un dato anotado solo al líder del equipo y 0 a sus compañeros, en 1955-82: rebotes en `1958-R1-DET-CIN` (Clyde
    Lovellette 0 frente a 21), asistencias en `1962-R1-DET-CIN` y pérdidas en `1981-R1-PHI-IND`.
