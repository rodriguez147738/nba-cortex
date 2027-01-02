# Contrato de la API (v1)

API REST (FastAPI, `src/api/`) sobre Gold y las salidas de ML (`docs/contratos_ml.md`). La web y el servidor MCP
solo consumen esta API. La API y la web las hace Claude (T-13 y siguientes). El JSON exacto de cada respuesta es el
esquema Pydantic de su endpoint en `src/api/schemas.py`, que es el contrato (también en `/docs` y `/openapi.json` con
la API arrancada). Este documento fija las rutas, las reglas y el contenido. Cambiar una respuesta ya publicada exige
una PR revisada por Codex.

Arranque local: `uvicorn src.api.main:app --reload` → http://127.0.0.1:8000/docs. Variables opcionales:
`NBA_CORTEX_GOLD_DB` (ruta de Gold), `NBA_CORTEX_ML_DIR` (salidas de los modelos, por defecto `data/ml`),
`NBA_CORTEX_CORS_ORIGINS` (por defecto, el servidor de Vite en el puerto 5173) y las del agente («Chat», más abajo).
La API mantiene Gold abierto en solo lectura: para reconstruirlo con el pipeline, párala antes y arráncala después.
Las salidas de los modelos (parquet) se leen en cada petición: si falta una, sus rutas responden `503` con el comando
que la genera, y el resto de la API sigue funcionando.

**Implementado en T-13** (solo Gold): `/seasons`, `/games`, `/games/{game_id}`, `/players`, `/players/{player_id}`,
`/teams/{team_abbr}/{season}`, `/playoffs/{season}` y `/leaders/{season}`, más `GET /health`. **En T-14**, para la
web: `/seasons/{season}` (clasificación) y `/games/adjacent-days` (navegar entre días con partidos). **En T-36**:
`/draft/{season}` y `/award-winners` (páginas del draft y de campeones y premios). **En T-40**:
`/playoffs/series/{series_id}/players` (promedios de los jugadores en una serie). **En T-41**, sobre la salida del
simulador (T-12): `/playoffs/{season}/odds` y `/playoffs/series/{series_id}/odds`. **En T-42**: los anillos
(`championships`) en `/players/{player_id}`. **En T-43**: los totales de cada temporada y la carrera (`career`) en
`/players/{player_id}`. **En T-46**: el 2.º y el 3.º de cada votación (`runners_up`) en `/award-winners`. **En T-48**:
`/selections/{kind}` (quintetos y All-Star de cada temporada). **En T-49**: todas las avanzadas en
`/players/{player_id}` y en `/leaders/{season}`. **En T-55**: los históricos (`/career-leaders`, `/season-highs` y
`/game-highs`), y mínimos de partidos nuevos en `/leaders/{season}`. **En T-59**: sus triples-dobles y dobles-dobles.
**En T-60**: las franquicias (`/franchises`). **En T-24**: el agente (`POST /chat`). El resto de
rutas dependen de las salidas de ML y llegan con sus tareas (T-20 a T-22, T-30 a T-32).

**Tipos de la web**: `web/src/api/types.gen.ts` se genera desde estos esquemas con `python -m src.api.typescript`;
un test comprueba que está al día, así que cambiar un esquema obliga a regenerarlo (y a ver qué rompe en la web).
El error 422 de FastAPI (`HTTPValidationError`) no se genera, porque cambia con la versión de FastAPI: la web lo
declara en `web/src/api/client.ts`.

## Reglas

- Todo `GET` y de solo lectura, salvo `POST /chat` (el agente). Prefijo `/api/v1`, JSON en `snake_case`,
  porcentajes en escala decimal (0,453 = 45,3 %; el eFG%, el TS% y el FTr pueden pasar de 1), fechas ISO (`2007-11-14`).
- Conexión a DuckDB con `read_only=True` y consultas parametrizadas. Nada de SQL recibido del cliente.
- Listas paginadas con `?limit=` (por defecto 50, máximo 500) y `?offset=` (máximo 1.000.000); respuesta
  `{"items": [...], "total": n}` con un orden estable (siempre termina en un desempate único).
- Errores, con el formato que declara `/openapi.json`: `404 {"detail": "..."}` si no existe (`ErrorMessage`); `422`
  si un parámetro no es válido, siempre con la lista de errores de validación de FastAPI
  (`{"detail": [{"type", "loc", "msg", "input"}]}`), también en las comprobaciones propias de una ruta (una
  estadística sin datos esa temporada, una búsqueda sin letras).
