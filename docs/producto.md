# Producto — NBA Cortex

Qué se construye, con qué datos y con qué método. Las decisiones de este documento están cerradas
(13-12-2026); cambiarlas es una decisión de la persona, no de una IA.

**Fechas**: memoria breve el **22-12-2026** (final del día) · Antigravity disponible hasta el **28-12-2026** (no se
renueva: solo memoria y revisiones) · entrega final (web, vídeo y presentación) el **28-01-2027**.

## Principios comunes

- **Variables por época**: cada temporada usa todas las estadísticas que existían entonces, no el mínimo común.
  Épocas en `dim_season.era`:

  | Época | Temporadas | Disponible | No existe |
  |---|---|---|---|
  | E0 | 1947–1973 | puntos, tiros, libres, asistencias (1948+), rebotes (1951+) | robos, tapones, rebotes divididos, pérdidas, triple |
  | E1 | 1974–1979 | + robos, tapones, rebotes ofensivos/defensivos, pérdidas (1978+) | triple |
  | E2 | 1980–1996 | + triple | +/-, ausencias |
  | E3 | 1997–2027 | box score completo, +/-, ausencias con motivo, tiro por distancia, on/off, jugada a jugada (quintetos en pista: T-38) | datos de seguimiento |

  La clasificación final (división, puesto en ella y en la liga; conferencia desde 1971) existe para **todas** las temporadas.

- **Sin etiquetas falsas**: la temporada en curso (`season_complete = false`) nunca se usa como verdad para entrenar ni evaluar.
- **ML solo lee Gold** y escribe sus resultados en `data/ml/` (ver `docs/contratos_ml.md`).
- **Validación temporal**: entrenar con temporadas anteriores y evaluar con posteriores; nunca mezclar al azar partidos de la misma temporada.

## Las 8 funcionalidades

### F1 · Simulación de playoffs partido a partido
- **Qué**: dado el cuadro de una temporada, simular cada serie partido a partido (localía 2-2-1-1-1 / 2-3-2 según la época)
  10.000 veces y dar la probabilidad de cada equipo de ganar cada ronda y el anillo.
- **Dos modos**: *desde el inicio* (de los playoffs o de una serie) y *desde un partido concreto*, con los resultados
  ya jugados fijados y las bajas conocidas a esa fecha (p. ej. partido 6 de la final del Oeste de 2018).
- **Datos**: `fact_game` (con `series_id`), `fact_team_game`, `obt_team_season`, `fact_playoff_series`, `fact_player_game_absence` (1997+).
- **Método**: modelo de probabilidad de victoria por partido (fuerza de cada equipo en esa época, localía, descanso y,
  desde 1997, bajas conocidas) → Montecarlo vectorizado. Evaluación: Brier y log-loss por época frente al resultado real.
- **Responsable**: Codex (modelo y simulador) · Claude (variables en Gold y API).

### F2 · MVP sin votantes
- **Qué**: ranking de candidatos a MVP de cada temporada desde **1974** como media ponderada de
  **impacto individual** y **clasificación del equipo en temporada regular**, con barrido de pesos
  100/0, 90/10, …, 0/100. **No se imitan las votaciones históricas** (los votos solo se muestran al lado como referencia).
- **Impacto individual**: índice por época con las estadísticas disponibles (BPM, WS/48, VORP, PER, TS%, uso,
  puntos/rebotes/asistencias por 100 posesiones…), estandarizado dentro de cada temporada (z-score) para comparar épocas.
- **Clasificación**: % de victorias, SRS y puesto en la liga (`league_rank`) del equipo, estandarizados por temporada;
  puesto de conferencia desde 1971.
- **Jugadores traspasados**: estadística de la fila `TOT`; clasificación = media de la de sus equipos ponderada por
  partidos jugados con cada uno.
- **Salida**: para cada temporada y cada reparto de pesos, el top 10 (el modelo guarda 25) y el ganador. En la web,
  un deslizador de pesos y, al lado, la votación real como referencia (MVP desde 1956).
- **Responsable**: Codex · revisa Claude.

### F3 · DPOY sin votantes
- Igual que F2, desde **1974** (primer año con robos y tapones), con un índice defensivo: DBPM, DWS, robos y tapones
  por 100 posesiones, % de rebote defensivo y rating defensivo del equipo. Mismo barrido de pesos.
- El premio real solo existe desde 1983: de 1974 a 1982 nuestro DPOY no tiene votación con la que compararse.
- **Límite conocido**: sin datos de seguimiento, y sin quintetos antes de 1997, la defensa exterior se mide mal. Se
  dice en la memoria.

### F4 · Web de consulta tipo enciclopedia
- **Qué**: páginas propias (diseño propio, no una copia de ninguna web) de partido (box score de los dos equipos),
  día (todos los partidos de una fecha: p. ej. 14-11-2007), jugador (temporadas, premios, playoffs), equipo-temporada
  y serie de playoffs.
- **Datos**: Gold mediante la API de solo lectura (`docs/contratos_api.md`).
- **Responsable**: Claude (API y web) · revisa Codex.

### F5 · Agente LLM sobre los datos
- **Qué**: preguntas en lenguaje natural («¿quién lideró en tapones los playoffs de 1994?») respondidas con
  **herramientas MCP** que consultan Gold con SQL parametrizado y plantillas cerradas, no SQL libre generado por el modelo.
- **RAG** solo para explicar: el glosario de estadísticas y notas de datos (`docs/glosario.md`), escrito para aficionados.
  Las notas técnicas de arquitectura y cobertura no entran.
