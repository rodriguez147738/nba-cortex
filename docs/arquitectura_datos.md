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
| `player_game_absences` (jugador ausente en un partido, 1997+) | Eoin `PlayerStatistics.csv`: filas con `comment` (DNP, DND, NWT…) | Wyatt `inactive_players` (sin motivo) para los pares que Eoin no trae con comentario; filas de Eoin sin comentario ni participación como `dnp`/`unknown` | — |
| `team_standings` (clasificación final, 1947–2026) | Basketball-Reference (`scrape_bbref.py --only standings`) | La temporada en curso hereda conferencia y división de la anterior (no los puestos) | nba_api `regular_season_standings_seeds_1997_2026`: su `PlayoffRank` mezcla criterios (2021 incluye el play-in) |
| `player_game_evidence` (¿jugó unos segundos?, 1997+) | Wyatt `play_by_play.csv` (por ID NBA) | hoopR `player_box` (`did_not_play`, cruce por fecha, lado y nombre) | — |
| `lineup_stints` (tramo de partido con los mismos diez jugadores, 1997+) | Eoin `PlayByPlay.parquet`; stats.nba.com (`nba_api_games/play_by_play.parquet`, `download_nba_pbp.py`) en los once partidos de 2019-20 incompletos en Eoin (T-47) | Wyatt `play_by_play.csv` (mismo número de jugada): quién entra en las sustituciones del formato antiguo, asistente, ladrón y taponador; sin Wyatt, el nombre de la descripción buscado en la plantilla del partido. El box score (`player_games`, `team_games`) completa titulares silenciosos y valida minutos, +/- y posesiones. La rotación y las posesiones oficiales de stats.nba.com (`nba_api_games/`, `download_nba_rotations.py`): sus quintetos y su reparto de los puntos que caen en un cambio, en playoffs y play-in y en los partidos de temporada regular en los que el jugada a jugada no pasa las dos validaciones; su +/- y sus posesiones, como referencia de las validaciones de todos los partidos que los tienen | Wyatt como fuente principal (le falta ~1 de cada 10 partidos y la regular de 2013); hoopR (IDs de ESPN) |
| `award_votes`, `all_league_teams` | Sumitro (hasta 2025) | Basketball-Reference para 2026 | — |
| `finals_mvp` (MVP de las Finales, 1969–2026) | Basketball-Reference `/awards/finals_mvp.html` (`scrape_bbref.py --only finals_mvp`); se comprueba que su equipo jugó la final (`champions`) | — | — |
| `player_salaries` | Kaggle loganlauton (1991–2022) | Basketball-Reference (2023–2026) | — |
| `players`, `player_xref` | Sumitro Career Info (ID de BBRef) | Eoin `Players.csv` (ID NBA, país y draft) | Wyatt `player`/`common_player_info`, que son un subconjunto |

**El jugada a jugada en Silver:** solo como quintetos en pista (`lineup_stints`, T-38, base del RAPM de T-39). Las
jugadas sueltas no se copian a Silver (19 M filas en Eoin, 13,6 M en Wyatt): si hacen falta (por ejemplo, para el mapa
de tiro), se leen directamente de Bronze con DuckDB.

## 2. Limpieza aplicada

- **Temporada y tipo de partido** salen del ID oficial NBA y no de la fecha. Esto resuelve la burbuja de 2020 y
  excluye la pretemporada, el All-Star y la final de la NBA Cup, que no cuentan en las estadísticas.
- **Nulos**: Sumitro usa `NA`. Nunca se usa `ignore_errors` en DuckDB, porque los scripts antiguos lo usaban y descartaban filas sin avisar.
- **Ceros que significan "no registrado"** en los box scores antiguos: un equipo con 0 tiros intentados (box ausente),
  0 pérdidas, o 0 rebotes ofensivos y defensivos a la vez se marca como nulo. También sin un solo rebote, asistencia o
  falta y, antes de 1984, sin robos o sin tapones (314 equipos a 0 robos en 1982 y 1983; después, seis por
  temporada como mucho): si el 0 era real, lo repone el relleno con sus jugadores (ver abajo).