- Fechas de entrada solo como `AAAA-MM-DD` (`?date=0` → `422`, no el 1-1-1970).
- `season` = año de cierre; `season_type` ∈ {regular, playoffs, play_in}.
- Jugadores traspasados: la fila `TOT` es la temporada completa y `stint` (0 en `TOT`, 1, 2… sus equipos) es el
  orden de sus filas de equipo en Basketball-Reference, que es cronológico (Durant 2023: BRK y PHO). Una fila por
  equipo: si volvió a uno, BBRef junta sus etapas (Pepe Sánchez 2001 jugó en PHI, ATL y otra vez PHI: ATL, PHI).
- Draft (`draft_year`, `draft_round`, `draft_number`): el oficial de la NBA si dice en qué ronda lo eligieron; si
  no, la elección de BBRef con la que llegó a la liga (la última hasta su primera temporada); `null` si no fue
  drafteado. Nunca los centinelas de Gold (`-1`, `0`, `-22`).

## Endpoints

| Ruta | Funcionalidad | Devuelve |
|---|---|---|
| `GET /seasons` | F4 | temporadas con época, campeón y `season_complete` |
| `GET /seasons/{season}` | F4 | la temporada y su clasificación: cada equipo con conferencia (desde 1971), división, puestos, balance de la regular, SRS y si jugó playoffs o play-in, por puesto en la liga (con empates; en la temporada en curso, sin puestos, por % de victorias). Un equipo que desapareció a mitad de temporada sigue en ella sin balance (Baltimore 1955) |
| `GET /games?date=2007-11-14` | F4 | partidos del día: `game_id`, equipos, marcador, `season_type`, `series_id` |
| `GET /games/adjacent-days?date=2016-07-01` | F4 | el día con partidos anterior y el siguiente (`previous`, `next`; `null` si no hay), para saltar los días vacíos: `2016-06-19` y `2016-10-25` |
| `GET /games/{game_id}` | F4 | partido + box score de los dos equipos (`teams[]`, `players[]`) + ausencias (`absences[]`). Cada equipo trae `filled_from_players`: los totales que la fuente no tenía (o que sus jugadores contradicen) y Gold completa con la suma comprobada de sus jugadores (la web lo indica en una nota; nunca suma por su cuenta) |
| `GET /players?q=lillard` | F4 | búsqueda por nombre (al menos 2 letras o números) sin distinguir mayúsculas, acentos, letras como ß/ð/ı, apóstrofos ni puntos (`oneal`, `jr smith`, `pleiss`): `player_id`, nombre, temporadas. Primero el nombre exacto y luego los más recientes |
| `GET /players/{player_id}` | F4 | bio + temporadas (`regular`, `playoffs`: totales, promedios por partido, porcentajes y avanzadas) + carrera (`career`: una línea por tipo de temporada, con los mismos nombres que una temporada para los totales, los promedios por partido, los porcentajes y las avanzadas, más `n_seasons`; suma la fila total de cada temporada (de un traspasado, la `TOT`), también la de la temporada en curso tal y como esté, y solo de la NBA y la BAA, sin la ABA; cada dato cuenta solo las temporadas que lo registraron, así que cada promedio divide entre sus partidos, y los porcentajes de tiro, `efg_pct`, `ts_pct`, `fg3a_rate`, `fta_rate` y `tov_pct` salen de sus totales; el resto de tasas, media de los valores de cada temporada ponderada por minutos (en `off_rtg`, `def_rtg`, el +/- y el On-Off, una aproximación: no es su valor exacto por 100 posesiones de toda la carrera); en playoffs, el +/- se pondera por sus posesiones en pista y el On-Off, con peso `n * m / (n + m)`, con `n` posesiones con él y `m` sin él: unos playoffs con muy pocas de una de las dos casi no pesan; `ows`, `dws`, `ws` y `vorp`, la suma de los valores de cada temporada, ya redondeados a una décima, así que puede diferir en una o dos décimas de Basketball-Reference). Avanzadas: las de Basketball-Reference más `on_court_plus_minus_per_100_poss` (diferencia de puntos de su equipo por 100 posesiones con él en pista) y `net_plus_minus_per_100_poss` (esa diferencia menos la de su equipo sin él: positivo si el equipo va mejor con él), estas dos desde 1997: en temporada regular, de Basketball-Reference; en playoffs, que su tabla no trae, calculadas con los quintetos en pista (`fact_player_playoff_on_off`), a menudo con muy pocas posesiones sin él; antes del triple (1980), `efg_pct` es el porcentaje de tiros de campo; `efg_pct`, `ts_pct`, `fg3a_rate`, `fta_rate` y `tov_pct` se calculan con los totales, sin redondear; con 0 minutos, `obpm`, `dbpm` y `bpm` son nulos + premios (votaciones, quintetos, `all_star_seasons` y `finals_mvp_seasons`: las temporadas en que fue MVP de las Finales) y anillos (`championships`: las temporadas en las que estuvo en la plantilla del campeón en los playoffs, con su equipo, desde la BAA de 1947: porque los jugó o porque consta sin jugar en alguno de sus partidos: los que no jugaron constan desde 1997 y los inactivos, solo de 2007 a 2023; antes de 1997 solo constan los que los jugaron, y estar en su plantilla solo en la temporada regular no cuenta) |
| `GET /players/{player_id}/similar?season=2016` | F7 | 10 vecinos con `similarity` |
| `GET /teams/{team_abbr}/{season}` | F4 | balance, conferencia, puesto, plantilla con sus estadísticas, series de playoffs |
| `GET /playoffs/{season}` | F1, F4 | cuadro: series con ronda, equipos, resultado y partidos |
| `GET /playoffs/{season}/odds?scenario=base&from_game=0041700316` | F1, F6 | probabilidad de cada equipo de superar cada ronda del cuadro real de esa temporada (`rounds[]`, de la primera a la Final, con su `depth_from_finals`) y el título: `teams[].p_win`, en el orden de `rounds` (la última es el título), de más a menos probable campeón. `null` en las rondas que el equipo no juega porque entró exento en una posterior. Se obtiene de los hitos del simulador (`docs/contratos_ml.md`): título = `p_champion`, final de conferencia = `p_finals`, semifinales = `p_conf_finals`, primera ronda = `p_round1` si el equipo la juega (`p_round2` no nula). Sin `from_game`, desde el inicio de los playoffs; con él, con lo jugado hasta el día anterior (`cutoff_date`; los partidos del mismo día comparten corte). `cutoffs[]`: cada día con partidos y su primer partido, para elegir desde cuándo simular. `scenario`: por ahora solo `base` (los *what-if* llegarán con F6, con `available: false` y `unavailable_reason` cuando no se puedan simular). Temporada sin simulación (1946-47, la temporada en curso) o partido sin corte → `404`; sin la salida del simulador, o sin poder leerla mientras se genera → `503` |
| `GET /playoffs/series/{series_id}/odds` | F1 | antes de cada partido de la serie (`games[]`), la probabilidad que daba el simulador de que la ganara quien la acabó ganando (`p_winner`), con lo jugado hasta el día anterior. La liguilla de 1954 → `404` (el simulador da la probabilidad de pasar de fase, en `/playoffs/1954/odds`); serie que no existe o de una temporada sin simulación (1946-47) → `404`; sin la salida del simulador, o sin poder leerla mientras se genera → `503` |
| `GET /playoffs/series/{series_id}/players` | F4 | promedios por partido de cada jugador de los dos equipos en la serie (`teams[]`, el ganador primero): partidos jugados, minutos, puntos, tiros anotados e intentados, rebotes, asistencias, robos, tapones, pérdidas, faltas y +/-; porcentajes de tiro sobre el total de la serie. Un promedio es `null` si el dato falta en alguno de los partidos del jugador: rebotes ofensivos y defensivos, robos y tapones antes de 1974, pérdidas antes de 1978, triples antes de 1980 (en Gold, 0), +/- antes de 1997 y lo que no se apuntó en ese partido: hasta 1996, los minutos (Jerry West, 49 puntos en 1965) y, hasta 1983, una columna entera del equipo (Mikan, tres partidos de 1951 sin rebotes). Lo que consta junto a esos huecos se conserva: los tiros anotados sin sus intentos (Joe Fulks, 1947). Los datos vienen así de Gold (T-54); quedan ceros que no se detectan, si el dato se apuntó solo a algún jugador (rebotes de Detroit en 1958). Jugadores por minutos si constan los de todo el equipo; si no, por puntos. `games`: partidos de la serie; `games_with_box`: los que tienen estadísticas de los jugadores de ese equipo (sin ninguno, `players: []`, como en 25 series antiguas). Serie que no existe → `404` |
| `GET /playoffs/series/{series_id}/importance` | F8 | importancia de cada jugador en la serie y dificultad |
| `GET /playoffs/{season}/title-run` | F8 | jugadores más determinantes del campeón |
| `GET /leaders/{season}?stat=pts&per=game&season_type=regular` | F4, F5 | líderes de una estadística de una lista cerrada: de conteo (`pts`, `trb`, `orb`, `drb`, `ast`, `stl`, `blk`, `tov`, `fg`, `fg3`, `ft`, `mp`) con `per ∈ {game, total}` (por defecto `game`); tasas (`per`, `ts_pct`, `efg_pct`, `fg3a_rate`, `fta_rate`, `orb_pct`, `drb_pct`, `trb_pct`, `ast_pct`, `stl_pct`, `blk_pct`, `tov_pct`, `usg_pct`, `off_rtg`, `def_rtg`, `ws_per_48`, `obpm`, `dbpm`, `bpm`, `on_court_plus_minus_per_100_poss` y `net_plus_minus_per_100_poss`) y acumulados (`ows`, `dws`, `ws`, `vorp`), donde `per` no se aplica y la respuesta lo devuelve nulo. En `def_rtg` y `tov_pct` lidera el valor más bajo (`ascending: true`). Mínimo de partidos en promedios y tasas (`min_games` en la respuesta): en regular, 55 en las temporadas de 82 partidos (decisión de producto: el criterio actual de la NBA son 58), 45 en 2020 y 2021, 42 en 2012 y 30 en 1999, que se acortaron, y en el resto (hasta 1967) y en la que está en curso, el 65 % de los partidos del equipo que más ha jugado, redondeado hacia arriba (52 de 80); en playoffs, 4. Las tasas exigen además 15 minutos por cada partido del mínimo (`min_minutes`: 825 en la regular de 2016, 60 en playoffs), para que no lideren los minutos de la basura; hasta 1951, sin minutos registrados, solo cuenta el de partidos (`min_minutes: null`). El On-Off (`net_plus_minus_per_100_poss`) de playoffs pide los mismos minutos también a su equipo sin él (`min_off_minutes`: 60; nulo en el resto): Reggie Miller lideraría 2001 con 28 posesiones sin él. En el +/- y el On-Off de playoffs, esos minutos son los de los quintetos, no el `mp` de la fila, que Basketball-Reference redondea (Ansu Sesay, 2002: 60, pero 59,3 en pista). En totales y acumulados, todos. Empates: mismo `rank` (las tasas que salen de los totales del jugador se ordenan por su valor exacto; las demás, con los decimales que publica Basketball-Reference, salvo el +/- y el On-Off de playoffs, sin redondear, así que puede haber varios con `rank` 1 y hay que nombrarlos a todos: Patrick Ewing y Jayson Williams, 27,5 % de DRB% en 1995). Traspasados: su fila de temporada completa con `teams[]` reales en el orden de sus filas de BBRef (`stint`), nunca `TOT`. `season_type ∈ {regular, playoffs}` (el play-in no tiene estadísticas de temporada agregadas, solo box scores de cada partido); `play_in` o una estadística sin datos esa temporada (robos antes de 1974, triples antes de 1980…) o con datos de menos de la mitad de los jugadores (el TRB% de los playoffs de 1956 y 1957, solo de Minneapolis) → `422` |
| `GET /career-leaders/{season_type}/{stat}` | F4 | históricos de carrera: el total de toda la carrera de cada jugador en temporada regular o en playoffs (`season_type ∈ {regular, playoffs}`, nunca sumados), de mayor a menor. `stat`: `pts`, `g`, `wins`, `mp`, `fg`, `fga`, `fg2`, `fg2a`, `fg3`, `fg3a`, `ft`, `fta`, `trb`, `orb`, `drb`, `ast`, `stl`, `blk`, `tov`, `pf`, `triple_doubles` y `double_doubles` (otra → `422`). Solo NBA y BAA (sin la ABA), con la temporada en curso tal y como esté, como la `career` de `/players/{player_id}`. `since`: primera temporada en la que se registra. `wins`: partidos ganados de los que jugó, contados en los box scores; `games_missing` son sus partidos sin box score (casi todos, de antes de 1960), así que puede haber ganado más; `null` en las demás. `double_doubles` y los `triple_doubles` de playoffs se cuentan igual desde 1951, la primera temporada con rebotes: ahí `games_missing` son los partidos sin box score y aquellos en los que los rebotes o las asistencias que no constan podrían completarlo. Los robos y los tapones que no constan (hasta 1973 no se registraban, y hasta 1983 faltan en muchos partidos) no los hacen dudosos: alguno con ellos puede faltar. Los `triple_doubles` de temporada regular son el recuento oficial de Basketball-Reference (`games_missing: null`). Se cuentan equipo a equipo y nunca más partidos que los de sus totales, porque en la temporada en curso los box scores llegan más lejos (salvo quien solo cuadra con sus totales si se cuentan todos: Bobby Lewis, 78 partidos en 1970, y no 73). No cuentan los desempates de 1950, 1956 y 1957, que sus totales tampoco incluyen; los demás errores de la fuente ya vienen corregidos de Gold (T-54). Quien no tiene nada de esa estadística no sale. Empates: mismo `rank`, por nombre. `tied_after` (en las tres): cuántos hay detrás del último de la página empatados con él |
| `GET /season-highs/{season_type}/{stat}` | F4 | históricos de una temporada: los 500 mejores promedios por partido, con su `season`, `g` y `teams[]` (nunca `TOT`). Las mismas `stat` que en los de carrera menos `g` y `wins`. `triple_doubles` y `double_doubles` no son un promedio, sino cuántos hizo en la temporada (`value`), sin mínimo de partidos y con `games_missing` como en los de carrera (`null` en las demás). En el resto, el mismo mínimo de partidos que `/leaders/{season}`, así que el mejor de cada temporada es su líder. Solo temporadas terminadas. Empates: mismo `rank`, primero el más antiguo, también en el corte: en la última página, `tied_after` son los que igualan el último y no caben |
| `GET /game-highs/{season_type}/{stat}` | F4 | históricos de un partido: las 500 mejores marcas de un jugador en un solo partido, con el partido (`game_id`, `game_date`), el rival y el marcador desde su lado (`team_pts`, `opp_pts`, `win`). El play-in no cuenta en ninguna de las dos fases. Las mismas `stat` que en los de temporada más `plus_minus` y menos `triple_doubles`, `double_doubles` y `pf` (el tope es de seis: miles de partidos empatados). `complete_since`: primera temporada de esa fase desde la que todos los años hay como mucho dos partidos sin la estadística y los box scores suman entre el 97 y el 102 % de los totales oficiales (en `blk`, `fg3` y `fg3a` solo cuenta lo segundo, porque hay partidos sin ninguno; en `plus_minus`, que no tiene total oficial, lo primero; `fg2a` pide también, desde 1980, que consten los triples intentados); antes puede faltar alguna marca (los 63 puntos de Joe Fulks en 1949). Empates: mismo `rank`, primero la más antigua, también en el corte de las 500: en la última página, `tied_after` son las que igualan la última y no caben (353 partidos más con 8 triples). |
| `GET /career-leaders/{season_type}`, `GET /season-highs/{season_type}` y `GET /game-highs/{season_type}` | F4 | los cinco primeros de cada estadística en una sola petición (`stats[]`: una página de la ruta con `{stat}` por cada una), para la portada de los históricos |
| `GET /franchises` | F4 | las 45 franquicias de la historia: las 30 actuales, por nombre, y las 15 que desaparecieron entre 1947 y 1955 (`active: false`). Una franquicia es la misma aunque cambie de ciudad o de nombre (`names[]`, con sus temporadas; `team_abbr` y `team_name` son los actuales o los últimos). `championships[]` y `conference_titles[]`: las temporadas en las que ganó el título y la final de conferencia (la ronda anterior a la final: las ganan los dos finalistas. Hasta 1970 no había conferencias y era casi siempre la final de división; en 1947, 1948 y 1950, no). `n_seasons`, `n_playoffs` y el balance de todas sus temporadas regulares (`w`, `l`, `win_pct`, con la temporada en curso tal y como esté) y de sus playoffs (`playoff_w`, `playoff_l`; `null` si nunca los jugó) |
| `GET /franchises/{team_abbr}` | F4 | una franquicia, con cualquiera de las abreviaturas que ha tenido (`OKC` o `SEA`; una que no existe → `404`): lo mismo que en la lista, más `seasons[]` y `awards[]`, de la temporada más reciente a la primera. Cada temporada, con su balance, sus puestos y hasta dónde llegó: `last_series` es la última serie de playoffs que jugó (ronda, rival, si la ganó y resultado; `null` si no los jugó, y `played_play_in` dice si cayó en el play-in). Baltimore 1955 no tiene balance: se retiró y sus partidos se anularon. `awards[]`: los premios (`kind`: los de `/award-winners`), los quintetos (`all_nba`, `all_defense` y `all_rookie`, con su `team_number`) y el `all_star` de los que jugaban con ella. Los que se votan por la temporada regular salen en todas las franquicias con las que la jugó el premiado, y `teams[]` las dice (Mutombo, mejor defensor de 2001: ATL y PHI); el MVP de las Finales y el All-Star, solo en la del equipo con el que estaba entonces (`fact_all_star.team_abbr`) |
| `GET /franchises/{team_abbr}/leaders/{season_type}` y `GET /franchises/{team_abbr}/leaders/{season_type}/{stat}` | F4 | los líderes de la franquicia, con las mismas estadísticas, campos y reglas que `/career-leaders`: los cinco primeros de cada una o la lista completa de una, paginada. Solo cuenta lo que hizo cada jugador con ella, con cualquiera de sus nombres (de un traspasado, sus partidos con ese equipo); `g`, `n_seasons`, `first_season` y `last_season`, también. `since` es la primera temporada en la que la liga registra la estadística, aunque la franquicia sea posterior |
| `GET /draft/{season}` | F4 | el draft de ese año (el de 2003, al acabar la temporada 2002-03), con `previous` y `next` (el draft anterior y el siguiente que existen; `null` si no hay) y `years` (todos los drafts con datos, del más reciente al primero, para elegir uno). Elecciones por ronda y número; las que BBRef no numera (parte de 1947-1949 y 1952-1953) van al final de su ronda con `overall_pick: null`, y las 17 de 1949 sin ronda, al final del draft con `round: null`. `player_id` nulo si no tiene ficha: no jugó en la NBA/BAA o es un novato que aún no la tiene (Bilodeau, draft de 2026). Números y orden de BBRef: en algún draft antiguo no coinciden con el número oficial de la NBA que da `/players/{player_id}` (Cousy 1950). `team_season`: la temporada siguiente al draft (la del debut de los elegidos) o, si el equipo ya no existía, la del draft; `null` si ninguna (2026 `CHA`, una abreviatura errónea de la fuente). Sin draft ese año → `404` |
| `GET /award-winners?award=roy&season=2000` | F4 | ganadores reales de `mvp`, `finals_mvp` (MVP de las Finales, desde 1969), `dpoy`, `roy`, `smoy`, `mip` y `clutch_poy` (otro → `422`), con su cuota de voto (`award_share`, `null` si no consta) y votos al primer puesto (`first_place_votes`), los dos siempre `null` en `finals_mvp` (BBRef no recoge su votación); filtros opcionales. De la temporada más reciente a la primera y, en cada una, en ese orden de premios; con empate, los dos (mejor novato de 2000). `teams[]`: sus equipos de esa temporada regular en orden, nunca `TOT` (Mutombo 2001: ATL y PHI); en `finals_mvp`, el equipo con el que jugó la final (el campeón, salvo Jerry West en 1969: LAL). `runners_up[]`: el 2.º y el 3.º de esa votación (`rank`, `player_id`, `player_name`, `teams[]` y `first_place_votes`, como los del ganador), por puesto y nombre; los empatados comparten puesto y se saltan los siguientes, como en BBRef (DPOY 1983: cuatro 3.º; MIP 2010: tres 2.º y ningún 3.º; con el empate de 2000 en el 1.º, Lamar Odom es 3.º); vacía en `finals_mvp`, si solo consta el ganador (mejor novato hasta 1963, sexto hombre de 1983) y si nadie más recibió votos (mejor novato de 1970, 1984 y 1990). Mejor novato desde 1948 como lo recoge BBRef (la NBA lo entrega desde 1953). No es `/awards/{award}/{season}`, que será el ranking del modelo |
| `GET /selections/{kind}?season=2016` | F4 | los elegidos de una temporada: `kind ∈ {all_nba, all_defense, all_rookie, all_star}` (otro → `422`); sin `season`, la última con datos; `404` si esa temporada no la tiene (All-Star de 1999). `groups[]`: un grupo por quinteto (`team_number`: 1, 2, 3) o por equipo del All-Star (`all_star_team`: `East`, `West` o los de esos años, como `Team LeBron`), con `players[]` (`position` G/F/C si consta, `teams[]` como en `/award-winners`). `previous`, `next` y `years[]`, como en `/draft`. `all_nba` incluye los quintetos de la BAA (1947-1949). Con empate en la votación hay quintetos de 6 o 7. All-Star: todos los elegidos, también los que causaron baja y sus sustitutos (`fact_all_star.replaced` no los distingue igual todos los años, así que no sale). Falta en los datos el segundo quinteto de rookies de 1989 |
| `GET /awards/{award}/{season}?weight_stats=0.7` | F2, F3 | `award ∈ {mvp, dpoy}`, `season ≥ 1974`, `weight_stats ∈ {0.0, 0.1, …, 1.0}` (otro valor → `422`). Top 25 para ese reparto de pesos (la web muestra 10) y, al lado, la votación real cuando existe (DPOY: desde 1983). Traspasados: estadística `TOT` y `teams[]` con sus equipos reales (Durant 2023: BRK y PHO), nunca un enlace a `TOT` |
| `GET /whatif/scenarios` | F6 | escenarios con `available` y `unavailable_reason` (p. ej. Lillard por Curry en 2020 y 2021: sin playoffs de GSW) |
| `GET /archetypes?season=2016` | F7 | puntos del mapa de arquetipos |
| `POST /chat` | F5 | `{"messages": [...]}` → respuesta del agente en streaming, con las herramientas MCP que usa y sus argumentos («Chat», más abajo). `503` si el servidor no tiene clave del LLM; `429` con `Retry-After` si se pasa de los topes; `413` si ocupa más de 250.000 bytes |

