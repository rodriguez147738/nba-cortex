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
  (resultado, `games`, fechas de fin), `fact_player_playoff_on_off` de la misma temporada (es de los playoffs completos:
  ni para predecirlos ni para sus premios) y cualquier columna del propio partido (marcador, `home_win`).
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

Se regenera con `python -m src.ml.playoff_sim`. Versión `playoff-sim-v2+game-logit-v4`, escenario
`base`, 10.000 simulaciones vectorizadas por corte, semilla 42. Se incluyen 1948–2026. A 1947 le
falta un ajuste anterior y a 2027 un cuadro. T-30 añadirá las variantes de plantilla.

#### Cortes y campos

- `start` toma el inicio de los playoffs, con `from_game_id` nulo. `from_game` genera una fila por
  equipo del cuadro para cada partido real, incluidos los equipos ya eliminados. Fija las victorias
  de fechas estrictamente anteriores. Todos los encuentros del mismo día comparten corte.
- `p_round1` mide la probabilidad de superar la primera fase que el equipo disputa. `p_round2`
  mide la de ganar también la segunda ronda previa a la final de conferencia. Se deja nula si el
  equipo entra directamente en semifinales de conferencia o más tarde.
- **API y web**. En cuadros modernos, `p_round2` repite `p_conf_finals`. Ambas miden el acceso
  a la final de conferencia. Mostradlo como un solo hito. Al entrar en semifinales de conferencia
  por exención, `p_conf_finals` coincide con `p_round1`. Si el equipo entra directamente en la final
  de conferencia o división, `p_conf_finals` es nula aunque la plaza esté garantizada. El nulo
  indica que se omitió la ronda y debe conservarse al servir o presentar los datos.
  `p_finals` mide el acceso a la Final y `p_champion` la probabilidad de título. Por corte suman
  dos y uno, respectivamente.
- Para una **serie aislada** se usa `series_at` con la serie elegida y el inicio de J1 o el ID
  del partido de corte. El notebook muestra ambos horizontes. En el Oeste de 2018, J6
  (`0041700316`) empieza con HOU 3–2 GSW. **Para T-30** el escenario `base` incluye a Chris Paul.
  Gold registra su baja en J6 y carece de la hora del anuncio. Antes de J6 se conoce la lista de
  J5 y la baja solo entra en el corte de J7. El escenario «real» de F6 debe excluir explícitamente
  a Paul en el corte de J6.

#### Modelo y cuadro

`Matchups.load(con).at(season, cutoff)` devuelve el ajuste de esa temporada, el estado de todos
los equipos y `probability(local, visitante, fase)`. Acepta abreviaturas de esa temporada. La fase
por defecto es `playoffs`. La logística usa el escalador, coeficientes e interceptos por fase del
mismo ajuste de v4. Para 2020 desde el 30 de julio la tasa es 0,5 y se omite el intercepto de localía.

Los cruces del cuadro histórico determinan las ramas, las exenciones y la ronda. Cada plaza
posterior se sustituye por todos los equipos que podrían llegar a ella. Los resultados reales
solo fijan partidos anteriores al corte. El orden de los identificadores de serie, su duración
y el ganador final quedan fuera de las variables del modelo.

#### Transiciones y listas de v2

`PlayoffHistory.load(con).at(season, cutoff)` prepara dos estados para cada fecha de partido de
playoffs. La serie aislada y el cuadro completo usan las mismas reglas.

1. En el próximo partido de un cruce ya determinado se usa `current`, la lista de v4. Solo se
   ajusta el descanso a la fecha programada si el partido es posterior al corte. La sede es la
   anunciada para ese encuentro.
2. En los partidos siguientes y los cruces hipotéticos se usa `expected`. Desde E3 se reúnen
   quienes jugaron o figuraron como ausentes en las **cinco últimas listas del equipo** antes
   del corte. Se toma el valor más reciente de cada jugador, con la misma fórmula de v4.
   Se retira a quien ya apareció con otra franquicia antes del corte. Una baja de `ABSENCES`
   en la última aparición excluye al jugador de la rotación e incrementa `absences`.
   `rotation` suma los ocho mayores valores disponibles. Las épocas sin listas mantienen v4.
3. En ese segundo estado las diferencias de descanso y `back_to_back` valen cero. El simulador
   mantiene fijos el margen de playoffs, la fuerza y la lista esperada. Las victorias simuladas
   cambian el marcador, los clasificados y las sedes. Un nuevo corte incorpora los partidos
   reales de fechas anteriores. En cruces hipotéticos abre el equipo con mejor porcentaje de
   victorias de regular al corte, con desempate por abreviatura como aproximación.

#### Sedes y cuadros históricos

[playoff_venues.csv](../data/reference/playoff_venues.csv) fija una secuencia completa por
temporada y distancia a la Final (0 para la Final). `L` indica la cancha del local de J1 y
`V` la del rival. La fila sin `branch_team` es el patrón general. Una abreviatura distingue una
rama que tiene otro calendario. En el cuadro se busca entre todas las hojas de la rama para
evitar depender de la identidad del futuro ganador. La simulación nunca construye el patrón
a partir de los partidos de la serie ni de cuántos se disputaron.

