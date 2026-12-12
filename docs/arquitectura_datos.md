# Arquitectura de datos — Bronze → Silver → Gold

```
data/bronze/  (6,6 GB, inmutable)   ──src/silver──▶  data/silver/*.parquet  ──src/gold──▶  data/gold/nba_cortex.duckdb
 6 fuentes, mucha información repetida      1 tabla por entidad, contratos Pandera         modelo dimensional + OBT
```

Ejecución: `python -m src.pipeline`, que tarda unos 2 minutos. La validación está en `src/silver/schemas.py`
(Pandera, `lazy=True`) y en `tests/test_gold_data.py`.

## 1. Qué fuente gana para cada dato (deduplicación)

Bronze tiene la misma información repetida en varias carpetas. Para cada entidad se elige **una única fuente
de verdad**, la más completa y fiable. Las demás se usan solo para rellenar huecos, deduplicando por clave, o se descartan.

| Entidad Silver | Fuente principal | Relleno de huecos | Descartado (duplicado) y motivo |
|---|---|---|---|
| `games` (partido) | Eoin Moore `Games.csv` (1946–2026) | Wyatt `game.csv`: 1.801 partidos de 1947–1954 que Eoin no tiene. Deduplicado por ID oficial NBA. | hoopR `team_box`, porque solo cubre desde 1994 y usa IDs de ESPN; `playoffs_series_*` antiguo |
| `team_games` (equipo-partido) | Eoin `TeamStatistics.csv` | Wyatt `game.csv` en formato ancho convertido a largo | hoopR `team_box`, `TeamStatisticsExtended` (solo desde 1997) |
| `player_games` (jugador-partido) | Eoin `PlayerStatistics.csv` | — | hoopR `player_box` (desde 1994); `NBA Player Box Score Stats(1950-2022)` (solo hasta 2022) |
| `player_seasons` regular | Sumitro (Basketball-Reference): Totals + Advanced + Per 100 + Season Info | — | `Player Per Game` y `Per 36` (se derivan de Totals); `NBA Player Stats(1950-2022)`; nba_api per100 (solo 2 temporadas) |
| `player_seasons` playoffs | **Basketball-Reference** (`scrape_bbref.py`): totales, avanzadas y por 100 posesiones | — | `playoffs_historical_1947_2026` (derivado de box scores incompletos antes de 1955 y con IDs NBA); nba_api playoffs (solo desde 1997) |
| `team_seasons` regular | Sumitro Team Summaries + Team Totals + Opponent Totals | — | `Team/Opponent Stats Per Game/Per 100` (derivables) |
| `team_seasons` playoffs | Agregado de `team_games` (1947–2026) | — | nba_api `playoffs_teams_*` (solo desde 1997) |
| `playoff_series`, `champions` | Derivado de `games` de playoffs | — | `playoffs_series_1947_2026` y `nba_champions_1947_2026`, a los que les faltaban 5 campeones |
| `award_votes`, `all_league_teams` | Sumitro (hasta 2025) | Basketball-Reference para 2026 | — |
| `player_salaries` | Kaggle loganlauton (1991–2022) | Basketball-Reference (2023–2026) | — |
| `players`, `player_xref` | Sumitro Career Info (ID de BBRef) | Eoin `Players.csv` (ID NBA, país y draft) | Wyatt `player`/`common_player_info`, que son un subconjunto |

**Fuera de Silver de momento:** jugada a jugada (Wyatt 13,6 M filas, Eoin, hoopR). No lo necesita ninguna funcionalidad
del MVP. Se lee directamente de Bronze con DuckDB si hace falta (por ejemplo, para el mapa de tiro).

## 2. Limpieza aplicada

- **Temporada y tipo de partido** salen del ID oficial NBA y no de la fecha. Esto resuelve la burbuja de 2020 y
  excluye la pretemporada, el All-Star y la final de la NBA Cup, que no cuentan en las estadísticas.
- **Nulos**: Sumitro usa `NA`. Nunca se usa `ignore_errors` en DuckDB, porque los scripts antiguos lo usaban y descartaban filas sin avisar.
- **Ceros que significan "no registrado"** en los box scores antiguos: un equipo con 0 tiros intentados (box ausente),
  0 pérdidas, o 0 rebotes ofensivos y defensivos a la vez se marca como nulo.