## Ejemplo de respuesta: `GET /games?date=2007-11-14`

```json
{
  "items": [
    {"game_id": "0020700104", "season": 2008, "season_type": "regular", "game_date": "2007-11-14",
     "home": {"team_abbr": "TOR", "franchise_id": 1610612761, "pts": 88},
     "away": {"team_abbr": "UTA", "franchise_id": 1610612762, "pts": 92},
     "series_id": null, "series_game_number": null, "game_label": null}
  ],
  "total": 13
}
```
(Respuesta real con `limit=1`. `tests/test_api.py` comprueba que este ejemplo cumple el esquema.)

## Chat (F5)

`POST /chat` responde con el agente de `src/agent/` (T-24), que consulta los datos solo con las herramientas MCP de abajo.

**Petición**: la conversación entera, porque el servidor no guarda nada; se responde al último mensaje. Otra cosa → `422`.

```json
{"messages": [{"role": "user", "content": "¿Quién fue el MVP de las Finales de 2016?"},
              {"role": "assistant", "content": "LeBron James, con los Cleveland Cavaliers."},
              {"role": "user", "content": "¿Y cuántas veces lo ha ganado?"}]}
```

Entre 1 y 20 mensajes, el último del usuario; los del usuario, hasta 2.000 caracteres; los del asistente, hasta 12.000; y
la conversación, hasta 40.000. Si se alarga, el cliente quita los más antiguos. En los `422` de esta ruta, `input` es
siempre `null`: lo que se envió no se repite.