La tabla se preparó una vez con los calendarios de Basketball Reference enlazados en `source`.
Incluye la alternancia partido a partido, el 2–3–2 de las Finales de
[1954](https://www.basketball-reference.com/playoffs/NBA_1954.html) y
[1955](https://www.basketball-reference.com/playoffs/NBA_1955.html), el
[1–2–2–1–1 de 1975](https://www.nba.com/news/history-finals-moments-rick-barry-underdog-warriors-sweep-bullets)
y el [cambio del 2–3–2 al 2–2–1–1–1 en 2014](https://pr.nba.com/nba-finals-format-change-2014/).
Cuando falta evidencia de encuentros hipotéticos se prolonga el patrón como aproximación,
por ejemplo en J6 y J7 de la rama de SFW en 1971. Se conserva el formato de
[1948](https://www.basketball-reference.com/playoffs/BAA_1948.html). La única excepción
de sede al contrastar las eliminatorias con Gold es J2 de BOS–CHS (`0044701022`), en Boston
aunque el patrón LVL indica Chicago. Al cortar en ese partido se usa su sede conocida.

Los cuadros de 1948 y 1950 tienen ramas asimétricas. En 1954 se simulan dos grupos de tres a
ida y vuelta y pasan los dos primeros por victorias, con el orden de regular como desempate.
Se completa por simulación la vuelta ROC–MNL ausente de Gold. Los once encuentros registrados
se fijan al superar sus fechas.

#### Validación

- Las 903 eliminatorias se evalúan desde J1. La liguilla de 1954 solo entra en el cuadro.
  La tasa de referencia acumula las victorias del local de J1 en series de temporadas completas
  anteriores desde 1948. Las cinco de 1948 carecen de referencia. El sesgo es prevista menos
  real en puntos porcentuales. El estadístico z usa la suma de resultados menos probabilidades
  dividida por la raíz de la suma de p(1−p). Los contrastes por ronda son exploratorios.
- Para reproducir la referencia de 420 series de E3 (1997–2025 salvo la burbuja) se congela
  todo el estado de J1. La evaluación completa incluye las 450 series de E3, identificando J1
  por fecha e ID para incorporar 2026.
- El pronóstico de campeón en `start` se compara con el reparto uniforme entre los participantes.
  El log-loss es −ln(p del campeón) y el Brier multiclase suma los errores cuadrados de todos
  los equipos. Cada temporada pesa igual. La comparación pareada de v2 y v1 aísla las sedes
  en E0 y E1 y la lista esperada en E3. Los IC95 usan 2.000 remuestreos por temporadas, semilla
  42. Para una probabilidad individual de título, el IC95 de Wilson mide solo ruido Montecarlo.
- En los 507 partidos de playoffs de 2021–2026, el sesgo local de v4 es +2,13 pp. Con diez
  temporadas para δ de playoffs baja a +0,87 pp. En E3 el cambio de Brier es +0,000052
  (IC95 de −0,000422 a +0,000508). La ventana de producción sigue siendo de veinte temporadas.

### `data/ml/playoff_sim/scenarios.parquet` (F6)
`scenario_id, season, description, changes_json, available, unavailable_reason, model_version` — p. ej.
`cp3_2018_wcf`, `lillard_for_curry_2016`. `available = false` cuando el escenario no tiene cuadro real sobre el que
simular (Lillard por Curry en 2020 y 2021: GSW no jugó los playoffs; ver docs/producto.md F6).

### `data/ml/rapm/` · RAPM de temporada regular (T-39)

Regeneración con `python -m src.ml.rapm` y semilla 42. Las tres salidas llevan
`model_version = rapm-ridge-v1.1` y contratos Pandera en `src/ml/schemas.py`. El notebook
`notebooks/ml_rapm.ipynb` lee esos resultados y contrasta las estimaciones con Gold.

#### Muestra y escala

Se ajustan por separado las ligas regulares completas de 1997–2026. De `fact_lineup_stint`
se toman únicamente tramos con `game_validated AND possessions_validated`. Este filtro
es propio del RAPM. T-22 conserva todos los partidos y tramos de cada serie. La estimación
de la liga completa solo está disponible al terminarla. La selección de la penalización y
el estudio de estabilidad son retrospectivos. Para una evaluación predictiva histórica
habrá que fijar los hiperparámetros sin consultar campañas posteriores al corte.

Los 1.052.121 tramos de 35.379 partidos dan 2.104.242 observaciones potenciales de ataque.
Se excluye **solo el ataque sin posesiones**. Son 181.950 observaciones, 4.661 con anotación,
que suman 5.474 puntos (aprox. 0,08 % del total). El otro ataque se mantiene si tiene
posesiones. La duración en segundos no determina la inclusión. Se conservan 1.922.292
observaciones. El margen real del partido sí incluye todos los puntos.

Para cada ataque se predice `100 × puntos / posesiones`. El modelo suma a una constante el
efecto de campo, los cinco coeficientes ofensivos y el **negativo** de los cinco defensivos.
El campo vale +1 en ataque local, −1 en ataque visitante y 0 en la burbuja desde el 30 de
julio de 2020. Se minimiza la suma de residuos cuadrados ponderados por posesiones más
`α × suma de cuadrados de los coeficientes de jugadores`. Ni la constante ni la localía
se penalizan. Los indicadores conservan su escala original.

La ridge comprime las magnitudes hacia cero antes de centrar. Se resta por separado
la media de ataque ponderada por posesiones ofensivas y la de defensa ponderada por
posesiones defensivas. El cero publicado representa al jugador medio **en pista en esa
temporada**. Con poca exposición el ajuste aproxima al jugador a la media de la liga,
que es distinta del nivel de reemplazo. El RAPM está en la escala de puntos por 100
posesiones. No mide directamente los puntos que se perderían por una baja ni permite
comparar el nivel absoluto de ligas distintas.

#### `rapm.parquet` · una fila por `season, player_id`

| Campos | Interpretación |
|---|---|
| `season`, `season_type`, `player_id` | Año de cierre, siempre `regular`, ID de Basketball-Reference. Un traspasado comparte coeficientes entre sus equipos. Solo figuran jugadores con tramos validados. |
| `off_rapm`, `def_rapm`, `rapm` | Puntos por 100 posesiones en ataque, defensa y suma. Defensa positiva significa que el rival anota menos. |
| `off_poss`, `def_poss` | Exposición acumulada en cada lado del campo. |
| `rapm_posterior_sd` | Desviación típica posterior del RAPM total centrado. Cuanto mayor sea, mayor es la incertidumbre bajo el modelo. |
| `estimator_variability` | Variabilidad del estimador contraído por ridge, antes denominada `rapm_se`. Solo para diagnóstico. |
| `alpha` | Penalización común elegida por validación cruzada. |
| `team_poss` | Media de posesiones por equipo de la liga regular validada de ese año. |
| `ranking_eligible` | Filtro de presentación que sustituye a `min_poss` y `reliable`. Se alcanza si `(off_poss + def_poss) / 2 ≥ 0,60 × team_poss`. |

**Incertidumbre posterior.** Sea `G = XᵀWX` la matriz de productos con pesos de posesiones y
`A = G + αP`, con P diagonal, ceros para constante y campo y unos para los jugadores.
Se supone ruido normal independiente con varianza `σ² / posesiones` y una previa normal
independiente `N(0, σ²/α)` para cada efecto individual antes de centrar. Con residuos e
y n ataques válidos, se estima `σ² = eᵀWe / (n − tr(A⁻¹G))`. La covarianza posterior es
`σ²A⁻¹`. Cada fila de T selecciona el ataque y la defensa de un jugador y resta los dos
vectores de pesos normalizados de centrado. La diagonal de `σ² T A⁻¹ Tᵀ` incorpora la
covarianza entre ataque y defensa. Su raíz da `rapm_posterior_sd`. El notebook muestra
±1,96 veces esa desviación como margen de credibilidad aproximado del 95 %, condicionado
a la previa, la α y la varianza estimadas. No se garantiza esa cobertura en datos reales.

**Diagnóstico.** El bootstrap linealizado estima cuánto se mueve el ajuste al variar el
peso de cada partido completo, incluidas las dos medias de centrado. Con M partidos,
`estimator_variability` es la desviación típica muestral de las M derivadas del total
multiplicada por √M. Puede ser pequeña con muy pocas posesiones porque la penalización
apenas deja moverse al estimador. En la franja de menos de 500 posesiones la media es
0,668 frente a 3,106 de desviación posterior. Desde 5.000, las medias son 1,310 y 2,342.

**Presentación.** Fijamos el 60 % antes de mirar los nuevos rankings. A ritmo uniforme supone
jugar unos 29 minutos de 48 durante toda la regular. La referencia anual suma las posesiones
de ataque de todas las franquicias en la muestra y divide por el número de franquicias.
La exposición del jugador suma sus posesiones de todos sus
equipos. El denominador se aplica una sola vez aunque haya un traspaso. La regla adapta
el filtro al ritmo y a la duración de cada temporada. La precisión individual se consulta
en la desviación posterior, sin clasificar a los jugadores como fiables o poco fiables.

#### `validation.parquet` · una fila por `season, model, alpha`

Se sortean cinco grupos de partidos por temporada, idénticos para los tres modelos y para
cada penalización. Todos los ataques y tramos de un partido quedan en el mismo grupo.
`base` utiliza la constante y la ventaja de campo. `teams` añade un coeficiente ofensivo
y otro defensivo por franquicia. `rapm` utiliza los jugadores. Cada modelo ridge elige
una única α minimizando la suma de errores cuadrados ponderados de validación en los 30
años. Los mínimos anuales son diagnósticos. Al dejar fuera de la selección cada temporada
por turno, las mismas penalizaciones ganan en los 30 casos.

- `sse / poss` es el error cuadrático medio del ataque de un tramo. `sqrt(margin_sse / games)`
  es el RMSE en puntos del margen local menos visitante al agregar predicciones por partido
  con los quintetos y posesiones observados. Se evalúa el ajuste fuera de muestra, con
  información de alineaciones que aún no se conocería antes del partido.
- `excluded`, `scoring_excluded` y `lost_points` son recuentos por temporada repetidos para
  cada modelo y α. Se suman usando únicamente las filas de `base`.
- `raw_mean` recoge la suma de las dos medias restadas al RAPM para la α común. `spread`
  recoge la desviación típica poblacional del total entre jugadores para cinco valores de α.
  En el resto de configuraciones son nulos.

#### `stability.parquet` · una fila por límite inferior de posesiones (`minimum`)

Se reparten al azar los partidos de cada año en dos mitades 20 veces. En cada mitad
se ajusta y centra de nuevo el RAPM con la misma α. Se agrupan las jugador-temporadas
por exposición de la liga completa en franjas de 1.000 y una última de 5.000 en adelante.
`n` cuenta las filas de la franja. `both` es la media de las presentes en ambas mitades.
Sobre esos pares se calcula la correlación de Pearson en cada repetición y se guardan
su media (`correlation`) y desviación típica (`sd`). Este diagnóstico mide la estabilidad
de dos estimaciones de media temporada. La correlación interanual se informa aparte
porque también recoge cambios de edad, compañeros y rendimiento.

#### Resultados de referencia

Se obtienen 14.568 filas de jugador y temporada. Rodrick Rhodes (DAL, 2000, ocho minutos
en Gold) carece de tramos válidos y queda fuera. La suma de medias antes del centrado
va de +0,309 a +0,521. Con α = 2.500 para jugadores y 1.000 para equipos, la reducción
del ECM frente a la base es 0,709 % y 0,384 %, respectivamente. El RMSE del margen
es 12,474 y 12,476 puntos frente a 13,854 de la base. Hay empate práctico por partido.

Entran en los rankings 1.860 filas, incluidas 79 de 1999 y 60 de 2012. En esta muestra
las correlaciones son 0,617 con BPM y 0,851 con on/off. La interanual es 0,478 en 1.021
pares de años consecutivos que cumplen el filtro en ambos.

El on/off comparte marcadores y rotaciones con RAPM, por lo que su correlación no es
validación externa. Con el antiguo mínimo de 5.000 posesiones la correlación publicada
era 0,857 y pasa a 0,859 al corregir el cruce de traspasados. En lugar de la abreviatura
del equipo principal del OBT, se usa la fila de `fact_player_season` con `is_season_total`
de regular para enlazar `fact_player_season_pbp`. El on/off de playoffs está separado
en `fact_player_playoff_on_off` y queda fuera de esta comparación.

### `data/ml/awards/mvp.parquet` y `dpoy.parquet` (F2, F3)
`season, player_id, team_abbr, weight_stats, weight_standings, individual_score, standings_score, combined_score, rank, model_version`
— `weight_stats ∈ {1.0, 0.9, …, 0.0}`, `weight_standings = 1 - weight_stats`; `season ≥ 1974`; top 25 por
temporada y peso (la web muestra el top 10). `team_abbr = 'TOT'` para los traspasados.

### `data/ml/series_importance/player_series.parquet` (F8)

T-22 y T-61 se regeneran con `python -m src.ml.series_importance` a partir de Gold en lectura
y la [tabla de T-58](#t-57-y-t-58--rapm-de-cierre). Si falta esa tabla, ejecutar antes
`python -m src.ml.rapm_defense`. Para probar en una copia añadir `--output-dir RUTA` al
comando de `series_importance`. Las cuatro salidas tienen contratos Pandera en `src/ml/schemas.py`.
Las tres tablas de valoraciones y contexto llevan `model_version = series-impact-v3` desde 1997
y `series-history-v2` antes. Ver el [estudio moderno](estudio_importancia_series.md) y el
[histórico](estudio_series_historicas.md). El cálculo es descriptivo y usa información posterior
a cada serie. Queda fuera de las entradas de los modelos predictivos.

`PLAYER_SERIES` tiene 19.124 filas, una por jugador con minutos positivos en una serie
entre 1963 y 2026 (8.139 históricas y 10.985 modernas). Clave `(series_id, nba_person_id)`.
Se incluyen los dos equipos. Separar las clasificaciones por `method`.

| Años | `method` | Series | Referencia de regular |
|---|---|---:|---|
| 1963–1973 | `basic-box` | 69 | Estadísticas básicas, equipo y minutos. Solo orientativo. |
| 1974–1983 | `partial-bpm` | 102 | BPM, señal por partido y estadísticas disponibles. |
| 1984–1996 | `full-bpm` | 195 | BPM, señal por partido y mayor cobertura del box score. |
| 1997–2026 | `rapm-box` | 450 | T-58 y quintetos observados. |

En 1974–1996, si ambos equipos tienen todos los datos de todos los partidos, se usa por
partido la media de `fga + 0,44 × fta − orb + tov` multiplicada por el cociente entre
posesiones observadas y estimadas en los mismos partidos modernos (0,973078). El jugador
recibe la fracción de ese partido que disputó. Si falta un campo en cualquier partido,
o antes de 1974, toda la serie usa 0,97 × ritmo medio de regular de ambos equipos × minutos / 48.
En ambos casos se incluyen prórrogas. Antes de 1997, `plus_minus`, `on_off`, `v1_rank` y
`v1_contribution` son nulos.
La posición puede ser `G` o `F` si la fuente no precisa más.

En **1963–1973**, `series_rank` queda para el cálculo y la auditoría. La API y la web
mostrarán el grupo de cabeza completo (`tied_first = true`) sin declarar un ganador.
Son 12,2 jugadores de 21,2 por serie de media. No mezclar estos puestos con otros métodos.

| Campos | Contenido |
|---|---|
| `season`, `team_abbr`, `player_id`, `position` | Cierre, equipo, ID de BBRef y primera posición de regular, con respaldo de playoffs. |
| `games`, `minutes`, `possessions` | Partidos jugados, minutos y posesiones medias de ataque y defensa en pista. Si falta el tramo del jugador en un partido, se usan sus minutos por dos. |
| `experience`, `missing_prior`, `low_reliability`, `method` | Temporadas previas, ausencia de referencia, poca fiabilidad (sin referencia, primeras dos campañas, minutos imputados o antes de 1974) y método. |
| `minutes_estimated`, `box_fields` | Al menos una aparición con tiempo imputado y campos empleados en R y S separados por comas. |
| `prior`, `regular`, `series`, `change`, `adjustment`, `impact` con sufijos `_off` y `_def` | P, R, S, cambio centrado, cuadre e impacto por lado, por 100 posesiones. Positivo en defensa significa mejor defensa. |
| `prior`, `change`, `impact` | Sumas respectivas de ataque más defensa. |
| `regular_minutes`, `team_possessions` | Minutos de regular (0 si falta la fila) y semisuma de las posesiones propias y rivales en todos los tramos de la serie. |
| `contribution_per100_team`, `margin95_per100_team`, `level_margin95_per100_team` | Escala principal entre series. Contribución y sus dos semianchos × 100 / posesiones del equipo. Incluye la proporción de tiempo en pista sin premiar más ritmo ni más partidos. |
| `impact_margin95`, `level_margin95` | Semianchos para lo aportado y el nivel subyacente por 100 posesiones individuales. |
| `series_games`, `contribution_per_game`, `margin95_per_game`, `level_margin95_per_game` | Partidos de la serie completa, contribución y semianchos divididos por ese número. Las ausencias aportan cero. |
| `contribution`, `margin95`, `contribution_level_margin95` | Puntos acumulados sobre −2 por 100 y sus dos semianchos. Se admiten aportaciones negativas. |
| `vs_expected` | Cambio dividido por su desviación habitual. Solo informa. Nulo sin posesiones. |
| `series_rank`, `team_rank`, `position_rank` | Puesto descendente por contribución en la serie completa, en el equipo y en la posición entre ambos equipos. Los empates exactos comparten el primer puesto aplicable. |
| `tied_first` | Distancia al líder inferior al umbral de incertidumbre conjunta. Incluye al líder. |
| `v1_contribution`, `v1_rank` | Contraste con P de T-56, aplicando la misma regla de experiencia y recalculando el cuadre. |
| `plus_minus`, `on_off` | Diferencia de puntos en pista y diferencia entre ratings netos con y sin el jugador, por 100 posesiones. Nulos si no se pueden calcular. Solo informativos. |

**Escala de 1963–1996.** A las tasas por 100 se les resta la media de la regular del año
ponderada por minutos disponibles para cada campo y se les suma la media simple de las 30
medias de 1997–2026. Se aplica al entrenar y al calcular P, R y S. S utiliza la regular
del mismo año. Antes de 1974 se estiman las tasas y sus medias con minutos y ritmo de
regular, sin aplicarles el factor de playoffs. Desde 1974, si a un veterano le falta
el BPM anterior, P se estima con una regresión sin ninguno de los dos BPM retardados.
Los debutantes conservan los retardos a cero. Un cero observado es un dato válido.

**P histórica en T-61.** En 1963–1973 sustituimos el margen del equipo por ataque y defensa
relativos a la liga, minutos por partido menos 24 y las dos interacciones. Los traspasados
ponderan los equipos por minutos sin contar la fila de total. En 1974–1996 se conserva el
margen y se añaden a ambas regresiones dos coeficientes individuales de regular. Una ridge
con penalización 40 estima el ataque y la defensa que los minutos y la P de v1 dejan sin
explicar. Usa tres regulares con pesos 1, 0,7 y 0,49, sin penalizar constante ni cancha.
Se entrena con las mismas variables en 1997–2026. La [validación](estudio_series_historicas.md)
aparta de cada regresión final desde s−2 hasta s+2, también para v1. Estos cálculos
retrospectivos quedan fuera del simulador y de la tabla moderna.

Para P se usa el peso `min(1, minutos / 500)` y para R, `minutos / (minutos + 200)`.
El peso restante va a (−1, −0,5). Se mantienen las ponderaciones internas del BPM
actual y anterior y la regla defensiva para los dos primeros años de carrera.

**Aportación en la serie.** R aplica el margen de regular del equipo de la serie
a las estadísticas de regular del jugador, incluso si fue traspasado. S y R se
guardan antes de corregir por rival. Al cambio ofensivo se le suma 0,166 × defensa
previa rival y al defensivo 0,041 × ataque previo rival. Cada fuerza es cinco
veces la media de P del rival ponderada por sus posesiones individuales en la
serie, sin atenuación por experiencia. Después se resta el promedio de fase por
lado. El contraste con v1 conserva el cambio corregido y recalcula el cuadre.

**Márgenes del 95 % desde 1997.** Con r = máx(100, 2 × minutos de regular) y n posesiones
individuales, A = 1,96 × √(1,9² + 2153/r) mide la incertidumbre sobre lo aportado
en esos partidos. B = 1,96 × √(1,9² + 2153/r + 2153/n) incluye además la variación
de la serie al inferir el nivel real (mínimo de una posesión para dividir).
Ambos se multiplican por n/100 para el acumulado. Se muestra siempre A junto
a la aportación y se distingue B como margen del nivel. `tied_first` usa la
distancia estrictamente inferior a √(A₁² + A₂²) en la escala acumulada.

Antes de 1997 se sustituye 1,9 por 2,3 (1984–1996), 2,5 (1974–1983) y 3,3 (1963–1973).
Se calcula √(1,9² + media de (impacto estimado − impacto v3)²) en los primeros de la
estimación enmascarada, sin corte de posesiones, y se redondea hacia arriba a una décima.
Son mínimos empíricos bajo el supuesto de errores independientes. Falta el error de
trasladar relaciones modernas a otra época. Los márgenes y empates históricos son
orientativos, sin cobertura del 95 % demostrada. `vs_expected` ajusta la dispersión por método.

En el contraste de la auditoría moderna por posición persiste un sesgo por 100 posesiones
de +1,5 en bases, +1,1 en escoltas, −1,4 en ala-pívots y −1,6 en pívots. Se
advierte sin modificar los resultados. El error frente a P cambia −0,908 % en
los mismos partidos y +0,681 % al excluir el evaluado. El primero comprueba la
reconstrucción del marcador. El cambio observado apenas se repite.

Desde 1997, los marcadores, el +/- y el on/off usan todos los tramos de los 2.440 partidos,
incluidos los puntos sin posesiones y los partidos que fallan las validaciones.
El on/off cuenta como tiempo fuera de pista los partidos de la serie que el jugador
no disputó. No se usa el on/off agregado de los playoffs. Como en la referencia,
para su contribución individual se suman estadísticas y posesiones de los partidos
con minutos positivos en el box score. El [estudio](estudio_importancia_series.md)
cuantifica las apariciones con cero minutos. El cálculo es retrospectivo.

### `data/ml/series_importance/historical_stats.parquet` (F8)
`HISTORICAL_STATS` recoge 1.437 filas de 73 series entre 1947 y 1962, con clave
`(series_id, nba_person_id)`, `season`, `team_abbr`, `player_id`, `games`, `pts`, `minutes`,
`trb` y `ast`. Estos tres últimos totales son nulos si falta el dato en alguna aparición.
No se imputan tiempos ni se asignan puestos. Las otras 25 series carecen de box score
y solo figuran en `series.parquet`.

### `data/ml/series_importance/series.parquet` (F8)
`SERIES` tiene una fila por `series_id` para las 914 series. Incluye `season`, `round_num`,
`winner_abbr`, `loser_abbr`, `games`, `games_with_box` y `coverage` (889 `full`, 25 `none`,
`partial` si faltan partidos). Las 98 anteriores a 1963 tienen `method = stats-only`, sin
dificultad ni valoraciones. Se incluyen `winner_wins`, `loser_wins` y `close_games` (partidos
con diferencia final de hasta cinco puntos, tras prórrogas). Se calcula la dificultad a partir de 1963. Solo se indica
`title_weight` en las series jugadas por cada campeón desde ese año.

#### Dificultad previa y dificultad observada

Para cada participante se valora al rival con dos percentiles de la regular
de ese año, uno de SRS y otro de porcentaje de victorias. Se calculan sobre
todos los equipos como `(puesto ascendente medio − 1) / (equipos − 1)`.
Se usa el promedio de los dos, F. L vale 0 con localía en el primer partido,
1 sin ella y 0,5 en sede neutral (2020). El contexto previo **P = 0,80 × F + 0,20 × L**
se calcula para ambos lados con información conocida antes de J1. Se guarda como
`winner_pre_difficulty` y `loser_pre_difficulty` según quién acabó ganando.

Para describir cuánto costó ganar, `series_difficulty` usa **D = 1 + 0,50 × R + 0,25 × C + 0,25 × P**.
R es `loser_wins / (winner_wins − 1)`. Vale 0 en una barrida y 1 tanto en un 3-2
como en un 4-3. C es `close_games / games`. P corresponde al ganador. Es una
convención retrospectiva, con tres cuartas partes del ajuste para la resistencia
observada y el resto para el contexto previo. La ronda no interviene. D y los
pesos del campeón solo se conocen tras jugar y no se usan en predicción.
Los coeficientes del ajuste son 50/25/20/5 %. La proporción de la varianza
de D asociada a cada término (covarianza con D dividida por su varianza) es
80/9/7/4 % en las 450 series, en orden de derrotas, partidos ajustados, fuerza
del rival y localía.

Al terminar el camino del campeón, dividir cada D por la media de las D de las series jugadas.
Esto conserva una media de pesos de 1. Todas las rondas
entran en el denominador, aunque un jugador se pierda alguna. La dificultad no
interviene en la clasificación individual de una serie.

### `data/ml/series_importance/title_runs.parquet` (F8)
`TITLE_RUNS` tiene 795 filas, una por `(season, nba_person_id)` del campeón entre 1963 y 2026.
`method` coincide con el de la serie.
`team_abbr` y `player_id` identifican al equipo y al jugador. `series_with_data` cuenta
las series que jugó. `weighted_importance` se expresa en puntos por 100
posesiones del equipo y determina `rank`. Es la suma de
`contribution_per100_team × title_weight` dividida por el número N de series del campeón (2 a 4).
`unweighted_per100_team` da a cada serie el mismo peso de 1/N. Las exenciones quedan fuera.
Una serie no disputada aporta cero en ambas medias. `simple_importance` y `simple_rank`
conservan el total de puntos acumulados y su puesto.

### `data/ml/similarity/neighbors.parquet` (F7)
`season, player_id, rank, neighbor_season, neighbor_player_id, similarity, model_version` — 10 vecinos por
jugador-temporada (`qualified_500_min`), comparando solo variables existentes en las dos temporadas.

### `data/ml/archetypes/clusters.parquet` (F7)
`season, player_id, cluster_id, cluster_name, x, y, model_version` — `x, y` = proyección 2D para el mapa.

### T-51 · RAPM con información previa

`python -m src.ml.rapm_informed` genera dos salidas en `data/ml/rapm_informed/` con
`model_version = rapm-informed-v1`. Reutiliza el diseño, los filtros, el centrado por lado y
la incertidumbre condicional de T-39. Mantiene intacto el RAPM puro. La penalización pasa a
ser α por la suma de cuadrados de las diferencias respecto a la previa. Campo y constante
siguen libres. Mayor defensa significa menos puntos del rival.

`players.parquet` contiene una fila por temporada regular completa (1997–2026), jugador y
modelo. Publica `off_rapm`, `def_rapm`, `rapm`, `off_poss`, `def_poss`, `rapm_posterior_sd`
y `alpha`. Todos los coeficientes publicados requieren el cierre de esa regular, también
cuando la previa se conocía antes. El BPM procede de OBPM y DBPM de regular del OBT,
acotados a [−8, 10] y [−5, 6] para limitar extremos con pocos minutos.

- `previous` desde 1998 usa la semisuma por lado del RAPM puro y del BPM del año anterior,
  α = 4.000. Si falta historial, usa 0 para RAPM y −2 y −0,5 para OBPM y DBPM.
- `closing` usa 0,5 veces el BPM de la regular de ese año y α = 5.000. Los valores ausentes
  de OBPM y DBPM se sustituyen por −1,5 y −0,5. Esta estimación descriptiva reutiliza
  información de los mismos partidos. Su desviación posterior considera fija la previa,
  por lo que puede infravalorar la incertidumbre.
- `historical` usa previa cero y selecciona α por ECM acumulado de cinco grupos de partidos
  solo hasta la regular de origen incluida. La rejilla es 1.000, 1.500, 2.000, 2.500,
  3.000, 4.000, 5.000 y 7.000. Sirve para cortes posteriores sin seleccionar α con el futuro.

`validation.parquet` compara por temporada de origen, destino y modelo la suma de errores
cuadrados ponderada por posesiones, la del margen local, los partidos y las posesiones.
`regular_cv` reserva partidos completos como en T-39. `playoffs` usa todos los tramos de
playoffs y `next_regular` la regular validada siguiente hasta 2026. Se excluyen ataques sin
posesiones del ECM y se conserva todo el marcador para el margen. La comparación de
transferencia congela la constante y la ventaja de campo de la base de origen, sin ajustar
escala en el destino. Un jugador ausente del ajuste recibe por lado (−0,5, −0,5) en el puro,
(−1,5, −0,5) en BPM y (−1, −0,5) en las variantes informadas. La mezcla promedia ambos.
La validación usa quintetos y exposición observados. Los parámetros fijos se exploraron
en estas temporadas y la comparación es retrospectiva.

En los 2.368 partidos de playoffs de 1998–2026, el ECM de tramo frente al puro cambia
−0,097 % con `previous` y −0,089 % con `closing`. Los intervalos pareados por temporada
son [−0,126, −0,065] y [−0,111, −0,067] % (2.000 remuestreos, semilla 42).
El menor RMSE del margen en playoffs corresponde a la mezcla simple (13,337 puntos).
Véase `notebooks/ml_rapm_informed.ipynb`.

### T-56 · RAPM combinado de cierre

`python -m src.ml.rapm_combined` genera dos Parquet en `data/ml/rapm_combined/` a partir
de Gold en solo lectura. Los dos llevan `model_version = rapm-combined-v1`. T-39 y T-51
conservan sus propios ficheros. El notebook ejecutado es `notebooks/ml_rapm_combinado.ipynb`.

#### Valoraciones · `players.parquet` (Pandera `COMBINED`)

Una fila por `(season, player_id)` con `season_type = regular`, de 1997 a 2026.
Se suman las posesiones de todos los equipos de un traspasado. **Solo se conoce al
cierre de la regular** porque utiliza el BPM y los quintetos de toda esa fase.
Se excluyen los playoffs y el play-in del ajuste.

- `off_prior` y `def_prior` son las valoraciones de partida, antes del centrado.
  Cada una combina 50 % del BPM de t, 25 % del BPM de t−1 y 25 % del RAPM **puro**
  de t−1 (T-39, α = 2.500). Se usan OBPM y DBPM de `obt_player_season` limitados
  respectivamente a [−8, 10] y [−5, 6]. Si faltan, se sustituyen por (−1,5, −0,5)
  para el cierre actual y (−2, −0,5) para el anterior. Sin RAPM anterior se aporta
  cero y `has_previous_rapm` es falso. Se mantienen los pesos. En 1997 se aprovecha
  el BPM de 1996 aunque todavía no hay quintetos del año anterior.
- Sobre los tramos validados por partido y posesiones, se usa el diseño de T-39
  con una fila por ataque con posesiones positivas y peso igual a esas posesiones.
  La regresión ridge penaliza la desviación respecto a la valoración de partida
  con `alpha = 7000`. La constante y la ventaja de campo quedan libres.
- `off_rapm` y `def_rapm` se centran por separado ponderando por `off_poss` y
  `def_poss`. La defensa positiva mejora el margen. `rapm` suma las dos componentes
  por 100 posesiones, respecto al jugador medio en pista de **esa** temporada.
  Son estimaciones regularizadas. La escala cambia con el nivel de cada liga.
- `rapm_posterior_sd` propaga el centrado y la covarianza entre ataque y defensa
  como en T-39. El margen de 1,96 veces esa desviación es condicional a la previa
  y a α. Omite la incertidumbre del BPM, que comparte partidos con el ajuste.
  La auditoría independiente estima que la varianza real es unas 1,20 veces la
  declarada. El margen del 95 % resulta optimista, especialmente con pocos minutos.
- `team_poss` es la media de posesiones por equipo en los partidos admitidos.
  `ranking_eligible` indica si `(off_poss + def_poss) / 2 >= 0.45 * team_poss`.
  El mínimo solo filtra la presentación. Se conservan las 14.568 filas. El ranking
  principal incluye 4.344 temporadas individuales y la vista ampliada exige al
  menos un 20 % (8.809 filas). El RAPM puro de T-39 mantiene el 60 %.

El 45 % equivale aproximadamente a incluir a los cinco jugadores con mayor
participación por equipo. En la auditoría con mitades aleatorias y BPM estimado
por mitad, la correlación fue 0,88 al exigir el 45 % y 0,89 al exigir el 60 %.
Entre los 20 primeros de cada año de la vista ampliada, el corte del 60 %
excluía al 25 % en 1997–2005 y al 53 % en 2016–2026.

Los puestos entre épocas son orientativos. Al contrastar con la otra mitad de
la temporada, la pendiente fue 1,24 en 1997–2005 y 0,95 en 2016–2026. La escala
comprime las diferencias en el primer periodo y las amplía ligeramente en el
último. Se mantiene la escala original porque normalizar el BPM por temporada
no mejoró la predicción en la auditoría.

#### Validación · `validation.parquet` (Pandera `COMBINED_METRICS`)

Clave `(season, target, model)`. `season` indica el cierre de origen. Se parte de
1998 para disponer de quintetos del año anterior. `playoffs` usa todos los partidos
de esa fase del mismo año hasta 2026. `next_regular` usa la regular validada del año
siguiente, con último origen en 2025. En ambos destinos se congelan los coeficientes
antes de evaluar. Los quintetos y posesiones de destino son los observados.

Se comparan `pure`, `previous`, `closing`, `blend` (media de puro y BPM) y `combined`
con los mismos `games` y `poss`. Se usa una media y ventaja de campo común ajustada
en origen sin jugadores. Para jugadores ausentes en origen se aplican los valores
de T-51, con (−1, −0,5) en el combinado.

- `sse` suma errores al cuadrado por tramo ponderados por posesiones.
- `within_sse` hace lo mismo tras descontar la media ponderada del residuo de cada
  ataque en cada partido. Así se comparan las variaciones dentro del partido.
- `margin_sse` suma errores cuadrados del margen final local menos visitante.

El notebook calcula el cambio porcentual del combinado frente a cada referencia
en `within_sse` y sus percentiles 2,5 y 97,5 con 2.000 remuestreos pareados por
temporada (semilla 42). La elección del modelo tuvo en cuenta estos resultados.
La evaluación retrospectiva condicionada a quintetos reales no permite inferir el
efecto causal de una baja ni el rendimiento de una predicción antes del partido.

### T-57 y T-58 · RAPM de cierre

`python -m src.ml.rapm_defense` genera `data/ml/rapm_defense/players.parquet`.
Lee Gold en modo de solo lectura y los dos Parquet de jugada a jugada de Bronze
(Eoin Moore y NBA API). No necesita los resultados del estudio ni reescribe T-56.
La clave es `(season, player_id)`, también para traspasados. El contrato Pandera
`DEFENSE` en `src/ml/schemas.py` exige las siguientes columnas, sin nulos.

| Columna | Contenido |
|---|---|
| `season`, `season_type`, `player_id` | Cierre 1997–2026, `regular`, ID de Basketball-Reference. |
| `off_rapm`, `def_rapm` | Ataque y defensa originales de `rapm-combined-v1`. |
| `def_a` | Defensa A, con estadísticas, cambio histórico, tiros al aro y corrección del triple. |
| `def_b` | Defensa B, con las variables de A y memoria defensiva. Ajuste independiente del de A. |
| `off_corrected` | Ataque de v1 más la corrección ofensiva de T-58, centrado por `off_poss`. |
| `off_poss`, `def_poss`, `team_poss` | Posesiones individuales en cada lado y media por equipo según T-56. |
| `ranking_eligible` | La media de ambas exposiciones alcanza el 45 % de `team_poss`. |
| `model_version` | `rapm-defense-v2`. T-58 amplía la tabla de T-57 conservando sus valores anteriores. |

Un valor defensivo positivo representa mejor defensa. La unidad son puntos por
100 posesiones respecto al jugador medio en pista de esa temporada. Se centra
cada columna por separado ponderada por las posesiones de su lado, antes del
filtro de elegibilidad.

La corrección de ataque se estima en una ridge independiente con siete variables
simultáneas. Se suman con signo positivo sobre el quinteto atacante el ataque de v1,
la diferencia de ataque entre el ajuste histórico y v1, y las tasas `usg_pct`,
`ast_pct`, `orb_pct`, `tov_pct` y `ts_pct`. Las tasas se atenúan con
`mp / (mp + 200)` y se estandarizan por temporada y posesiones de ataque.
Predictores y residuo de v1 se centran por equipo atacante y partido. Si falta
el jugador en origen, su ataque es −1 y su corrección es cero.

**Publicación retrospectiva.** Cada variante usa un único ajuste ridge con
penalización 50.000 sobre las 29 transiciones de regular de 1997 → 1998 a
2025 → 2026. Solo los coeficientes pueden usar información posterior al cierre.
Se prohíbe usar la tabla publicada como entrada de un pronóstico histórico.

**Validación temporal.** Desde el cierre de 2002, `measure` ajusta con todas las
transiciones terminadas en cada cierre y las variables disponibles en su origen.
El comando muestra los cambios de error dentro de los partidos y del RMSE del
margen frente a v1 por destino. Solo la regular actualiza memoria y calibración.
El [estudio de T-57 y T-58](estudio_rapm_defensa.md) detalla las fórmulas y los IC95.

**Usos desde 1997.** Las sumas se calculan al consumir la tabla.

| Uso | Valoración |
|---|---|
| Fichas y ranking histórico de impacto | `off_corrected + def_b`. Se descarta publicar el ranking anterior con ataque de v1 y defensa B. |
| T-22, referencia previa | `off_corrected + def_b`, contrastada con `off_rapm + def_rapm`. |
| T-20, MVP | `off_corrected + def_a`, sin recalibración adicional. |
| T-21, DPOY | `def_a`. |

T-22 debe valorar lo ocurrido en todos los partidos y tramos de la serie y
ponderar por las posesiones realmente jugadas. La referencia previa pesa menos
en jugadores de primer y segundo año. Mostrar también el orden con v1 y por posición.

**Límites.** En el diagnóstico por posición de la auditoría, el error residual
del total con B en puntos por 100 posesiones es
+0,29 en bases y −0,44 en pívots en la regular siguiente, y +1,36 y −1,51 en playoffs.
Comparar dentro de una posición es más fiable. El impacto se refiere a la media
de cada temporada. El z-score depende de la dispersión de esa liga. Agrupar
diferencias pequeñas como empates, incluido el primer puesto histórico.
La incertidumbre defensiva ronda ±1,7. La memoria arranca en 1997 y depende del equipo.
El error del margen aumenta y el simulador no usa esta tabla. La auditoría exploró
cinco correcciones de ataque en estas temporadas. La primera prueba independiente
será la de 2026-27.
