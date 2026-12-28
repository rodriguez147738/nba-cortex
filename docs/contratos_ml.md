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

### `data/ml/game_model_v5_1/predictions.parquet` (T-11b, candidato de F1)

Regeneración con `python -m src.ml.game_model_v5`. El contrato Pandera `GAME_PREDICTIONS_V5`
mantiene las siete columnas, claves y reglas de 1947 de v4 y exige `game-logit-v5.1` para el resto.
Se genera por separado. El modelo publicado de F1 y el Parquet de cuotas siguen en v4 y
`playoff-sim-v2+game-logit-v4`. Los ajustes de cada año, la calibración y las métricas excluyen
la temporada en curso. El notebook [ml_modelo_partido_v5](../notebooks/ml_modelo_partido_v5.ipynb)
recalcula v4, la réplica de v5 del commit `521a561` y v5.1 desde Gold sin depender de ninguno de los archivos de predicciones.

#### Datos disponibles al inicio de cada día

De las nueve diferencias de v4 se retiran `balance` y `rest`. Se conserva `recent_margin` solo
en la regular y `back_to_back` para el próximo partido. La última lista se desempata por fecha e ID.
Las variables siguientes son diferencias local menos visitante, salvo la señal de último resultado.

| Señal | Disponibilidad | Definición |
|---|---|---|
| `elo` | E0–E3 | Fuerza de la franquicia antes de la jornada. Actualiza con cada partido de cualquier fase y conserva el 75 % del valor al cambiar de campaña completa. Una franquicia nueva empieza en cero. |
| `previous_series` | Playoffs | Series ganadas por la franquicia en la temporada inmediatamente anterior y completa, según `obt_team_season`. Cero fuera de playoffs o sin historia. |
| `zigzag` | Playoffs | +1 si el local perdió el último enfrentamiento, −1 si ganó. Solo se activa si ese fue el último partido de playoffs de ambos en la temporada. Cero al cambiar de rival. Se calcula sin `series_id`. |
| `on_off` | E3 | Media del on/off por 100 posesiones de la liga anterior, ponderada por la EFF suavizada positiva de los ocho disponibles con mayor EFF. |
| `star_score` | E3 | Suma de los dos mejores Game Scores medios suavizados de esos ocho. |
| `star_bpm` | E3 | Mayor BPM de la liga anterior entre esos ocho. |

Para Elo, sea `d = (Elo_local − Elo_visitante) × ln(10) / 400 + logit(home_rate)`. La victoria
esperada es `sigmoid(d)`. Si el margen del local es `m`, el multiplicador es
`(|m| + 3)^0,8 / max(1, 7,5 + 0,006 × d × 400 / ln(10) × signo(m))`.
El local suma 20 veces el multiplicador por el resultado menos la victoria esperada y el visitante
resta esa cantidad. Los partidos del mismo día comparten los valores previos. Se acumulan sus
cambios solo al cierre.

Las señales de jugadores usan la última lista observada, con el mismo criterio de bajas que v4.
Un empate en EFF se ordena por `nba_person_id`. Sin dos listas se anula la diferencia. BPM y
on/off proceden de la fila de temporada regular completa anterior (`is_season_total`, incluida
`TOT`) y se multiplican por `minutos / (minutos + 500)`. El on/off usa
`fact_player_season_pbp.net_plus_minus_per_100_poss`. Ausencia de referencia equivale a cero.
Game Score se calcula como `PTS + 0,4 FG − 0,7 FGA − 0,4 (FTA − FT) + 0,7 ORB + 0,3 DRB + STL
+ 0,7 AST + 0,7 BLK − 0,4 PF − TOV`. Se suaviza con diez partidos de la media de la regular
anterior, igual que la EFF. Se acumula únicamente la producción de regular conocida al corte.

#### Entrenamiento y calibración de v5.1

- La logística incluye `logit(home_rate)` como término conocido e intercepto libre. La
  semidiferencia entre orientaciones elimina el intercepto al predecir. El peso de cada partido
  es `2^(-edad / 15)`. La temporada completa inmediatamente anterior tiene edad cero. La
  regularización L2 usa la varianza con esos mismos pesos y deja libre el intercepto.
- La pendiente común se estima con pronósticos **fuera de muestra** de las últimas 15 campañas
  completas anteriores. El ajuste conserva la localía como término conocido y escala solo la
  fuerza. Con menos de 500 partidos, una clase o fuerza constante se usa 1. Los interceptos
  de fase se recalculan con las últimas 20 temporadas completas anteriores. El play-in hereda
  el de la regular. La burbuja queda fuera de ambas calibraciones y se predice sin localía.
- El logit final es `pendiente × fuerza + logit(home_rate) + δ_fase`. La fuerza para el
  partido inmediato incluye el resultado real anterior si se cumple la condición de `zigzag`.
  La réplica v5 conserva el ajuste antiguo sin intercepto, L2 sin ponderar y pendiente aplicada
  también a la localía para poder comparar las mismas temporadas.

