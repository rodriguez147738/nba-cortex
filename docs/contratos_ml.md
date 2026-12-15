# Contrato de ML — entradas y salidas

Qué lee y qué escribe `src/ml/` (Codex). La API (Claude) y la web (Antigravity) solo dependen de las **salidas**
descritas aquí; cambiarlas exige una PR revisada por Claude. Funcionalidades y métodos: `docs/producto.md`.

## Reglas

- **Entrada**: solo Gold (`data/gold/nba_cortex.duckdb`, `read_only=True`). Si falta una columna, se pide en
  `docs/TAREAS.md`; ML no toca Silver ni Gold.
- **Salida**: ficheros Parquet en `data/ml/<modelo>/` (no versionados, regenerables con `python -m src.ml.<modelo>`).
  La API los registra como vistas de DuckDB. Cada fichero lleva `model_version` (cadena, p. ej. `mvp-2027.01.05`).
- **Reproducibilidad**: semilla fija (`random_state=42`) y el comando que regenera cada salida en el docstring del módulo.
- **Temporada en curso**: se puede predecir (`season_complete = false`) pero nunca entrena ni evalúa.
- Cada salida tiene su contrato Pandera en `src/ml/schemas.py` y tests en `tests/test_ml_*.py`.
- **Todas** las salidas llevan `model_version`.

## Sin información del futuro (obligatorio)

Una variable solo vale si se conocía **antes** de lo que se predice:
- **Partidos de temporada regular**: solo agregados de los partidos anteriores a esa fecha (acumulados o ventanas
  móviles), nunca la temporada completa ni los puestos finales (`conference_rank`, `league_rank`, `w`, `l`).
- **Partidos de playoffs**: la temporada regular completa sí vale (acabó antes), más los partidos de playoffs ya
  jugados de esa temporada.
- **Totales de equipo reconstruidos**. En `team_strength(as_of=...)` y en todo pronóstico de la misma temporada
  (incluidos play-in y playoffs), se tratan como nulas las celdas de `fact_team_game` marcadas en
  `filled_from_players` para `fga`, `fg3a`, `fta`, `orb`, `drb`, `trb`, `ast`, `stl`, `blk` y `pf`.
  Su validación depende del cierre de temporada. Los anotados recuperados (`fg`, `fg3`, `ft`) se validan
  en el propio partido y se conservan. Se filtra antes de calcular posesiones, medias y diferencias.
- **Prohibido como variable**: `series_id` (contiene al ganador: `2018-R3-GSW-HOU`), `fact_playoff_series`
  (resultado, `games`, fechas de fin) y cualquier columna del propio partido (marcador, `home_win`).
- **Ausencias**: Gold no guarda cuándo se comunicó cada baja, así que la ausencia de un partido **nunca** es
  variable de ese mismo partido. Solo valen las de partidos anteriores: "baja conocida" = el jugador faltó al partido
  anterior de su equipo por `category ∈ {injury_illness, suspension, personal, not_with_team}` (la categoría manda
  sobre el estado: `inactive/unknown` o `coach_decision` no cuentan).
- **Dos modos de simulación** (decisión de producto):
  1. *Desde el inicio* (de los playoffs o de una serie): bajas conocidas antes del primer partido; ningún resultado fijado.
  2. *Desde un partido concreto* (p. ej. partido 6 de la final del Oeste de 2018): se fijan los resultados ya jugados
     y las bajas conocidas a esa fecha. Así se compara Chris Paul lesionado (lo real) con Chris Paul sano en los
     partidos 6 y 7.
- Los tests de `tests/test_ml_*.py` comprueban, con un partido sintético, que cambiar un dato posterior a la fecha
  (incluidas las ausencias del propio partido) no cambia la predicción.

## Variables comunes (`src/ml/features.py`)

| Función | Grano | Contenido |
|---|---|---|
| `team_strength(season, as_of=None)` | equipo-temporada | % victorias, SRS, ratings ofensivo/defensivo y ritmo, estandarizados dentro de la temporada. Con `as_of` (fecha), solo con los partidos anteriores |
| `player_impact(season)` | jugador-temporada regular | índice de impacto con las variables de su época (`dim_season.era`), z-score dentro de la temporada. Jugadores traspasados: la fila `TOT` |
| `player_defense(season)` | jugador-temporada regular (1974+) | índice defensivo (DBPM, DWS, robos y tapones por 100, % rebote defensivo) |

