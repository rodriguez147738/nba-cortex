# Catálogo de Datos — Capa Bronze (`data/bronze/`)

Inventario completo y verificado de todos los archivos descargados en el proyecto **NBA Cortex**, indicando qué contiene cada archivo, el número de filas y el rango exacto de años disponibles.

---

## 1. `kaggle_sumitro_stats/` (22 CSVs — Tablas estilo Basketball-Reference, Regular Season)

> Nota: `season` indica el año de cierre de temporada (ej. `2026` = temporada 2025-26, `2027` = temporada actual 2026-27 en curso).

| Archivo | Años disponibles | Filas | Qué contiene |
| :--- | :---: | :---: | :--- |
| `Player Totals.csv` | **1947 – 2027** | 33.829 | Totales acumulados por jugador y temporada (puntos, rebotes, asistencias, tiros, robos, tapones, pérdidas, minutos). |
| `Player Per Game.csv` | **1947 – 2027** | 33.829 | Promedios por partido por jugador y temporada. |
| `Per 36 Minutes.csv` | **1952 – 2027** | 32.746 | Estadísticas normalizadas por cada 36 minutos jugados. |
| `Per 100 Poss.csv` | **1974 – 2027** | 28.182 | Estadísticas normalizadas por 100 posesiones + `ORtg` y `DRtg` individuales (clave para comparar eras). |
| `Advanced.csv` | **1947 – 2027** | 33.829 | Métricas avanzadas clásicas de Basketball-Reference (`PER`, `TS%`, `3PAr`, `FTr`, `USG%`, `OWS`, `DWS`, `WS`, `OBPM`, `DBPM`, `BPM`, `VORP`). *(Nota: `BPM`/`VORP` empiezan en 1974, `3PAr` en 1980).* |
| `Player Shooting.csv` | **1997 – 2027** | 18.744 | Distribución de tiro por distancia (aro, media distancia, triples de esquina, % asistidos, mates). |
| `Player Play By Play.csv` | **1997 – 2027** | 18.744 | % de tiempo jugado en cada posición (`PG%`..`C%`), impacto *On-Court / On-Off* (+/-) y faltas/pérdidas por tipo. |
| `Player Season Info.csv` | **1947 – 2027** | 33.829 | Metadatos de jugador por temporada (edad, equipo, posición, años de experiencia). |
| `Player Career Info.csv` | **1947 – 2027** | 5.474 | Ficha biográfica única por jugador (altura en pulgadas, peso, fecha de nacimiento, universidad, año inicio/fin). |
| `Player Award Shares.csv` | **1948 – 2025** | 3.465 | Votaciones completas a premios individuales (MVP, DPOY, ROY, 6MOY, MIP) con votos y cuota (`share`). |
| `All-Star Selections.csv` | **1951 – 2026** | 2.058 | Histórico de jugadores seleccionados para el All-Star Game. |
| `End of Season Teams.csv` | **1947 – 2025** | 2.222 | Quintetos All-NBA, All-Defensive y All-Rookie (1er, 2º y 3er equipo). |
| `End of Season Teams (Voting).csv` | **1963 – 2025** | 4.484 | Detalle de votaciones para los quintetos All-NBA / All-Defensive / All-Rookie. |
| `Draft Pick History.csv` | **1947 – 2026** | 8.443 | Histórico completo de elecciones del Draft (ronda, pick global, equipo, universidad). |
| `Team Summaries.csv` | **1947 – 2027** | 1.938 | Resumen de cada equipo por temporada: victorias, derrotas, si entró en `playoffs`, `SRS`, `ORtg`, `DRtg`, `NRtg`, `Pace` y los *Four Factors*. |
| `Team Totals.csv` | **1947 – 2027** | 1.938 | Totales acumulados de estadísticas por equipo y temporada. |
| `Team Stats Per Game.csv` | **1947 – 2027** | 1.938 | Promedios por partido de cada equipo. |
| `Team Stats Per 100 Poss.csv` | **1974 – 2027** | 1.492 | Estadísticas ofensivas por 100 posesiones por equipo. |
| `Opponent Totals.csv` | **1947 – 2027** | 1.938 | Totales concedidos al rival por equipo y temporada (rendimiento defensivo). |
| `Opponent Stats Per Game.csv` | **1947 – 2027** | 1.938 | Promedios por partido concedidos al rival. |
| `Opponent Stats Per 100 Poss.csv` | **1974 – 2027** | 1.492 | Estadísticas concedidas al rival por 100 posesiones. |
| `Team Abbrev.csv` | **1947 – 2027** | 1.848 | Diccionario de nombres completos y abreviaturas de franquicias por año + bandera de `playoffs`. |