#### Qué ocurre dentro de la serie

En el partido real siguiente, `HistoryV5.at` reproduce la probabilidad del modelo de partido.
El rebote se aprendió con Elo y margen actualizados tras las jornadas reales. Como ambos quedan
fijos en adelante, v5.1 desactiva el rebote de resultados simulados. Al mantener la última lista
o el descanso (`legacy` y `freeze_rest`) también se borra el resultado real anterior para los
encuentros posteriores. La liguilla de 1954 se simula sin rebote. Se conserva la lista esperada
de cinco partidos de v2 y el cuadro usa 10.000 simulaciones con semilla 42.

La recursión exacta calcula la probabilidad de ganar la serie y la distribución de duraciones.
En las 402 series al mejor de siete de E3, las barridas esperadas pasan de 48,62 en v5 a
68,83 en v5.1 frente a 72 reales. Las series a siete pasan de 119,14 a 104,28 frente a 87.
Queda un exceso de séptimos partidos. El χ² descriptivo de duración baja de 22,30 a 8,02.

#### Selección y alcance

Se comparan ajustes completos por temporada, incluida una referencia solo con SRS, localía
y corrección de fase. Los IC95 usan 2.000 remuestreos pareados por temporada y semilla 42.
La selección es retrospectiva. Los intervalos no corrigen las comparaciones múltiples ni la
elección de variantes. La ventana 2022–2026 se eligió tras examinar 2024 y 2025.

- En 4.587 partidos de playoffs, el Brier baja de 0,210991 en v4 a 0,207944 en v5.1
  (Δ −0,003047, IC95 de −0,004799 a −0,001305). En 2.440 partidos de E3 baja de 0,212818
  a 0,211188. Frente a v5, el cambio en E3 es −0,000136 (IC95 de −0,000230 a −0,000034).
- En las 450 series de E3, el Brier exacto pasa de 0,168142 en v4 a 0,165298. En sus 30 cuadros,
  el log-loss del campeón pasa de 1,672594 a 1,593511, frente a 1,656265 con solo SRS.
  Los intervalos de cambio frente a v4 incluyen cero en los tres objetivos de E3.
  En 2022–2026 el log-loss del título empeora de 1,715640 a 1,997320 (cinco temporadas).
- Reentrenar sin Elo reduce el log-loss del campeón en E3 a 1,511212, pero el IC95 del cambio
  va de −0,169336 a +0,001916 y el Brier de liga E3 empeora en 0,000458. Se mantiene Elo
  en el modelo de partido. También se ensayan por separado retirar `previous_series`, ambas
  señales, `recent_margin` o `star_score`. Las dos últimas se conservan por sus resultados
  respectivos en liga y campeonatos. Las diferencias son pequeñas.

#### Sensibilidad a bajas de estrellas

En cuatro Finales y la final del Oeste de 2018 se retira, antes de J1, a una estrella o al
octavo jugador por EFF en la lista previa. Se suma una baja si figuraba como disponible, se
recalculan los ocho mejores y las señales individuales en las dos listas y se compara la
probabilidad exacta de ganar la serie. Es un diagnóstico de sensibilidad. Elo y SRS conservan
los partidos de la estrella y no se estiman la redistribución de minutos ni un efecto causal.
Estos ejemplos no deben mostrarse como efectos reales de lesiones en F6.

La categoría `inactive/unknown` sigue fuera de la candidata por su cobertura irregular.
En T-12b queda separar descansos de fin de liga, suspensiones y ausencias omitidas en playoffs.
Por ejemplo, Tatum faltó en J5 de BOS–NYK de 2025 sin figurar en la tabla de ausencias.
Al corte de J6 la lista esperada aún lo recupera. Tampoco se sabe cuándo se anunció cada baja.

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
`series_id, season, nba_person_id, player_id, team_abbr, games, minutes, importance, importance_share, model_version`
— una fila por jugador que jugó la serie, clave `series_id, nba_person_id` (`player_id` solo puede ser nulo
en la temporada en curso: novatos que BBRef aún no tiene). `importance_share` suma 1 por equipo y serie. Solo series con box score
individual. Minutos desconocidos (3.286 actuaciones, casi todas de 1947 a 1969): la importancia no se ajusta por
minutos y `minutes` es nulo. Si se usa `fact_lineup_stint`, entran **todos** los partidos de la serie, sin filtrar por
`game_validated` ni `possessions_validated`, y todos sus tramos, también los de puntos sin posesiones (ver `docs/arquitectura_datos.md`, «Comparar series de playoffs»).
El +/- en pista y el On-Off de una serie se calculan con los tramos de los partidos de esa serie: no valen los de
`fact_player_playoff_on_off`, que son de los playoffs completos e incluyen las demás rondas.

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