**Jugadores traspasados (MVP/DPOY)**: estadística de la fila `TOT`; la parte de clasificación es la media de la de
cada equipo ponderada por partidos jugados con él (Durant 2023: BRK y PHO).

## Salidas

### `data/ml/game_model/predictions.parquet` (F1)
`game_id, season, season_type, home_franchise_id, away_franchise_id, p_home_win, model_version`
— una fila por partido; validación temporal (cada temporada se predice con un modelo entrenado en las anteriores) y
variables solo anteriores al partido (ver «Sin información del futuro»).

**`game-logit-v4`** guarda la probabilidad logística de victoria local. Solo los partidos de 1947
llevan `neutral-sin-historia` con 0,5 de relleno. Se excluyen de la evaluación y no deben mostrarse
como pronósticos. XGBoost solo se ajusta como referencia en el informe comparativo.

#### Nueve diferencias local menos visitante

Los cortes excluyen el día completo del partido. El modelo de partido prescinde de los totales de
tiro, rebotes y demás estadísticas de equipo reconstruidas. `team_strength(as_of=...)` conserva
sus ratings y el filtro de procedencia de Gold para F2 y F3.

- **`srs`** ajusta el margen de la regular por los rivales y añade diez partidos de margen cero
  ante un rival medio. El SRS de `team_strength` conserva su definición original.
- **`balance`** suma las victorias menos la mitad de los partidos de regular y divide por
  el número de partidos más diez. **`prior`** multiplica el margen medio de la regular anterior
  completa por 10 y divide por el mismo denominador. Vale cero sin fila previa para ese
  `franchise_id`. Esto incluye a NOH en 2003 porque CHH de 2002 tiene otro identificador.
- **`po_margin`** divide el margen acumulado de playoffs por los partidos de esa fase más diez.
  **`recent_margin`** promedia el margen de los últimos diez partidos de liga o los disponibles
  si hay menos. Vale cero en play-in y playoffs.
- **`rest`** cuenta días libres desde el partido anterior, con máximo de tres y tres al inicio.
  **`back_to_back`** indica si el equipo jugó ayer.
- **`absences`** cuenta las bajas conocidas en el partido anterior según las cuatro categorías
  del contrato. **`rotation`** suma los ocho mayores valores disponibles de esa lista, que incluye
  a quienes jugaron y a los ausentes registrados. Descanso, decisión técnica, motivo desconocido
  y `other` cuentan como disponibles. Ambas variables se usan desde E3. Sin lista comparable
  se anula la diferencia de rotación. Un traspaso, lesión o regreso puede tardar un encuentro
  en aparecer en la lista.

El valor del jugador sigue su `nba_person_id` aunque cambie de equipo. Para cada partido de regular
se calcula **EFF = PTS + TRB + AST + STL + BLK − (FGA − FG) − (FTA − FT) − TOV**.
El valor es **(suma de EFF de la regular actual + 10 × EFF media de la regular anterior) /
(partidos con EFF de la regular actual + 10)**. Solo se usa la campaña inmediatamente anterior
si está completa. Si falta o el jugador no tiene datos, su media vale cero. Los partidos de
play-in y playoffs pueden actualizar la lista, pero su producción queda fuera de ambas sumas.

#### Ventaja local y validación temporal

La fuerza simétrica es la semidiferencia entre los logits de ambos sentidos del cruce.
La probabilidad es `sigmoid(fuerza + logit(home_rate) + δ_fase)`.

- `home_rate` cuenta partidos de regular previos al día del encuentro con peso 1 y los de la última
  regular completa con peso 0,25. Se añade una victoria y una derrota de partida. El peso 0,25
  se eligió examinando 2021–2026, por lo que ese período es una comprobación retrospectiva.
- Antes de predecir cada temporada se ajusta un intercepto por máxima verosimilitud para regular
  y otro para playoffs. Se usan los logits **sin corregir y fuera de muestra** de esa fase en las
  últimas 20 temporadas completas anteriores. Sin observaciones de ambas clases el ajuste es cero.
  El play-in usa el ajuste de regular y no interviene en la estimación de ninguno de los dos.
- La burbuja (temporada 2020 desde el 30 de julio de 2020) se excluye de la tasa y del ajuste
  de los interceptos. En esos partidos se fija `home_rate = 0,5` y `δ = 0`.

#### Experimentos de rotación en playoffs