---

## 2. `kaggle_wyatt_nbadb/` (`nba.sqlite` + 16 CSVs espejo — Partido a partido)

> Incluye **Regular Season + Playoffs + Preseason + All-Star** (filtrable por `season_type`).

| Archivo / Tabla SQLite | Años disponibles | Filas | Qué contiene |
| :--- | :---: | :---: | :--- |
| `game.csv` | **1946 – 2023** | 65.698 | Todos los partidos (60.192 Regular Season + **3.842 Playoffs**): puntos, tiros, rebotes, asistencias y resultado local/visitante. |
| `game_info.csv` | **1946 – 2023** | 58.053 | Fecha, asistencia de público (`attendance`) y duración de cada partido. |
| `game_summary.csv` | **1946 – 2022** | 58.110 | Metadatos de cabecera de cada partido (temporada, equipos local/visitante, estado). |
| `line_score.csv` | **1946 – 2023** | 58.053 | Marcador desglosado cuarto a cuarto y prórrogas (`pts_qtr1`..`pts_ot`). |
| `other_stats.csv` | **~1996 – 2023** | 28.271 | Puntos en la pintura, puntos en segunda oportunidad, contraataque, cambios de líder y mayor ventaja. |
| `play_by_play.csv` | **~1996 – 2023** | 13.592.899 | Registro jugada a jugada (tiros, rebotes, faltas, sustituciones, reloj de partido y marcador en vivo). |
| `inactive_players.csv` | **~2000 – 2023** | 110.191 | Jugadores inactivos/baja en cada partido (útil para analizar ausencias/lesiones). |
| `officials.csv` | **~1996 – 2023** | 70.971 | Árbitros asignados a cada partido. |
| `player.csv` | **Histórico** | 4.831 | Catálogo maestro de jugadores (ID, nombre, si está activo). |
| `common_player_info.csv` | **1947 – 2023** | 4.171 | Datos bio extendidos (altura, peso, país, draft, años activo, dorsal). |
| `draft_history.csv` | **1947 – 2023** | 7.990 | Histórico de picks del Draft con IDs oficiales NBA. |
| `draft_combine_stats.csv` | **2001 – 2023** | 1.202 | Medidas físicas y atléticas del *NBA Draft Combine* (envergadura, salto vertical, agilidad, velocidad). |
| `team.csv` / `team_details.csv` / `team_history.csv` | **Histórico** | 30 / 25 / 52 | Franquicias actuales, pabellones, capacidad y traslados/cambios de ciudad históricos. |
| `team_info_common.csv` | — | 0 | Tabla vacía en origen (se descarta en capa Silver). |

---

## 3. `hoopr_parquet/` (76 Parquets de SportsDataverse — Era moderna hasta hoy)

> Incluye **Regular Season (`season_type=2`), Playoffs (`season_type=3`) y Play-In (`season_type=5`)**.

| Subcarpeta | Años disponibles | Filas totales | Qué contiene |
| :--- | :---: | :---: | :--- |
| `team_box/` (34 parquets) | **1994 – 2027** | 83.732 | *Box scores* de equipo por partido (incluye **5.280 filas de Playoffs** hasta las Finales de 2026 + Play-In). |
| `player_box/` (34 parquets) | **1994 – 2027** | 1.082.316 | *Box scores* individuales de cada jugador por partido (incluye **69.537 filas de Playoffs** + Play-In). |
| `play_by_play/` (8 parquets) | **2020 – 2027** | 4.387.232 | Jugada a jugada moderna con **coordenadas X/Y de tiro**, probabilidad de victoria y descripción de evento. |