**Respuesta**: Server-Sent Events (`text/event-stream`), un objeto JSON en cada `data:`. `EventSource` del navegador solo
hace `GET`: hay que leerla con `fetch`. Las líneas que empiezan por `:` son avisos de que sigue viva y se ignoran.

| `type` | Campos | Qué es |
|---|---|---|
| `text` | `delta` | un trozo de texto (Markdown). El de antes de un `tool_call` es lo que cuenta mientras busca; la respuesta es el de después del último |
| `tool_call` | `id`, `name`, `arguments` | empieza una consulta. Puede haber varias a la vez |
| `tool_result` | `id`, `ok` | acaba; con `ok: false` no dio el dato y el agente decide cómo seguir |
| `done` | `model`, `input_tokens`, `cached_tokens`, `output_tokens` | la respuesta está completa |
| `error` | `code`, `message` | no hay respuesta o está a medias. `busy`: vale la pena reintentar; `unavailable`: no (sin saldo, clave no válida); `incomplete`: demasiado larga o complicada. `message` se puede enseñar tal cual |

El último evento siempre es `done` o `error`; si no llega ninguno, se cortó la conexión. Si el cliente la cierra, el agente
para: se cortan la llamada al LLM y las consultas pendientes. La lectura de Gold que ya haya empezado termina, como en
cualquier otra ruta de la API; la más lenta tarda unas dos décimas de segundo.