- **LLM**: GPT-6 Luna de OpenAI (decidido el 1-1-2027 por precio: el examen entero cuesta menos de 0,01 $). Ni el
  servidor MCP ni el agente dependen de él: cambiarlo es cambiar un fichero (`src/agent/openai_llm.py`).
- **Responsable**: Claude (servidor MCP y agente) · revisa Codex (seguridad OWASP LLM).

### F6 · Laboratorio *what-if*
- **Ejemplos fijados**: Chris Paul sano en los partidos 6 y 7 de la final del Oeste de 2018; Damian Lillard en lugar
  de Stephen Curry en los Warriors de 2015 a 2022.
- **Método**: se modifica la fuerza del equipo (quitar o añadir la contribución del jugador según F8/impacto) y se
  vuelve a simular con F1 **sobre el cuadro real de playoffs**. Se muestra la distribución, no un único resultado.
- **Alcance**: Lillard por Curry se simula en 2015-2019 y 2022. En 2020 y 2021 GSW no jugó los playoffs: haría falta
  simular la temporada regular y el play-in, que queda fuera; la API marca esos años como no disponibles.
- **Bajas**: solo cuentan como conocidas antes del partido las lesiones, sanciones y ausencias personales, no las
  decisiones técnicas (ver `docs/contratos_ml.md`).
- **Responsable**: Codex · revisa Claude.

### F7 · Jugadores similares
- **Qué**: los N jugadores-temporada más parecidos a uno dado, comparando solo con variables de su época
  (perfil estadístico por 100 posesiones, tiro, tamaño, edad).
- **Método**: estandarización por temporada + distancia coseno / vecinos más próximos; arquetipos con PCA/UMAP +
  K-Means/GMM como apoyo visual.
- **Responsable**: Codex · revisa Claude.

### F8 · Importancia de cada jugador en cada serie de playoffs
- **Qué**: para cada serie, cuánto aportó cada jugador a ganarla y, sumando las series del camino al anillo
  **ponderadas por la dificultad de cada serie**, quién fue el jugador más determinante del título.
- **Importancia en la serie.** Ordenar por la contribución en puntos sobre una referencia de −2 por 100
  posesiones. Puede ser negativa. Se combina el nivel previo de regular (ataque corregido y defensa B desde 1997)
  con el cambio observado en la serie y el cuadre con el marcador. Un jugador extraordinario que mantiene
  su nivel puede ser el primero. Mostrar aparte cuánto superó o quedó por debajo de lo esperado.
- **Comparar series.** Ordenar por lo aportado por 100 posesiones del equipo. Esta escala
  incorpora las ausencias y cuánto jugó, sin favorecer series largas, ritmos altos ni prórrogas.
  Mostrar también el impacto por 100 en pista, la media por partido y el acumulado.
- **Cómo leer el orden desde 1997.** Mostrar los márgenes del 95 % para lo aportado en esos partidos y para
  su nivel subyacente. El primero determina los igualados con el líder. El cambio del box score
  ayuda a reconstruir esos marcadores y apenas se repite en los demás partidos. Incluir puesto
  por equipo, posición y contraste con RAPM v1. Avisar del sesgo por 100 posesiones en bases
  (+1,5), escoltas (+1,1), ala-pívots (−1,4) y pívots (−1,6). El on/off es informativo.
  La influencia del nivel defensivo previo se reduce en los dos primeros años de carrera.
- **Partidos de cada serie**: se usan **todos**, también con los quintetos en pista (`fact_lineup_stint`, desde 1997):
  los 8 partidos de playoffs que no pasan sus validaciones no se filtran, porque su error es mínimo y quitar un partido
  cambia mucho más la serie (cuáles son y qué falla en cada uno, en `docs/arquitectura_datos.md`, «Comparar series»).
- **Dificultad de la serie.** Medir cuánto costó ganar con las derrotas y los partidos ajustados,
  junto con la fuerza del rival y la localía conocidas antes de jugar. Cualquier ronda puede pesar
  más. Para el título, ponderar las aportaciones por 100 posesiones del equipo en las series que jugó el campeón. Mostrar también
  la media con pesos iguales y la suma simple de puntos.
- **Datos**: `fact_player_game` + `fact_game.series_id` + `fact_playoff_series` + `obt_team_season`.
- **Cobertura.** Separar los rankings de 1997–2026, 1984–1996, 1974–1983 y 1963–1973. En las 366 series
  anteriores a 1997 con valoración, los márgenes son orientativos. Entre 1974 y 1996 usar posesiones del
  box score en las series completas y añadir al nivel previo el rendimiento de regular según los minutos de
  cada jugador. En 1963–1973 usar contexto de equipo y minutos. Señalar minutos
  imputados y baja fiabilidad. En 1963–1973, la API y la web mostrarán el grupo de cabeza de cada serie
  (`tied_first`) sin destacar un número uno. Para 1947–1962 mostrar únicamente estadísticas y cobertura.
  Véanse el [contrato](contratos_ml.md), la [validación moderna](estudio_importancia_series.md) y la
  [comparación de métodos históricos](estudio_series_historicas.md).
- **Validación cualitativa**: los MVP de las Finales deberían salir arriba con frecuencia, pero no son la etiqueta.
- **Responsable**: Codex · revisa Claude.

## Qué no se hace (y por qué)

- Imitar a los votantes de MVP/DPOY: decisión de producto.
- MVP/DPOY antes de 1974: faltan robos, tapones y rebotes divididos.
- Quintetos en pista y RAPM antes de 1997: no hay jugada a jugada (desde 1997, T-38 y T-39).
- Conferencias antes de 1971: no existían (la liga se dividía en "divisiones" que hacían su papel).