---

## 4. `nba_salaries/salaries_and_caps/` (4 CSVs — Salarios y Nóminas)

| Archivo | Años disponibles | Filas | Qué contiene |
| :--- | :---: | :---: | :--- |
| `NBA Salaries(1990-2023).csv` | **1990 – 2021** *(inicio temp.)* | 15.857 | Salario individual por jugador y temporada + salario ajustado por inflación (`inflationAdjSalary`). |
| `NBA Payroll(1990-2023).csv` | **1990 – 2021** *(inicio temp.)* | 966 | Masa salarial total (`payroll`) por equipo y año + ajustada por inflación. |
| `NBA Player Stats(1950 - 2022).csv` | **1950 – 2022** | 28.237 | Estadísticas clásicas por temporada (espejo auxiliar; ya lo tienes más actualizado hasta 2027 en `kaggle_sumitro_stats`). |
| `NBA Player Box Score Stats(1950 - 2022).csv` | **1975 – 2022** | 1.309.778 | *Box scores* individuales partido a partido (cubre el hueco 1975–1993 antes de `hoopr_parquet`). |

---

## 5. `playoffs_nba_api/` y `nba_api/` (Tablas oficiales NBA + Series/Campeones)

| Archivo | Años disponibles | Filas | Qué contiene |
| :--- | :---: | :---: | :--- |
| `playoffs_nba_api/playoffs_players_base_1997_2026.parquet` | **1997 – 2026** | 6.099 | Estadísticas base (promedios por partido) de todos los jugadores en **Playoffs** (30 temporadas). |
| `playoffs_nba_api/playoffs_players_advanced_1997_2026.parquet` | **1997 – 2026** | 6.099 | Métricas avanzadas oficiales de jugadores en **Playoffs** (`OFF_RATING`, `DEF_RATING`, `NET_RATING`, `USG_PCT`, `TS_PCT`, `PIE`, `PACE`). |
| `playoffs_nba_api/playoffs_teams_base_1997_2026.parquet` | **1997 – 2026** | 480 | Estadísticas base por partido de los 16 equipos de **Playoffs** cada año. |
| `playoffs_nba_api/playoffs_teams_advanced_1997_2026.parquet` | **1997 – 2026** | 480 | Métricas avanzadas oficiales de equipos en **Playoffs** (`OFF/DEF/NET_RATING`, `EFG_PCT`, `TS_PCT`, `PACE`). |
| `playoffs_nba_api/regular_season_standings_seeds_1997_2026.parquet` | **1997 – 2026** | 892 | Clasificación oficial de Regular Season y cabezas de serie (`PlayoffRank` 1–8) por conferencia. |
| `playoffs_nba_api/playoffs_series_1947_2026.csv` *(y `.parquet`)* | **1947 – 2026** | 884 | Todas las series de **Playoffs** (ronda, ganador, perdedor, resultado `4-X`, fechas y *seeds*). |
| `playoffs_nba_api/nba_champions_1947_2026.csv` *(y `.parquet`)* | **1947 – 2026** | 75 | Campeón, subcampeón, resultado de Finales y *seeds* por temporada. |
| `nba_api/static_players.parquet` & `static_teams.parquet` | **Histórico** | 5.198 / 30 | Catálogo oficial de IDs NBA de jugadores y franquicias. |
| `nba_api/league_dash_player_per100_2024_25.parquet` & `2025_26` | **2024-25 y 2025-26** | 569 / 582 | Estadísticas oficiales por 100 posesiones de las dos últimas temporadas completas. |

---

## 5b. `bbref/` (Basketball-Reference: relleno de huecos, `src/ingestion/scrape_bbref.py`)

> Con los mismos IDs de jugador que Sumitro. Caché HTML en `_html_cache/`, con 1 petición cada 4 s.