**Topes**, para acotar el gasto: por cliente (su IP), 6 preguntas por minuto (`NBA_CORTEX_CHAT_PER_MINUTE`) y 50 al día
(`NBA_CORTEX_CHAT_PER_CLIENT`); entre todos, 200 al día (`NBA_CORTEX_CHAT_PER_DAY`). Se cuentan en memoria. En cada
pregunta, 8 llamadas al LLM y 20 consultas; a los 60 segundos deja de consultar y responde con lo que tiene, y a los 120
se corta (`incomplete`).

**LLM**: GPT-6 Luna de OpenAI (`gpt-6-luna`), que se elige con `NBA_CORTEX_LLM_MODEL` y `NBA_CORTEX_LLM_EFFORT` y cuya clave
se lee de `OPENAI_API_KEY` (README). Es lo único que depende del proveedor y está en `src/agent/openai_llm.py`. A OpenAI
van la conversación y las respuestas de las herramientas, con `store: false`. En el registro de la API queda de cada
pregunta el modelo, el resultado (`cortado` si el cliente se fue), los segundos, las llamadas, los tokens y las
herramientas; nunca la pregunta ni la respuesta.

**Examen**: `python -m src.agent.evaluation` hace 22 preguntas con respuesta conocida y gasta saldo; sirve para comparar
modelos o cambios en las instrucciones (`src/agent/prompt.py`).