- **Valores imposibles = no registrados** (equipos y jugadores). Antes de anular, se intenta saber qué dato falla:
  - Equipos: se comparan con la suma de sus jugadores. Si los jugadores corroboran el desglose de rebotes, se recalcula
    el total; 0 triples intentados con intentos en sus jugadores (1982-85) = intento no registrado (los anotados se
    conservan: cuadran con el marcador y con sus jugadores). Ningún otro valor se toma aquí de los jugadores: lo que
    no cuadra pasa a nulo y solo lo completa, comprobado y marcado, el relleno con sus jugadores (ver abajo).
  - Más aciertos que intentos (21 triples de 0 intentados, UTA 1984): el intento pasa a nulo. Más triples que canastas,
    más canastas de 2 que intentos de 2 o más triples intentados que tiros de campo intentados: el desglose de tiro
    pasa a nulo.
  - Puntos ≠ 2·FG + 3P + FT: las canastas pasan a nulo (los puntos cuadran con el marcador). En los equipos, antes de
    las reglas anteriores, para que una canasta errónea no anule también su intento; antes de 1980 el 0 de triples se
    conserva.
  - Rebotes 0 + 0 con total conocido: desglose no registrado. Total menor que el desglose (jugadores): el total es
    seguro erróneo, y se distingue
    - anomalía sistemática: una columna a 0 en todos los partidos de la temporada del jugador (≥ 5) = no registrada
      en toda la temporada (O'Bannon 1996: defensivos y total; sus ofensivos se conservan);
    - fila aislada: sin corroboración, los tres valores de rebote pasan a nulo (3 ofensivos, 0 defensivos y 0 en
      total). También la fila que, tras anular la columna sistemática, sigue siendo imposible
      (un componente mayor que el total).
  - Un componente de rebote conocido nunca supera al total, aunque el otro sea nulo (`orb ≤ trb`, `drb ≤ trb`).
  - Los agregados de playoffs solo suman una columna si está completa en todos los partidos, por separado para el
    equipo y para su rival (un partido dudoso de IND no borra las estadísticas completas de ATL).
  - **Totales de equipo en playoffs con BBRef**: los huecos de la suma de partidos (box incompletos, 1947-1984) se
    rellenan con la suma de los totales de jugador de BBRef. Cada grupo (tiro, rebotes) se toma entero de una sola
    fuente y solo si cuadra con el marcador oficial; si no, queda nulo. Robos y tapones salen siempre de BBRef (en
    1974-2026 coinciden equipo a equipo). Las pérdidas no se rellenan: el total de equipo incluye pérdidas no
    atribuidas a ningún jugador. Un total de partido completado con sus jugadores (ver abajo) cuenta aquí como hueco,
    para que mande BBRef y no se sume a un partido en que la fuente no coincide con sus jugadores.
  - **Ceros de equipo que sus jugadores contradicen** (robos y tapones de 1982-85; 201 partidos con 0 rebotes, 293
    con 0 asistencias y 75 con 0 faltas en 1950-1985): no se registraron y pasan a nulo. Se comparan con los jugadores
    tal como salen en el partido (ver abajo, `game_player_sums`), no con los que deja la corrección con la temporada
    completa: si no, un partido posterior podía conservar un 0 de intentos que deshacía los anotados completados
    (revisión de Codex). Si el 0 es de triples, los
    tiros de campo y libres del equipo tampoco son fiables (SAS 1983: 39 + 0 + 27 cuadra con los 105 puntos, pero sus
    jugadores meten 38 + 2 triples + 27) y también pasan a nulo. Los robos y tapones no se toman sin más de sus
    jugadores: sus box de 1982-85 también tienen robos sin registrar (PHI 1982 suma 271 de los 856 de BBRef).
  - **Totales de equipo por partido que la fuente no trae o que sus jugadores contradicen** (box ausente en unos
    17.000 partidos antiguos, 34.000 filas de equipo; triples intentados o desglose de rebotes sin registrar; los ceros
    del punto anterior) se completan con la suma de sus jugadores (`silver.player_games`) y la columna
    `filled_from_players` dice cuáles. Antes lo hacía la web al vuelo; ahora, sin inventar nada:
    - solo con el box de jugadores completo: sus puntos suman el marcador y todos tienen el dato;
    - los anotados (tiros de campo, triples y libres), si 2·TC + 3P + TL de los jugadores da el marcador;
    - el resto (intentos, rebotes, asistencias, robos, tapones y faltas), solo si la suma de todos los partidos de ese
      equipo y temporada es exactamente la de los totales de temporada de BBRef de sus jugadores. Los box de jugador
      antiguos también tienen ceros no registrados y su suma se quedaría corta: MNL 1958 suma el 23 % de sus rebotes
      y BOS 1975, el 27 % de sus robos. Por eso se completan muchas menos columnas que tiros anotados;
    - nunca las pérdidas (el total de equipo incluye las de equipo: en BBRef, de 20 a 37 por temporada más que la
      suma de sus jugadores), ni los rebotes antes de 1968-69 (hasta entonces el total incluye los rebotes de equipo),
      ni nada antes de su primera temporada registrada. Los triples antes de 1979-80 tampoco: donde la fuente no trae
      el box siguen nulos (no se inventa la columna), aunque las comprobaciones de tiro los cuentan como 0;
    - lo que trae la fuente no se toca, y si lo completado incumple una invariante con ella (más triples que
      intentos, rebotes que no suman el total) se deshace el relleno de ese grupo. Primero los anotados y después el
      resto: una contradicción del resto no deshace los anotados;
    - los anotados (y todos los ceros contradichos) se comprueban con los jugadores tal como salen en el partido, antes
      de `drop_contradicted_by_bbref`, que decide con la temporada completa qué jugadores cuentan (`game_player_sums`).
      Solo cuentan las filas con algo registrado en el box: sin la evidencia de participación de los que no registran
      nada (hoopR mira la temporada; esas filas no suman nada, pero un dato nulo dejaba incompleta la suma).
      CLE 1976, con Elmore Smith en dos equipos el mismo día, no cuadra con el marcador y no se completa; CIN 1961, al
      que la temporada le quita una fila de 0 puntos, sí. El resto de columnas se completa con `silver.player_games`,
      que es lo que cuadra con los totales de temporada de BBRef;
    - **para el ML**: los anotados completados y todo lo que no se completa (lo que trae la fuente, los nulos y los
      ceros anulados) dependen solo de su partido. Las demás columnas completadas (`SEASON_CHECKED` en
      `src/silver/games.py`) dependen de la temporada completa: un modelo que predice antes de que acabe la temporada
      (o los playoffs) no debe usar esos valores completados (`list_contains(filled_from_players, '<col>')`).
  - **Estadísticas que aún no se contaban** (box scores partido a partido): las fuentes las guardan como 0, así que
    antes de su primera temporada registrada en estas fuentes son nulas (los cortes son de disponibilidad en los box
    scores de Eoin y Wyatt, no de la historia oficial: la BAA ya contaba asistencias en 1946-47): asistencias antes de 1948, rebotes antes de 1951; rebotes
    ofensivos y defensivos, robos y tapones antes de 1974; pérdidas antes de 1978 y +/- antes de 1997
    (`FIRST_RECORDED_SEASON` en `src/silver/games.py`, vigilado por el contrato de Silver). Los triples anteriores a
    1980 siguen a 0: no existía la línea de tres.
  - **Minutos de jugador no registrados**: si todos los jugadores de un equipo tienen 0 minutos en un partido (Baylor,
    64 puntos en 1960) y, antes de 1997, cualquier 0 suelto (Jerry West, 49 puntos en 1965), los minutos son nulos; el
    resto de su línea estadística se conserva. Desde 1997 un 0 son unos segundos en pista. Los que se pueden demostrar se
    recuperan (`recover_minutes`): los del equipo menos los de sus compañeros, solo si así los partidos del jugador suman
    justo sus minutos oficiales (87 líneas; George Johnson, 60 partidos de 1985).
  - **Ceros de jugador no registrados** (`null_unrecorded_zeros` en `src/silver/box_scores.py`): antes de 1984, si todos
    los jugadores de un equipo están a 0 en un partido en tiros intentados, rebotes (y su desglose), asistencias, robos,
    tapones, pérdidas o faltas, esa columna es nula (Mikan, 0 rebotes en tres partidos de 1951). Se conserva si los
    partidos del equipo suman al menos su total oficial de la temporada, o los del propio jugador, justo el suyo: entonces
    no falta nada y el 0 es real (Tiny Archibald, 0 tapones en los playoffs de 1981). Si falta algo, no se sabe en cuál
    de los partidos a 0: algún nulo, sobre todo en tapones, puede ser un 0 real. Un equipo entero a 0
    desde 1984 es real (Indiana, 0 robos en un partido de los playoffs de 1995). Lo que no se detecta: el dato apuntado
    solo a algún jugador del equipo, con los demás a 0 (rebotes de Detroit en 1958).
  - **Líneas a medias** (`null_zeros_in_incomplete_lines`): antes de 1997, si a un jugador le faltan los minutos y a sus
    compañeros no, sus 0 solo se creen si sus partidos suman justo su total oficial, si los jugadores ya suman el total del
    equipo en ese partido o, en triples intentados, si todos sus tiros fueron canastas de dos; si no, son nulos. Casi todas
    son de 1985 (Eddie Johnson, en Kansas City: 0 robos en 80 partidos).
  - **Más de 8 faltas** (el récord) son otro dato en la columna de faltas: nulas.
- **Errores de origen corregidos**:
  - **Marcadores**: se usa Wyatt en lugar de Eoin cuando Eoin da un empate o cuando Wyatt y la suma de puntos de los
    jugadores coinciden entre sí y no con Eoin (corroboración independiente). Son 53 partidos. Con esto, las victorias
    reconstruidas desde los partidos cuadran equipo a equipo con los balances oficiales desde 1958. Otros 9, anteriores a
    1997, no se arreglan así (Wyatt no los tiene o repite el error) y se corrigen con
    `data/reference/game_score_corrections.csv`: las canastas del equipo, la suma de sus jugadores y sus totales de
    temporada dicen otra cosa (los dos Lakers-Celtics de enero de 1964 tenían cada uno el marcador del otro). Ninguno
    cambia el ganador, y en `fact_game.source` salen como `eoin+reference_fix`.
  - **Líneas de jugador copiadas** (284): hasta 1984 la fuente copia la línea de un jugador en un compañero que
    no jugó: los 32 puntos de Magic Johnson, también en Clay Johnson. Se quitan las que delatan dos cuentas a la vez: el
    equipo suma justo esos puntos más que el marcador, y al jugador le sobran esos puntos, canastas y tiros libres sobre
    sus totales oficiales de la temporada (`drop_copied_lines` en `src/silver/box_scores.py`).
  - **Errores sueltos** (`data/reference/box_score_corrections.csv`, con el motivo de cada uno): 56 partidos apuntados a un
    compañero (29 de Ozell Jones, a Edgar Jones, en 1985), 5 al equipo rival, 23 de jugadores que no jugaron, marcas y
    columnas falsas, que pasan a nulo (Walt Bellamy, 38 tiros libres intentados; los puntos copiados en la columna de
    faltas), y 88 líneas con el valor que se demuestra con otras cuentas: las canastas y los tiros libres que la fuente
    da a todo el equipo en ese partido, y casi siempre los totales oficiales del jugador en la temporada (los 27 puntos
    de Sam Jones, apuntados a K.C. Jones en 1963; los 32 de Terry Dischinger, que salían como 23). A 23 jugadores les
    queda en la temporada otra diferencia, de otra fecha, y su motivo lo dice. En el Warriors-Celtics del 14 de enero
    de 1961, cuatro jugadores llevaban la línea del día anterior: se les quita. Los desempates de 1950, 1956 y 1957 siguen
    como temporada regular, aunque los totales oficiales no los cuentan.
  - **Líneas que faltan** (`data/reference/box_score_missing_lines.csv`): 178 de 35 jugadores, de 1985 a 1994, que la
    fuente no trae (Isaac Austin, entero en Utah y en Philadelphia) o trae a cero. Cada una es el total de su equipo menos
    lo de sus compañeros, y solo está si es justo lo que le falta al jugador en sus totales oficiales; las columnas en las
    que no cuadra quedan nulas. Si del equipo solo constan los puntos y los tiros, el resto sale de los totales oficiales.
  - **Resultado**: los jugadores de cada equipo suman los puntos del marcador en todos los equipos-partido con box de
    jugadores (143.512) menos 42, 38 de ellos de antes de 1965 (antes de T-54 eran 524). Lo vigila `tests/test_gold_data.py`; los que
    quedan, en los pendientes de `docs/TAREAS.md`. De antes de 1955 faltan además 3.542 equipos-partido sin box de jugadores.
  - **Victoria, localía y rival** de equipos y jugadores se derivan del partido consolidado, nunca de la fila de origen.
  - **Equipo del jugador**: en 1.997 partidos (sobre todo 2001 y 2022) Eoin no trae el equipo del jugador; se deduce
    de su localía.
  - **Titulares**: la marca solo se conserva si el equipo tiene exactamente 5 titulares en el partido; si no, es nula.
    Las temporadas con cobertura completa salen en `docs/cobertura_datos.md`. Para titularidades por temporada, usar
    `gs` de `fact_player_season` (completo desde 1982).
  - **Duración del partido**: tiene que ser 48 + 5·prórrogas e igual para los dos equipos. Si el dato de equipo no
    encaja, se usa la suma de minutos de los jugadores y, si tampoco, queda nula.
  - **Participación**: un jugador con 0 minutos (redondeados) pero con cualquier estadística o un +/- distinto de 0
    sí jugó (Prosper, playoffs 2024: 53 s en pista). Desde 1997, para las filas sin nada registrado se cruzan tres
    señales (`silver.player_game_evidence`, `src/silver/participation.py`); son unas 2.600 actuaciones de unos
    segundos, como las de Lakers–Grizzlies 0042200151:
    - **Jugada a jugada de Wyatt** (por ID NBA), solo eventos **de pista**: las técnicas, tiempos muertos y expulsiones
      no cuentan, porque se pitan también al banquillo. Manda sobre las demás, salvo ante un DNP explícito que hoopR
      confirma (sustituciones anuladas de 1997-98: Shane Heal).
    - **hoopR (ESPN)**, en tres estados: jugó (minutos conocidos), no jugó (`did_not_play`, o no sale en un box score
      que deja fuera a los inactivos: todos los años salvo 2006-2012) o no dice nada (sin marca de DNP y sin minutos,
      como en 2006-2012 a quien jugó menos de 30 s; o un jugador que jugó esa temporada pero cuyo nombre ESPN escribe
      distinto, como "Luigi Datome"). Quien no jugó ningún partido en la temporada y no sale en ESPN no jugó (Kyrie
      Irving, Haliburton 2026). El partido se identifica por fecha, lado y marcador, y el jugador por nombre
      normalizado, con una tabla de equivalencias verificadas (`NAME_ALIASES`: "KJ Martin", "Isaac Austin").
    - **0 minutos en Eoin** frente a minutos vacíos: hasta 2023 separa sin excepción a quien pisó la pista (Eddie
      House, 2 s en 0040700306) de quien no. Solo decide si hoopR no dice nada: en 2026 Eoin pone 0 minutos a 128
      jugadores que no jugaron.
  - **Cuadre con Basketball-Reference**: los partidos por jugador y temporada coinciden con los de BBRef en 1997-2026,
    comparando en las dos direcciones, salvo en 11 temporadas de jugador de unas 20.600, con un partido de más cada
    una: el jugada a jugada y los 0 minutos de Eoin dicen que jugó y hoopR y BBRef que no. Desde T-05 todos los
    jugadores de temporadas cerradas tienen cruce NBA-BBRef. Si BBRef no tiene al jugador en el equipo de la fila pero sí en el
    rival, la fila se pasa al rival (3 en toda la historia: Marciulionis, DEN en 1997; Mikan 1951; Garmaker 1960).
    Antes de 1997 Eoin confunde a veces a dos jugadores con el mismo ID: se quitan los partidos en un equipo en el que
    BBRef no tiene al jugador esa temporada (73 del "Greg Smith" de HOU en 1974) y, si sale con dos equipos el mismo
    día, la fila del equipo que tiene partidos de más (`drop_contradicted_by_bbref` en `src/silver/games.py`). Quedan
    90 actuaciones de más en 73 temporadas de jugador y
    faltan muchas de los años 40 y 50, que la fuente no tiene. Dos equipos el mismo día, solo Shawn Marion: Hawks–Heat
    del 19-12-2007, cuyo final se repitió en marzo de 2008 con Marion ya en MIA (real).
  - Filas fantasma con `teamId = 0`.
  - 1 votación de premio sin ID de jugador (Bobby Jones, 6º hombre 1983).
  - Salarios 2021-22 duplicados en el dataset de Kaggle (en jugadores y nóminas).
  - Nombres con codificación rota en la descarga de BBRef (`Ã`, `Ä`): se regeneraron desde la caché en UTF-8.
- **Clasificación para playoffs** (`made_playoffs`, `played_play_in`): se deriva de los partidos jugados. El indicador
  de Sumitro no es fiable (2026 sin actualizar y equipos de play-in marcados como clasificados en 2025).
  En la temporada en curso (`season_complete = false`) la clasificación y el resultado de playoffs
  (`playoff_series_won`, `reached_finals`, `champion`) son nulos, no 0/false: serían etiquetas falsas para ML.
- **Protección de Bronze al re-descargar** (`scrape_bbref.py --force`): un CSV solo se sustituye si el nuevo no pierde
  columnas, filas, grupos (equipo, premio) ni claves de negocio (equipo + jugador), no añade filas repetidas de una clave
  existente y no tiene menos valores conocidos en ningún grupo ni en ningún jugador (una pérdida no se compensa con un
  dato nuevo de un compañero). "Conocido" se mide con las mismas funciones que usa Silver (`src/common/numbers.py`):
  celdas vacías, espacios o `--` son ausencias, y `82%` o `8 2` no son números. Siempre, también en la primera
  escritura, se rechazan las filas idénticas repetidas y las claves que Silver exige únicas: en playoffs, un
  `player_id` por temporada (no hay traspasos en playoffs); en premios, premio + jugador.
- **Temporada en curso en la OBT de jugadores**: `season_complete` está en la tabla y los premios (`mvp`, `dpoy`, `roy`,
  `all_star`) son nulos hasta que acabe. Para entrenar: `season_complete AND qualified_500_min`.
- **Playoffs de 1954**: la liguilla (dígito de ronda 9 en el ID) se agrupa aparte de las eliminatorias, porque las mismas
  parejas se cruzaron en las dos fases.
- **Ausencias** (`silver.player_game_absences`): el comentario de Eoin se separa en estado (`dnp` no jugó, `dnd` no se
  vistió, `nwt` no estaba con el equipo, `dnt` no viajó, `inactive`), categoría (`injury_illness`, `coach_decision`,
  `rest`, `personal`, `suspension`, `not_with_team`, `other`) y motivo libre. Las reglas están en `classify()`
  (`src/silver/absences.py`) y dejan menos del 1 % en `other`. La lesión va antes que el descanso ("Rest - Sore Lower
  Back" es lesión; "Rest (back-to-back)" es descanso). Sin motivo, la categoría es `unknown`. Un jugador que tiene
  línea estadística en el partido nunca figura como ausente. Uso: saber quién faltó en cada serie (Chris Paul, final
  del Oeste de 2018) para la simulación y el *what-if*.
  - **Filas sin comentario** (2001 y 2021-22 enteras; pocas el resto): solo son ausencia (`dnp`, `unknown`) si se
    confirma que no jugó: no aparece en pista en el jugada a jugada de Wyatt o, sin él, hoopR dice que no jugó. Si
    Eoin no trae el equipo, se deduce de la localía.
  - **Controles de equipo**: una ausencia solo se descarta ante una contradicción comprobada, nunca por no haber
    jugado con ese equipo (se conservan los novatos lesionados todo el año, como Embiid 2015 o Holmgren 2023; los
    fichajes que solo juegan playoffs, como Shaquille Harrison con LAL en 2023; y los traspasados lesionados, como
    Fultz con ORL en 2019). Contradicciones: jugó ese mismo día con otro equipo; esa temporada jugó con **un mismo**
    equipo distinto antes y después de la fecha y nunca con este (Joe Smith, MIL en los playoffs de 2003; con equipos
    distintos antes y después es un paso intermedio real: Westbrook, LAL → UTA → LAC en 2023); la temporada termina el
    año de su draft o antes y no había jugado nunca (T.J. Ford y Planinic; con partidos jugados, el año de draft de
    origen está mal: Randell Jackson 1999); o el partido trae en origen la plantilla de otra temporada
    (`SHIFTED_ROSTER_GAMES`: 0040200111, de 2003, con Mourning, Damon Jones y Santiago, que llegaron en 2003-04).
  - **Cobertura desigual** (ausencias por partido de temporada regular): unas 3,5-4 en 1997-2005, 2013 y 2024-2026
    (comentarios de Eoin) y 8-12 en 2006-2023 (con la lista oficial de inactivos de Wyatt, que casi no cubre 2013 y
    trae unas pocas filas antes de 2006). Para un "con y sin" de un jugador, comparar dentro de la misma temporada.
- **Quintetos en pista** (`silver.lineup_stints`, 1997+, T-38): un tramo por cada trozo de partido con los mismos diez
  jugadores, con sus puntos y posesiones. Las reglas están en el docstring de `src/silver/lineups.py`; las que importan
  al usarlo:
  - **Marcador**: la suma de lo que vale cada jugada anotada (1, 2 o 3), si da el resultado final de los dos equipos,
    como en 38.014 de los 38.021 partidos de 1997-2026 con jugada a jugada. En los otros 7 faltan jugadas en origen (6
    no se reconstruyen porque su marcador tampoco cuadra; en `0020900216` falta un punto) y se usa el máximo hasta cada
    jugada del marcador que traen las jugadas anotadas; las otras filas (inicio y fin de periodo, cambios, revisiones)
    traen a veces un marcador atrasado. En el formato antiguo, un tiro libre está anotado si su descripción trae los
    puntos («(8 PTS)»): un centenar de fallados no trae ni eso ni «MISS». Hasta T-44 se usaba siempre ese máximo, pero
    el marcador de origen trae a veces un valor suelto equivocado (en `0021700026`, un tiro libre lo pasa de 85 a 91 y
    la canasta siguiente dice 87) o filas en otro orden, y esos puntos iban a otro tramo: cambian de jugada en 205
    partidos, 163 de ellos de la temporada regular de 2017-18, y 26 más pasan las dos validaciones.
  - **Tiros libres**: cuentan para el tramo en el que se cometió la falta, aunque haya cambios antes de lanzarlos, y la
    posesión de la tanda también (aunque el último se falle y la cierre el rebote del rival, o la cierre una violación
    de carril del equipo que lanza, anotada como pérdida, con o sin un rebote de equipo en medio; no la pérdida por cinco segundos al sacar, que ya es otra jugada). Es el criterio del
    +/- oficial: con él cuadra el +/- de ≥98 % de los jugadores de cada temporada; dándolos a quien está en pista al
    lanzarlos, solo el de 33-42 %.
  - **Posesiones** contadas en el jugada a jugada (no estimadas): el *and-one* es una sola, aunque haya un técnico
    fallado en medio; el rebote solo cierra justo después de un fallo vivo (no tras otro rebote, una canasta o un
    técnico fallado), y una violación de posesión anotada como rebote de equipo y pérdida cierra una sola. El rebote de
    equipo tras fallar un tiro libre que no es el último ("1 de 2") es bola muerta y no cuenta. Con la numeración de los
    tiros libres contradictoria en origen (violación de carril, "1 de 2", "2 de 2" y otro "1 de 2"), la tanda acaba en
    el último tiro libre de la parada. Si ningún tiro libre de la tanda es el último ("1 de 2" dos veces, o falta el
    último tras una violación de carril sin pérdida o una doble violación con salto), la cierra su último tiro libre
    solo si la siguiente jugada es del rival y la posesión del equipo no estaba ya cerrada (el adicional de una canasta,
    mal numerado). La violación de carril o la interferencia del equipo que lanza, anotada como pérdida (antes o después
    de sus tiros libres, o entre la canasta y el adicional), cierra la tanda solo si nada más la cierra (si se anota el
    último tiro libre, o se falla y el rival coge el rebote, o anula el adicional de una canasta, es el mismo final) y
    la tanda no sigue (si se falla el último tiro libre, el mismo equipo coge el rebote ofensivo y vuelve a jugar él, el
    ataque continúa). Un fallo (tiro de campo o último tiro libre) al que sigue una jugada del rival sin rebote en
    medio, porque falta en origen o viene desordenado, también cierra la posesión: son 139 en 131 partidos, y en 27 de
    los 28 casos con posesiones oficiales el recuento se acerca a ellas.
  - **Límite conocido de 2026-27** (temporada en curso, que no se usa en los modelos): el tiro libre del formato
    moderno a menudo no trae el descriptor de su falta (técnica de tres segundos defensivos o *flopping*, falta táctica
    en transición o lejos del balón) y cuenta como normal: unas 58 posesiones de más en 49 partidos validados.
  - **Tiros libres que conservan la posesión** (no cierran ninguna, como los técnicos): flagrante, falta táctica en
    transición y *clear path* marcado en el propio tiro libre, siempre; falta lejos del balón, de saque y *clear path*
    del formato antiguo sin marcar en el tiro libre, solo con un tiro libre. Con dos son faltas normales en bonus:
    medido en el jugada a jugada, el siguiente ataque es del mismo equipo en el 75-91 % de las tandas de uno y en el
    9-14 % de las de dos. El puñetazo (1 tiro libre y posesión en su época) va con estas últimas por la regla: solo
    hay 2 tandas medidas.
  - **Charlotte 1997-2002**: sus jugadas de equipo (rebotes, pérdidas y faltas de equipo) traen en Bronze el ID antiguo
    de la franquicia, 1610612740 (hoy New Orleans), y `silver.games` usa el 1610612766. Se traducen; es el único caso
    en todo Bronze. Sin traducirlas, Charlotte sumaba ~1,5 posesiones de más por partido.
  - **Rotación oficial**: `src/ingestion/download_nba_rotations.py` descarga de stats.nba.com (nba_api), para cada
    partido de playoffs y play-in y para los de temporada regular que no validan sin ella (T-44), su rotación
    (`GameRotation`: cada entrada y salida de cada jugador, en décimas de segundo, con su +/- en ese rato) y sus
    posesiones oficiales (`BoxScoreAdvancedV3`; la V2 ya no devuelve datos) a Bronze `nba_api_games/` (unas 2 horas los
    de playoffs y play-in y una los de temporada regular; se puede cortar y retomar; solo se guardan respuestas
    completas, del partido pedido y con sus dos equipos). Si la rotación es coherente (cinco jugadores distintos por
    equipo en todo momento, de principio a fin, sin tiempos invertidos ni un jugador en dos ratos a la vez o en los dos
    equipos), se hace una segunda versión del partido con los quintetos de la rotación y no de las sustituciones del
    jugada a jugada, que siguen dando los cortes de los tramos, los puntos y las posesiones, y se queda la que mejor
    valida (si empatan, la de la rotación). Así se recuperan los partidos con un cambio que no se puede resolver, sin
    perder los pocos en los que la rotación tiene un error y el jugada a jugada cuadra. Los tramos sin duración entre
    tandas de cambios del mismo instante, que la rotación da todas a la vez, salen de los cambios del jugada a jugada,
    tanda a tanda, desde el quinteto oficial de justo antes hasta el de justo después (al empezar un periodo, hacia
    atrás desde el de después): así se conserva el jugador que entra, pierde el balón y sale con el reloj parado, que en
    la ronda 9 de la revisión se perdía en 24 partidos de playoffs y play-in. Si esos cambios no llevan de un quinteto
    al otro, solo cuentan los que la rotación confirma (un rato de 0 s prueba que alguien entró y salió en ese
    instante). **Límite conocido**: si al jugada a jugada le falta además la entrada de quien juega en ese tramo (sale
    A, B pierde el balón, sale B y vuelve A, sin la fila de la entrada de B), ni así salen cinco y el tramo toma el
    quinteto de después de los cambios, sin B: su jugada va a un quinteto sin él y la validación no lo ve (son 0 minutos
    y no se mira quién aparece en el instante de un cambio). Solo se ha reproducido con un caso inventado: las 33
    pérdidas de playoffs y play-in entre dos tandas de cambios del mismo instante están en un quinteto con su autor
    (ronda 10). Los puntos que caen en el instante de un cambio van al tramo con el que el +/- de cada jugador en cada
    rato se acerca más al oficial (con los ratos seguidos de un mismo jugador unidos, para no contarlo dos veces en un
    tramo de 0 s). Si falta un cambio en el jugada a jugada, el tramo no se corta ahí y los minutos no cuadran con
    ningún quinteto (en `0042200116`, Derrick White sale a los 339 s y no hay ningún cambio anotado hasta los 370 s):
    una tercera versión corta también en los cambios oficiales sin ninguna tanda del jugada a jugada a 1 s o menos (no
    antes de la primera jugada del periodo: no hay nada que separar), y solo se usa si valida mejor que las otras dos.
    Recupera 4 partidos de los playoffs de 2022-23, con los minutos y el +/- de cada jugador iguales a los del box score
    y a los de la rotación; ningún otro cambia. En unos pocos partidos (6 de playoffs y play-in) la rotación no es
    coherente (de 3 a 12 jugadores en pista, ratos solapados o tiempos invertidos): ahí mandan las sustituciones del
    jugada a jugada. De los 154.242 ratos de playoffs y play-in, 356 duran 0 s (22 con +/-, que cuenta en la suma del
    +/- oficial) y 59 tienen los tiempos invertidos (todos en 3 de esos partidos). Con los 3 partidos de prueba (1997,
    2001 y 2023), los minutos de nuestros tramos y de la rotación coinciden al segundo. **Sin la descarga de playoffs y
    play-in (la rotación o las posesiones), el pipeline falla** en lugar de volver en silencio a la versión sin rotación
    (que dejaba 95 partidos de playoffs y play-in sin las dos validaciones: 91 reconstruidos y 4 que no se podían
    reconstruir), y avisa si a algún partido de playoffs o play-in de una temporada acabada le falta, o le falta uno de
    sus dos equipos; un test de datos lo comprueba también.
  - **Rotación oficial en temporada regular (T-44)**: solo se prueba en los partidos en los que el jugada a jugada no
    pasa las dos validaciones (`only_failing`), y se piden con `--games failing`, que los lee del Silver actual: tras
    una primera construcción sin ellos, se descargan y se vuelve a ejecutar el pipeline. En los demás no hace falta: de
    4.020 partidos ya validados y descargados (3.128 de 2000-01 a 2002-03 y 892 repartidos por las demás temporadas),
    4.006 tienen una rotación coherente, que da exactamente los mismos tramos en 4.005; en el otro (`0022200685`) solo
    cambian 7 s. De los 1.045 que fallaban se recuperan 869: 844 con los datos oficiales y 25 más con el marcador sumado
    (ver arriba); ningún partido que ya validaba deja de hacerlo. 389 fallaban solo por posesiones, y en todos la
    estimación del box score se aleja de las oficiales más que nuestro recuento (hasta un 14,5 %, frente a un 4,8 %).
    Los 176 que seguían fallando (167 desde T-47): 22 sin reconstruir (13 desde T-47); 78 por el +/- (en 44, no cuadran solo dos jugadores que cambian en
    el mismo instante en que hay puntos, casi siempre tiros libres, y a la vez cambian otros que sí cuadran: ningún
    reparto de esos puntos entre nuestros tramos los cuadra a todos); 32 por minutos (en 15 también el +/-, todos con
    una rotación incoherente); 24 por alguien que aparece en una jugada sin estar en pista; 17 por un jugador que sigue
    en pista después de su expulsión, y 3 por otras causas. Cuatro partidos no tienen posesiones oficiales (como
    `0020300778`) y se quedan con la estimación del box score.
  - **Validación por partido**, sin descartar nada. `game_validated`: minutos ±1 y +/- exacto de cada jugador frente al
    box score (en los partidos con rotación oficial vale también que todos cuadren con la suma de su +/- oficial: la NBA
    no siempre reparte igual en los dos los puntos que caen en un cambio, y cada uno tiene a veces algún error suelto,
    como un jugador con +6 en la rotación y +3 en el box score y en el jugada a jugada), en la versión de la rotación
    ningún cambio oficial a mitad de un tramo (en la del jugada a jugada no se mira: 2 partidos validados tienen un
    cambio 0,7 y 3 s desplazado respecto al oficial), nadie aparece en una jugada (autor, asistente, taponador, ladrón o
    quien recibe la falta) sin estar en pista, salvo en el instante de un cambio, y nadie sigue en pista después de su
    expulsión (a veces falta el cambio que lo saca, también en la rotación oficial; los minutos y el +/- pueden cuadrar
    igual). `possessions_validated`: las posesiones de cada equipo, como mucho un 8 % lejos de las oficiales (las
    nuestras quedan ~1 % por debajo) o, si no las hay, de la estimación del box score, y la diferencia entre los totales
    de los dos equipos en el partido, no mayor que el número de periodos jugados (no se mira cada periodo por separado).
    Para el RAPM, filtrar por las dos; para comparar series de playoffs, no (ver «Comparar series de playoffs»).
  - **Partidos que faltan** (16 de 38.378 en 1997-2027, 0,04 %, todos de temporada regular): 2 sin jugada a jugada; 6
    con un marcador final que no cuadra con el del partido (marcadores erróneos o puntos que faltan en origen), y 8 con
    un cambio que no se puede resolver (quinteto imposible), 3 de ellos de 2026-27. Hasta T-47 faltaban 11 más, todos
    de 2019-20 e incompletos en Eoin: nueve cortados a medias (`0021900821`, `0021900877` a `0021900883` y el quinto de
    la final del Este, `0041900305`, que acababa a falta de 4:45), `0021900094`, con 73 cambios en lugar de 60, y el
    play-in `0051900111`, que no está. stats.nba.com los tiene bien (`download_nba_pbp.py`, PlayByPlayV3) y los once
    pasan las dos validaciones, también sin la rotación oficial. De los que tienen un cambio sin resolver,
    la rotación oficial recupera los 4 de playoffs (entre ellos, un partido de las Finales de 1997 y el quinto de las de
    2016) y 64 de la temporada regular (52 pasan además las dos validaciones).
  - **Validación medida** (1997-2027): `game_validated` 99,5 % y `possessions_validated` 99,99 %; las dos a la vez,
    99,5 % (temporada regular, 99,5 %; playoffs, 99,7 %: fallan 8 de 2.440; play-in, 36 de 37). En las temporadas
    regulares acabadas, de todos los partidos y no solo de los reconstruidos, 35.379 de 35.546 (99,5 %); antes de T-44
    eran 34.501 (97,1 %). De los 9 de playoffs y play-in que fallan, 3 son por un jugador que sigue en pista después de
    su expulsión (a veces también en la rotación oficial), como 17 de la temporada regular: en 4 de esos 20 partidos
    sigue menos de 1,5 s, quizá un desfase del reloj, y en el resto, de 2 s a casi 2 minutos. Peor temporada regular
    acabada, 1996-97: el 95,7 % de sus partidos (antes, 2022-23, con el 92,4 %). En la ronda 8 de la revisión, sin la
    rotación oficial, fallaban 91 de los 2.471 partidos de playoffs y play-in reconstruidos (89 de playoffs y 2 de
    play-in), y 4 más no se podían reconstruir: en los playoffs de 2000-01, `possessions_validated` bajaba al 84,5 %
    porque el box score trae las pérdidas infladas en 20 partidos de equipo (30 por equipo en `0040000047`, con 14 y 13
    en el jugada a jugada), y en otros, el +/- no cuadraba por un punto que cae en un cambio. El primer tramo coincide
    con los diez titulares del box score en los 10.564 partidos reconstruidos que los traen (desde 2017-18, y en 2021-22
    solo uno; antes, ninguno trae los diez: 7 traen los de un solo equipo y el resto, ninguno). En parte es por
    construcción: si falta un titular del primer periodo, se prefiere a los del box score.
  - **Comparar series de playoffs: usar todos los partidos**, sin filtrar por las validaciones. Hay quintetos de los
    2.440 partidos de playoffs de 1997-2026, y en todos cuadran el marcador y los minutos de cada jugador. Los 8 que no
    pasan alguna validación tienen un error mínimo, y quitar un partido cambia mucho más la serie:

    | Partido | Qué no cuadra |
    |---|---|
    | `0041400114` (2015, CLE-BOS, 4.º), `0041400301` (2015, CLE-ATL, 1.º), `0041800141` (2019, LAC-GSW, 1.º), `0042200103` (2023, MIL-MIA, 3.º) | +/- de dos compañeros, por 1 o 2 puntos: quien recibe la falta no puede lanzar los tiros libres (lesión o expulsión) y los lanza un compañero que entra en esa parada. Los damos al quinteto de la falta, como en los demás partidos; la NBA, al que los lanza |
    | `0042100225` (2022, DAL-PHO, 5.º) y `0042500174` (2026, LAL-HOU, 4.º) | Un expulsado sigue en pista 2,3 s (Chriss) y dos, 13,4 s (Thiero y Holiday), también en la rotación oficial; los minutos y el +/- cuadran |
    | `0049600085` (1997, CHI-UTA, 3.º de las Finales) | Hornacek lanza un tiro libre técnico entre dos cuartos sin estar en el quinteto que empieza el segundo; los minutos y el +/- cuadran |
    | `0049700045` (1998, CHH-CHI, 2.º) | Posesiones: contamos 83 (CHI) y 82 (CHH) y la NBA da 90 y 91, pero la estimación del box score es de 86 y 83; los minutos y el +/- cuadran |

    También se cuentan **todos los tramos**, incluidos los que tienen puntos y ninguna posesión (179 en playoffs, de 172
    partidos, con 206 puntos; sin ellos, el 132-98 de `0042000122` sería un 131-96): primero se suman los puntos y las
    posesiones de la serie y después se calcula el valor por 100 posesiones.

    Para el RAPM, en cambio, se filtran: entre decenas de miles de partidos no se nota y el criterio es el mismo para
    todos.
  - **Al agregar** (RAPM, ratings): ponderar por posesiones y no contar tramos; filtrar por las dos validaciones solo en
    el RAPM y las medias de temporada, no en las series de playoffs (ver arriba). Hay tramos de 0 segundos con puntos
    (911 de 1,15 M: técnicos lanzados tras un cambio, o una canasta y su adicional entre dos tandas de cambios) o con
    posesiones (1.001), y tramos con puntos y `home_poss + away_poss = 0` (2.434; 2.421 en partidos con las dos
    validaciones): en ellos un valor por 100 posesiones no está definido. Al sumar (totales, medias, series) sus puntos
    cuentan: se suman puntos y posesiones y se divide después. Solo una regresión que divida por la exposición de cada
    tramo tiene que excluirlos, o plantearse sin dividir. Los puntos nunca son negativos. `home_score_start` suma los
    puntos apuntados a los tramos anteriores, que no siempre es el marcador del instante en que empieza el tramo. Solo 6
    jugadores (238 apariciones en tramos) no tienen `player_id`: uno de 1997 y cinco novatos de 2027; ningún `player_id`
    aparece con dos IDs NBA.
- **+/- en pista y On-Off** (por 100 posesiones, desde 1997): los de temporada regular son de Basketball-Reference
  (`fact_player_season_pbp`); su tabla de Kaggle no trae los playoffs, así que Gold los calcula con los quintetos
  (`fact_player_playoff_on_off`, T-50), en una tabla aparte para no cambiar las filas ni la clave de la otra.
  - Cuenta: puntos por 100 posesiones de su equipo menos los del rival con él en pista, y eso menos lo mismo sin él. «Sin
    él» son todos los demás minutos de su equipo en esos playoffs, también los partidos que no jugó, como en BBRef: con
    solo los partidos que jugó, el On-Off se aleja de los suyos.
  - Comprobado en temporada regular, donde están los dos: desde 2001, 0,2 puntos de diferencia media con 500 minutos o
    más y 0,6 con menos.
    En 1997-2000 la fuente es menos precisa: un tercio de los jugadores difiere en más de 1 punto y algunos, en más de 10
    (Chris Morris, UTA 1998: -14,7 en BBRef, con +8 puntos en todo el año en su box score, que es lo que nos sale).
  - En playoffs, todos los partidos, sin filtrar por las validaciones (ver «Comparar series de playoffs»): el +/- total
    coincide con el del box score en 6.078 de los 6.098 jugadores, y en los demás difiere en 1 o 2 puntos.
  - Es ruidoso: las estrellas descansan muy poco y en una serie corta el «sin él» puede ser de 20-100 posesiones; y un
    suplente puede jugar solo unas pocas (Austin Croshere, 1999: +400 con una).
  - Varios años (la carrera de la API): media de sus On-Off con el peso `on_poss * off_poss / (on_poss + off_poss)`. Por
    minutos, unos playoffs sin apenas descanso valdrían como los demás; sumando las posesiones de todos los años se
    compararía con él en un equipo y sin él en otro (T.J. Warren, positivo en sus tres playoffs, saldría negativo).
  - Es de los playoffs completos: no vale para predecirlos ni para los premios de esa temporada, que se votan antes. Solo
    valen los de años anteriores.
- **Clasificación final** (`silver.team_standings`, 1947-2026):
  - Hasta 1970 no había conferencias: la liga se dividía en "divisiones" (Eastern, Western y, en 1949-50, Central) que
    hacían su papel. `conference` y `conference_rank` son nulos y `division` lleva ese grupo.
  - Fuente única para todas las épocas: Basketball-Reference. nba_api (`PlayoffRank`, 1997+) se descartó porque mezcla
    criterios: en 2021 incluye el play-in (GSW 9.º con mejor balance que MEM) y en 2005 ordena por balance.
  - `division_rank` = orden de la tabla de BBRef, que ya aplica los desempates.
  - `conference_rank` = puesto por % de victorias en temporada regular con los **desempates oficiales de la NBA**
    (reglas actuales de nba.com/standings, apartado L.2, aplicadas a todas las temporadas desde 1971). Con dos equipos:
    enfrentamientos directos, campeón de división, balance en la división (si son de la misma), en la conferencia,
    contra equipos de postemporada de la propia conferencia y de la otra, y diferencia de puntos. Con más de dos, el
    campeón de división va primero y los enfrentamientos son entre todos los empatados; tras una separación parcial,
    los que siguen empatados vuelven a empezar.
    - **El campeón de división es el real** de cada temporada (`division_rank = 1` de BBRef), no el que saldría de
      desempatar la división con las reglas actuales. Solo cambia un caso: Oeste 2003, SAS y DAL con 60-22 y 2-2 entre
      ellos. Con las reglas actuales DAL ganaría la división (18-6 en ella, por 17-7), pero el campeón fue SAS, que queda
      1.º como en la realidad. En las temporadas recientes BBRef ya desempata con las reglas actuales, así que coincide.
    - Equipos con plaza: los que jugaron playoffs o play-in y los empatados a % de victorias con alguno de ellos en su
      conferencia (1971: PHO, empatado con LAL; 2020: PHO, empatado con MEM). No los que tenían mejor balance sin
      clasificarse, como BOS en 1971, cuando se clasificaba por división.
    - Contra el `PlayoffRank` oficial de 2016-2020 (sin cabezas de serie por campeón de división; en 2020, un play-in
      excepcional POR-MEM) solo difieren WAS y CHO en 2020, que la NBA ordenó por la burbuja.
  - `league_rank` = puesto por % de victorias en la liga, con los empates compartidos (1, 2, 2, 4…): no hay desempate
    oficial para la liga.
  - **No son la cabeza de serie**: esta dependió de los campeones de división (2005: SEA, cabeza de serie 3 con peor
    balance que DAL) y, desde 2021, del play-in. Para el cuadro se usan los emparejamientos reales.
  - El balance coincide con el de `fact_team_season` en todas las temporadas (test de datos).
    Se excluye a los Baltimore Bullets de 1955 (desaparecieron a mitad de temporada).
  - Son puestos **finales**: no sirven como variable para predecir algo de esa misma temporada.
- **Serie de cada partido de playoffs** (`fact_game.series_id`): se asigna por temporada, pareja de equipos, fechas de
  la serie y fase (liguilla de 1954 aparte). Cada serie tiene tantos partidos como su resultado.
- **Épocas** (`dim_season.era`): 0 = 1947-73 (sin robos, tapones ni rebotes divididos), 1 = 1974-79 (sin triple),
  2 = 1980-96 (con triple, sin +/-), 3 = 1997+ (box score completo, +/- y ausencias). Los modelos
  entrenan variables por época.
- **Jugadores traspasados**: Sumitro usa `TOT` o `2TM`/`3TM`… Se unifica en `TOT` con `is_season_total = true`.
- **Porcentajes** a escala 0–1: las métricas avanzadas de BBRef (USG%, TRB%…) vienen en 0–100.
- **Solo NBA/BAA**: se excluyen 1.638 filas de jugadores de la ABA y los premios de la ABA.
- **1955 Baltimore Bullets**: la franquicia desapareció en noviembre de 1954 y la liga anuló su balance, así que se excluye.

## 3. Cruces entre fuentes

- **Equipos**: abreviatura de BBRef por temporada ↔ ID de franquicia NBA, cruzando por nombre normalizado con alias
  (por ejemplo, "Ft. Wayne Zollner Pistons" = "Fort Wayne Pistons" y "LA Clippers" = "Los Angeles Clippers"). Cubre el 100 % de las temporadas-equipo.
- **Jugadores**: ID de BBRef ↔ ID NBA en cuatro pasadas, cada una menos estricta que la anterior: nombre + fecha de nacimiento; fecha de nacimiento + apellido;
  nombre + temporada de debut (±1); equipo + temporada. Las tres primeras solo aceptan emparejamientos 1 a 1. La cuarta
  (T-05) cruza los IDs NBA con partidos que siguen sin cruce: el jugador de BBRef tiene que haber estado en **todos**
  los equipos y temporadas del ID NBA, ser el único candidato y tener un nombre parecido (mismo apellido, un nombre
  contenido en el otro, como "Nenê" en "Nenê Hilario", o un parecido del nombre completo de al menos 0,85; dos
  apellidos parecidos no bastan: "Deandre Ayton" y "Elfrid Payton" fueron compañeros). Así entran los apodos y los
  nombres en otro orden (Nenê Hilario, Yi Jianlian). Los equipos, temporadas y días de cada ID NBA salen del mismo
  criterio inicial que `silver.player_games` (`played_rows_ctes`: misma definición de "jugó" y, sin equipo en
  origen, el de su lado de la pista), antes de cuadrar con BBRef (`drop_contradicted_by_bbref`, que necesita el
  cruce y quita unas 190 filas). Por eso `player_xref` se construye después de partidos y evidencia de participación. Si dos IDs NBA dan con el mismo
  jugador de BBRef (ID duplicado en origen, como Ed O'Bannon 709/77741), el principal es el que ya tenía cruce en
  las pasadas anteriores o, si no había ninguno, el de más partidos; el resto se guarda como `alias`: sirve para
  traducir partidos, pero no entra en `dim_player`. Para no juntar a dos personas, un alias (o varios IDs nuevos
  para la misma ficha) exige que la ficha BBRef y todos sus IDs NBA, también el principal previo, tengan el mismo
  nombre, que entre sus fechas de nacimiento conocidas no haya más de 400 días (padre e hijo; sin encadenar
  tolerancias) y que los dos IDs no jueguen nunca el mismo día (un novato sin ficha y un compañero de su apellido); Silver
  comprueba además que ningún `player_id` sale dos veces en un partido. Al único ID de un jugador no se le pide la
  fecha: Eoin la tiene mal en varios históricos (Engelstad, Norm Richardson, Hoefer, "Rabbit" Walthour). Antes de
  comparar nombres se pasan a ASCII letras que no se descomponen (ß, ẞ, ı, ð, đ, ø…: Pleiß, Aşık, Guðmundsson) y
  "J.R." al principio se queda como nombre de pila. Solo quedan sin cruce 5 novatos de 2027 que BBRef aún no
  tiene en sus tablas. Ver `silver.player_xref.match_method`.

## 4. Gold

Las tablas, claves y columnas, que son el contrato con ML y la API, están en `docs/contratos_gold.md`.
La cobertura por temporada está en `docs/cobertura_datos.md`.