| Carpeta | Años | Qué contiene | Por qué hacía falta |
| :--- | :---: | :--- | :--- |
| `playoffs_totals/` | **1947 – 2026** | Totales de cada jugador en playoffs (un CSV por año) | Antes solo había box scores incompletos antes de 1955 y con IDs NBA |
| `playoffs_advanced/` | **1947 – 2026** | PER, TS%, USG%, WS, BPM y VORP de playoffs | No existía antes de 1997 (nba_api) |
| `playoffs_per_poss/` | **1974 – 2026** | Por 100 posesiones + ORtg/DRtg individuales en playoffs | No existía |
| `awards/` | **2026** | Votaciones de premios y quintetos All-NBA/Defense/Rookie | Sumitro llega solo hasta 2025 |
| `awards/finals_mvp.csv` | **1969 – 2026** | MVP de las Finales (temporada como «1968-69», jugador y equipo) | Ninguna otra fuente lo trae |
| `salaries/` | **2023 – 2026** | Salario por jugador y equipo | El dataset de salarios acaba en 2022 |

> ⚠️ Las tablas de `playoffs_historical_1947_2026/` y `playoffs_nba_api/playoffs_series_*`/`nba_champions_*` son **obsoletas**.
> Las sustituye la capa Silver (ver `docs/arquitectura_datos.md`). A `nba_champions_1947_2026` le faltaban 5 campeones.

---

## 5c. `nba_api_games/` (rotación, posesiones y jugada a jugada oficiales por partido, `download_nba_rotations.py` y `download_nba_pbp.py`)

> De stats.nba.com vía nba_api, de 1997 a 2026: cada partido de playoffs y play-in (los 2.477 de `Games.csv` de Eoin;
> ninguno vacío ni con error) y, de la temporada regular, 5.065 de 35.546 (T-44): los 1.045 que no pasaban las
> validaciones de los quintetos sin estos datos (`--games failing`), que son los que hacen falta, y 4.020 que ya las
> pasaban, descargados para comprobarlas. Está también la final de la Copa NBA de 2024-25 (`0062400001`), que no cuenta
> para la temporada y no se usa. De cinco partidos hay rotación pero no posesiones: cuatro porque la NBA no las tiene
> (como `0020300778`) y `0020200809` porque la descarga se cortó antes de pedirlas (ya validaba sin ellas). Caché de
> respuestas JSON en `_cache/` (la descarga se puede cortar y retomar; solo se guarda una respuesta completa, del
> partido pedido y con sus dos equipos; una incompleta o sin la estructura esperada, como un mensaje de error, se
> reintenta, y una vacía no se guarda, para volver a pedirla), con 1 petición por segundo; tarda unas 2 horas para
> playoffs y play-in y una para los de temporada regular que fallan. Los parquet se rehacen siempre con toda la caché y
> conservan lo que ya tenían de los partidos que no están en ella, así que descargar solo unas temporadas
> (`--first`/`--last`) o con otra caché (`--cache-dir`) no borra las demás. De los ratos, 828 duran 0 s y 212 tienen los tiempos invertidos (en 12 partidos).
> Se usa en los quintetos en pista (`silver.lineup_stints`, T-38): sin los datos de playoffs y play-in, el pipeline
> falla; sin los de temporada regular, unos 850 partidos se quedan sin validar.
>
> `play_by_play.parquet` (T-47, `src/ingestion/download_nba_pbp.py`, un minuto) tiene el jugada a jugada completo de
> once partidos de 2019-20 que `PlayByPlay.parquet` de Eoin no trae bien: nueve cortados a medias (ocho de temporada
> regular y `0041900305`, el quinto de la final del Este, que acaba a falta de 4:45), `0021900094` con 73 cambios en
> lugar de 60, y el play-in `0051900111`, que no está. Los quintetos lo usan en lugar del de Eoin; sin él, esos once
> partidos se quedan sin quintetos y el pipeline avisa.