## Herramientas MCP (F5)

El servidor MCP (`src/mcp_server/`, FastMCP; T-23 y T-24) expone las consultas de la API como herramientas de solo lectura con
argumentos tipados. Llama a la API dentro de su propio proceso (no hace falta tenerla arrancada), así que hereda su
validación, su SQL parametrizado y Gold en solo lectura: no hay SQL en el servidor ni ninguna herramienta que lo reciba.

| Herramienta | Ruta de la API | Qué cambia para el modelo |
|---|---|---|
| `search_player(name, limit=10)` | `/players` | máximo 25 |
| `player_profile(player_id)` | `/players/{player_id}` | ficha y palmarés, sin estadísticas |
| `player_career(player_id, season_type)` | `/players/{player_id}` | la carrera y una línea por temporada con 16 datos; `season_complete` de la última |
| `player_season_stats(player_id, season, season_type)` | `/players/{player_id}` | todas las estadísticas de una temporada, con `season_complete` |
| `games_on_date(date)` | `/games` | sin partidos ese día, los días más cercanos con partidos; después del último día cargado, error (no se sabe si los hubo) |
| `game_box_score(game_id)` | `/games/{game_id}` | el partido entero, tal cual |
| `champions()` | `/seasons` | campeón y final de cada temporada |
| `season_standings(season)` | `/seasons/{season}` | |
| `team_season(team_abbr, season)` | `/teams/{team_abbr}/{season}` | |
| `season_leaders(season, stat, per, season_type, limit=10)` | `/leaders/{season}` | máximo 50; con `season_complete` |
| `career_leaders(stat, season_type, team_abbr, limit=10)` | `/career-leaders/{season_type}/{stat}` o, con equipo, `/franchises/{team_abbr}/leaders/{season_type}/{stat}` | máximo 50 |
| `season_records(stat, season_type, limit=10)` | `/season-highs/{season_type}/{stat}` | máximo 50 |
| `game_records(stat, season_type, limit=10)` | `/game-highs/{season_type}/{stat}` | máximo 50 |
| `franchises()` | `/franchises` | una línea por franquicia, con cuántos títulos tiene en vez de cuáles |
| `franchise_history(team_abbr)` | `/franchises/{team_abbr}` | balance y última serie de cada temporada, sin los premios; `season_complete: false` en la que está en curso |
| `franchise_awards(team_abbr, award)` | `/franchises/{team_abbr}` | un solo premio, quinteto o All-Star, agrupado por jugador; con los mismos avisos (`note`) que `award_winners` y `season_selections` |
| `playoff_bracket(season)` | `/playoffs/{season}` | series sin sus partidos |
| `playoff_series(series_id)` | `/playoffs/{season}` y `/playoffs/series/{series_id}/players` | los partidos y los promedios de una serie |
| `playoff_odds(season, from_game)` | `/playoffs/{season}/odds` | `p_win` por el nombre de la ronda; en 1954, aviso (`note`): en la liguilla es la probabilidad de pasar de fase |
| `award_winners(award, season)` | `/award-winners` | al menos uno de los dos; sin `season`, sin votos ni 2.º y 3.º; con mejores novatos de antes de 1953, aviso (`note`; también en `player_profile`) |
| `season_selections(kind, season)` | `/selections/{kind}` | sin la navegación entre temporadas; en `all_rookie` de 1989, aviso (`note`) de que falta el segundo quinteto |
| `draft(year, round_number)` | `/draft/{season}` | se puede pedir una sola ronda (hasta 1988 eran muchas: 30.000 caracteres el de 1970) |
| `search_notes(topic)` | ninguna | el RAG: las cuatro fichas de `docs/glosario.md` que más se parecen (`src/mcp_server/notes.py`) |