En los 2.440 partidos de playoffs de E3 (1997–2026) se probaron dos diferencias adicionales
local menos visitante, activas solo en playoffs. En cada corte se reentrenó la logística y se
reestimaron los interceptos con la misma validación temporal que v4.

- **Concentración**. Entre los ocho disponibles con mayor valor de la lista anterior, se divide
  la suma de las dos mejores EFF suavizadas por la suma de las ocho. Para esta proporción se
  truncan a cero los valores negativos. Si falta un denominador válido, la diferencia vale cero.
- **Experiencia**. Suma de minutos de playoffs de esos ocho jugadores en todas las temporadas
  completas anteriores, por `nba_person_id`. Sin minutos registrados se asigna cero.

| Variante | Brier | Δ Brier frente a v4 | IC95 de Δ Brier |
|---|---:|---:|---:|
| v4 | 0,212818 | 0 | — |
| Concentración | 0,212857 | +0,000039 | [−0,000728, +0,000901] |
| Experiencia | 0,212913 | +0,000095 | [−0,000799, +0,000994] |
| Ambas | 0,213028 | +0,000210 | [−0,001080, +0,001681] |

IC95 percentil con 2.000 remuestreos pareados por temporada, semilla 42. Cada partido pesa igual.
Los tres intervalos incluyen cero. El simulador utiliza las nueve variables de v4.

### `data/ml/playoff_sim/odds.parquet` (F1, F6)
`season, scenario_id, mode, from_game_id, team_abbr, p_round1, p_round2, p_conf_finals, p_finals, p_champion, n_sims, model_version`
— `scenario_id = 'base'` para la simulación normal; los *what-if* usan otro `scenario_id` (ver `scenarios.parquet`).
`mode ∈ {start, from_game}`; `from_game_id` solo en el modo `from_game`. Las rondas que no existían esa temporada
(cuadros de 2 o 3 rondas antes de 1984, byes) tienen probabilidad nula, no 0; `p_round1` es la probabilidad de
superar la primera ronda que juegue el equipo.

Se regenera con `python -m src.ml.playoff_sim`. Versión `playoff-sim-v1+game-logit-v4`, escenario
`base`, 10.000 simulaciones vectorizadas por corte, semilla 42. Se incluyen 1948–2026. A 1947 le
falta un ajuste anterior y a 2027 un cuadro. T-30 añadirá las variantes de plantilla.

#### Cortes y campos

- `start` toma el inicio de los playoffs, con `from_game_id` nulo. `from_game` genera una fila por
  equipo del cuadro para cada partido real, incluidos los equipos ya eliminados. Fija las victorias
  de fechas estrictamente anteriores. Todos los encuentros del mismo día comparten corte.
- `p_round1` mide la probabilidad de superar la primera fase que el equipo disputa. `p_round2`
  mide la de ganar también la segunda ronda previa a la final de conferencia. Se deja nula si el
  equipo entra directamente en semifinales de conferencia o más tarde.
- `p_conf_finals` es la probabilidad de llegar a la final de conferencia o división. Coincide con
  `p_round2` en un cuadro moderno y con `p_round1` al entrar en semifinales. Es nula para quien
  accede directamente a la final de conferencia por exención. `p_finals` mide el acceso a la Final
  y `p_champion` la probabilidad de título. Por corte suman dos y uno, respectivamente.
- Para una **serie aislada** se usa `series_at` con la serie elegida y el inicio de J1 o el ID
  del partido de corte. El notebook muestra ambos horizontes. En el Oeste de 2018, J6
  (`0041700316`) empieza con HOU 3–2 GSW. Gold registra la ausencia de Chris Paul en J6,
  por lo que entra en un nuevo corte de J7. La simulación iniciada en J6 usa la lista de J5.

#### Modelo y cuadro

`Matchups.load(con).at(season, cutoff)` devuelve el ajuste de esa temporada, el estado de todos
los equipos y `probability(local, visitante, fase)`. Acepta abreviaturas de esa temporada. La fase
por defecto es `playoffs`. La logística usa el escalador, coeficientes e interceptos por fase del
mismo ajuste de v4. Para 2020 desde el 30 de julio la tasa es 0,5 y se omite el intercepto de localía.

Los cruces del cuadro histórico determinan las ramas, las exenciones y la ronda. Cada plaza
posterior se sustituye por todos los equipos que podrían llegar a ella. Los resultados reales
solo fijan partidos anteriores al corte. El orden de los identificadores de serie, su duración
y el ganador final quedan fuera de las variables del modelo.

