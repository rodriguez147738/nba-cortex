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
- **Prohibido como variable**: `series_id` (contiene al ganador: `2018-R3-GSW-HOU`), `fact_playoff_series`
  (resultado, `games`, fechas de fin) y cualquier columna del propio partido (marcador, `home_win`).
- **Ausencias**: solo cuentan como baja conocida las de `category ∈ {injury_illness, suspension, personal,
  not_with_team}` o `status = inactive`; `coach_decision` y `unknown` se conocen después del partido y no son
  variable. Para el simulador, las bajas se fijan al inicio de cada serie con lo que había en el partido anterior.
- Los tests de `tests/test_ml_*.py` comprueban, con un partido sintético, que cambiar un dato posterior a la fecha
  no cambia la predicción.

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

### `data/ml/playoff_sim/odds.parquet` (F1, F6)
`season, scenario_id, team_abbr, p_round1, p_round2, p_conf_finals, p_finals, p_champion, n_sims, model_version`
— `scenario_id = 'base'` para la simulación normal; los *what-if* usan otro `scenario_id` (ver `scenarios.parquet`).

### `data/ml/playoff_sim/scenarios.parquet` (F6)
`scenario_id, season, description, changes_json, available, unavailable_reason, model_version` — p. ej.
`cp3_2018_wcf`, `lillard_for_curry_2016`. `available = false` cuando el escenario no tiene cuadro real sobre el que
simular (Lillard por Curry en 2020 y 2021: GSW no jugó los playoffs; ver docs/producto.md F6).

### `data/ml/awards/mvp.parquet` y `dpoy.parquet` (F2, F3)
`season, player_id, team_abbr, weight_stats, weight_standings, individual_score, standings_score, combined_score, rank, model_version`
— `weight_stats ∈ {1.0, 0.9, …, 0.0}`, `weight_standings = 1 - weight_stats`; `season ≥ 1974`; top 25 por
temporada y peso (la web muestra el top 10). `team_abbr = 'TOT'` para los traspasados.

### `data/ml/series_importance/player_series.parquet` (F8)
`series_id, season, nba_person_id, player_id, team_abbr, games, games_with_box, minutes, importance, importance_share, series_difficulty, coverage, model_version`
— clave `series_id, nba_person_id` (`player_id` puede ser nulo: 434 actuaciones de playoffs sin cruce, T-05).
`importance_share` suma 1 por equipo y serie. Cobertura (revisión de Codex):
- `coverage = 'full'` si todos los partidos de la serie tienen box score individual; `'partial'` si falta alguno
  (se calcula con los que hay); `'none'` si no hay ninguno (25 series, p. ej. 1948): fila sin `importance`.
- Minutos desconocidos (3.286 actuaciones de playoffs, casi todas de 1947 a 1969): la importancia no se ajusta por
  minutos y `minutes` es nulo.

### `data/ml/series_importance/title_runs.parquet` (F8)
`season, team_abbr, nba_person_id, player_id, weighted_importance, series_with_data, rank, model_version` — solo el
campeón de cada temporada completa; `series_with_data` dice cuántas series de su camino tenían box score.

### `data/ml/similarity/neighbors.parquet` (F7)
`season, player_id, rank, neighbor_season, neighbor_player_id, similarity, model_version` — 10 vecinos por
jugador-temporada (`qualified_500_min`), comparando solo variables existentes en las dos temporadas.

### `data/ml/archetypes/clusters.parquet` (F7)
`season, player_id, cluster_id, cluster_name, x, y, model_version` — `x, y` = proyección 2D para el mapa.