| Archivo | Años disponibles | Filas | Qué contiene |
| :--- | :---: | :---: | :--- |
| `game_rotation.parquet` | **1997 – 2026** | 438.651 | `GameRotation`: cada entrada y salida de cada jugador (`in_time_real`/`out_time_real`, en décimas de segundo desde el inicio), con sus puntos y su +/- (`pt_diff`) en ese rato. |
| `team_possessions.parquet` | **1997 – 2026** | 15.076 | `BoxScoreAdvancedV3`: posesiones oficiales, ritmo y minutos de cada equipo en cada partido (la V2 ya no devuelve datos). |
| `play_by_play.parquet` | **2020** | 5.644 | `PlayByPlayV3`: jugadas de los once partidos incompletos en Eoin, con los nombres de columna de la NBA (los mismos que usa Eoin). Formato antiguo: una fila por cambio, con quien sale. |
| `download_status.parquet` | — | 15.085 | Qué devolvió cada consulta (descargada, de la caché, vacía o error; si esta vez falla o sale vacía pero Bronze ya tenía sus datos, el estado que tenía). |

---

## 6. `kaggle_eoinamoore_historical/` y `playoffs_historical_1947_2026/` (Espejo completo de Playoffs 1947–2026)

| Archivo | Años disponibles | Filas | Qué contiene |
| :--- | :---: | :---: | :--- |
| `playoffs_historical_1947_2026/Playoffs_Player_Totals.csv` *(y `.parquet`)* | **1947 – 2026** | 11.424 | Totales acumulados de cada jugador por año de **Playoffs** (exactamente el espejo de `Player Totals.csv`). |
| `playoffs_historical_1947_2026/Playoffs_Player_Per_Game.csv` *(y `.parquet`)* | **1947 – 2026** | 11.424 | Promedios por partido en **Playoffs** (espejo de `Player Per Game.csv`). |
| `playoffs_historical_1947_2026/Playoffs_Player_Per_36_Minutes.csv` *(y `.parquet`)* | **1952 – 2026** | 10.932 | Estadísticas en **Playoffs** normalizadas por 36 minutos (espejo de `Per 36 Minutes.csv`). |
| `playoffs_historical_1947_2026/Playoffs_Player_Per_100_Poss.csv` *(y `.parquet`)* | **1974 – 2026** | 9.494 | Estadísticas en **Playoffs** normalizadas por 100 posesiones (espejo de `Per 100 Poss.csv`). |
| `playoffs_historical_1947_2026/Playoffs_Player_Advanced.csv` *(y `.parquet`)* | **1947 – 2026** | 11.424 | Métricas avanzadas en **Playoffs**: `TS%`, `eFG%`, `3PAr` *(desde 1980)*, `FTr`, `TOV%`, `USG%` *(desde 1978)*, `GameScore`, enriquecido con `OFF/DEF/NET_RATING`, `PIE` y `PACE` oficiales de `nba_api` (1997–2026). |
| `kaggle_eoinamoore_historical/Games.csv` | **1946 – 2026** | 73.706 | Todos los partidos hasta ayer (**4.526 de Playoffs 1947–2026** + 67.128 Regular Season). |
| `kaggle_eoinamoore_historical/PlayerStatistics.csv` | **1946 – 2026** | 1.682.508 | *Box scores* individuales partido a partido (**102.249 de Playoffs 1947–2026**). |
| `kaggle_eoinamoore_historical/PlayerStatisticsExtended.csv` | **1996 – 2026** | 848.781 | *Box scores* extendidos de **110 columnas** (**50.355 de Playoffs 1997–2026**). |
| `kaggle_eoinamoore_historical/TeamStatistics.csv` | **1946 – 2026** | 147.414 | *Box scores* de equipo partido a partido (**8.878 de Playoffs 1947–2026**). |
| `kaggle_eoinamoore_historical/PlayByPlay.parquet` | **1996-97 – 2026-27** | 18.977.889 | Jugada a jugada de 39.586 partidos (incluye algunos de pretemporada y All-Star). Dos formatos: el antiguo de stats.nba.com (hasta parte de 2019-20; en las sustituciones solo trae el ID de quien sale) y el moderno (una fila por jugador que entra o sale, posesión, asistente, taponador). Fuente de `silver.lineup_stints` (T-38). Once partidos de 2019-20 están incompletos o faltan: se toman de stats.nba.com (5c, T-47). |