- **Valores imposibles = no registrados** (equipos y jugadores): si hay más aciertos que intentos, el intento pasa a
  nulo (p. ej. 21 triples de 0 intentados, UTA 1984); si los rebotes ofensivos + defensivos no suman el total, el desglose
  pasa a nulo; si hay más triples que canastas, el desglose de triples pasa a nulo. Los agregados de playoffs solo suman
  una columna si está completa en todos los partidos.
- **Errores de origen corregidos**:
  - **Marcadores**: se usa Wyatt en lugar de Eoin cuando Eoin da un empate o cuando Wyatt y la suma de puntos de los
    jugadores coinciden entre sí y no con Eoin (corroboración independiente). Son 53 partidos. Con esto, las victorias
    reconstruidas desde los partidos cuadran equipo a equipo con los balances oficiales desde 1958.
  - **Victoria, localía y rival** de equipos y jugadores se derivan del partido consolidado, nunca de la fila de origen.
  - **Equipo del jugador**: en 1.997 partidos (sobre todo 2001 y 2022) Eoin no trae el equipo del jugador; se deduce
    de su localía.
  - **Titulares**: la marca solo se conserva si el equipo tiene exactamente 5 titulares en el partido; si no, es nula.
    Solo es fiable desde 2020 (salvo 2022). Para analizar titularidades por temporada, usar `gs` de `fact_player_season`.
  - **Duración del partido**: tiene que ser 48 + 5·prórrogas e igual para los dos equipos. Si el dato de equipo no
    encaja, se usa la suma de minutos de los jugadores y, si tampoco, queda nula.
  - **Participación**: un jugador con 0 minutos (redondeados) pero con un robo, un tapón o una pérdida sí jugó.
  - Filas fantasma con `teamId = 0`.
  - 1 votación de premio sin ID de jugador (Bobby Jones, 6º hombre 1983).
  - Salarios 2021-22 duplicados en el dataset de Kaggle (en jugadores y nóminas).
  - Nombres con codificación rota en la descarga de BBRef (`Ã`, `Ä`): se regeneraron desde la caché en UTF-8.
- **Clasificación para playoffs** (`made_playoffs`, `played_play_in`): se deriva de los partidos jugados. El indicador
  de Sumitro no es fiable (2026 sin actualizar y equipos de play-in marcados como clasificados en 2025).
- **Playoffs de 1954**: la liguilla (dígito de ronda 9 en el ID) se agrupa aparte de las eliminatorias, porque las mismas
  parejas se cruzaron en las dos fases.
- **Jugadores traspasados**: Sumitro usa `TOT` o `2TM`/`3TM`… Se unifica en `TOT` con `is_season_total = true`.
- **Porcentajes** a escala 0–1: las métricas avanzadas de BBRef (USG%, TRB%…) vienen en 0–100.
- **Solo NBA/BAA**: se excluyen 1.638 filas de jugadores de la ABA y los premios de la ABA.
- **1955 Baltimore Bullets**: la franquicia desapareció en noviembre de 1954 y la liga anuló su balance, así que se excluye.

## 3. Cruces entre fuentes

- **Equipos**: abreviatura de BBRef por temporada ↔ ID de franquicia NBA, cruzando por nombre normalizado con alias
  (por ejemplo, "Ft. Wayne Zollner Pistons" = "Fort Wayne Pistons" y "LA Clippers" = "Los Angeles Clippers"). Cubre el 100 % de las temporadas-equipo.
- **Jugadores**: ID de BBRef ↔ ID NBA en tres pasadas, cada una menos estricta que la anterior: nombre + fecha de nacimiento; fecha de nacimiento + apellido;
  nombre + temporada de debut (±1). Solo se aceptan emparejamientos 1 a 1. Ver `silver.player_xref.match_method`.

## 4. Gold

Las tablas, claves y columnas, que son el contrato con ML y la API, están en `docs/contratos_gold.md`.
La cobertura por temporada está en `docs/cobertura_datos.md`.