- En todas: sin `franchise_id` ni `nba_person_id` (ninguna herramienta los pide) y con cuatro decimales, para ocupar
  menos contexto. Los nombres de los campos son los de la API.
- Un `404`, `422` o `503` de la API llega al modelo como error de la herramienta, con su motivo; de un `500` solo sabe
  que ha fallado. Si los argumentos no son válidos, el error dice cuál y por qué, sin repetir lo que se envió: ni valores
  ni nombres de argumentos inventados (podrían colar instrucciones en la respuesta).
- `award_ranking` (MVP y DPOY sin votantes, T-20 y T-21) y `series_importance` (T-22) se añaden cuando exista su ruta en
  la API.
- `search_notes` busca por parecido de las palabras (TF-IDF de grupos de letras), sin otro servicio ni otro modelo. Para que
  el agente sepa explicar algo nuevo, se añade un apartado `###` a `docs/glosario.md`.

Arranque por stdio: lo lanza el cliente MCP. En Claude Code, desde la raíz del proyecto:
`claude mcp add nba-cortex -- .venv/Scripts/python.exe -m src.mcp_server`. Usa las mismas variables opcionales que la API
(`NBA_CORTEX_GOLD_DB`, `NBA_CORTEX_ML_DIR`) y, como ella, mantiene Gold abierto: hay que cerrarlo antes de reconstruirlo.