- Se congela el estado del corte, incluidos `po_margin`, `rotation` y `absences`, durante todo el
  recorrido. Cada simulación actualiza victorias, clasificados y localía. Para un cruce ya
  determinado se usa la fecha y sede programada del próximo partido. Después ambos equipos
  tienen el mismo descanso. Sin calendario, las diferencias de descanso y de `back_to_back`
  valen cero. En los cruces hipotéticos abre el equipo con mejor porcentaje de victorias
  de regular al corte. En empate se usa el orden de abreviaturas como aproximación.
- Localía 1–1–1 al mejor de tres, 2–2–1 al mejor de cinco y 2–2–1–1–1 al mejor de siete.
  En las Finales de 1985–2013 rige 2–3–2. Los cuadros de 1948 y 1950 tienen ramas asimétricas.
  En 1954 se simulan dos grupos de tres a ida y vuelta y pasan los dos primeros por victorias,
  con el orden de regular como desempate. Se completa por simulación la vuelta ROC–MNL
  ausente de Gold. Los once encuentros registrados sí se fijan al superar sus fechas.
- La validación comprende 903 eliminatorias desde J1. La liguilla de 1954 se evalúa únicamente
  dentro del cuadro. Para contrastar con Claude se congelan también las diferencias de descanso
  de J1 en 420 series de E3 (1997–2025 salvo la burbuja). La muestra completa incluye las 450
  series, identificando J1 por fecha e ID para incorporar 2026.
- En los 507 partidos de playoffs de 2021–2026, el sesgo local de v4 es +2,13 pp. Con diez
  temporadas para δ de playoffs baja a +0,87 pp. En E3 el cambio de Brier es +0,000052
  (IC95 de −0,000422 a +0,000508). La ventana de producción sigue siendo de veinte temporadas.

### `data/ml/playoff_sim/scenarios.parquet` (F6)
`scenario_id, season, description, changes_json, available, unavailable_reason, model_version` — p. ej.
`cp3_2018_wcf`, `lillard_for_curry_2016`. `available = false` cuando el escenario no tiene cuadro real sobre el que
simular (Lillard por Curry en 2020 y 2021: GSW no jugó los playoffs; ver docs/producto.md F6).

### `data/ml/awards/mvp.parquet` y `dpoy.parquet` (F2, F3)
`season, player_id, team_abbr, weight_stats, weight_standings, individual_score, standings_score, combined_score, rank, model_version`
— `weight_stats ∈ {1.0, 0.9, …, 0.0}`, `weight_standings = 1 - weight_stats`; `season ≥ 1974`; top 25 por
temporada y peso (la web muestra el top 10). `team_abbr = 'TOT'` para los traspasados.

### `data/ml/series_importance/player_series.parquet` (F8)
`series_id, season, nba_person_id, player_id, team_abbr, games, minutes, importance, importance_share, model_version`
— una fila por jugador que jugó la serie, clave `series_id, nba_person_id` (`player_id` solo puede ser nulo
en la temporada en curso: novatos que BBRef aún no tiene). `importance_share` suma 1 por equipo y serie. Solo series con box score
individual. Minutos desconocidos (3.286 actuaciones, casi todas de 1947 a 1969): la importancia no se ajusta por
minutos y `minutes` es nulo.

### `data/ml/series_importance/series.parquet` (F8)
`series_id, season, games, games_with_box, coverage, series_difficulty, model_version` — una fila por cada una de
las 914 series. `coverage ∈ {full, partial, none}`: hoy 889 `full` y 25 `none` (p. ej. todas las de 1948), que no
tienen filas en `player_series`. `partial` queda definido para box scores incompletos que aparezcan en el futuro.

### `data/ml/series_importance/title_runs.parquet` (F8)
`season, team_abbr, nba_person_id, player_id, weighted_importance, series_with_data, rank, model_version` — solo el
campeón de cada temporada completa; `series_with_data` dice cuántas series de su camino tenían box score.

### `data/ml/similarity/neighbors.parquet` (F7)
`season, player_id, rank, neighbor_season, neighbor_player_id, similarity, model_version` — 10 vecinos por
jugador-temporada (`qualified_500_min`), comparando solo variables existentes en las dos temporadas.

### `data/ml/archetypes/clusters.parquet` (F7)
`season, player_id, cluster_id, cluster_name, x, y, model_version` — `x, y` = proyección 2D para el mapa.
