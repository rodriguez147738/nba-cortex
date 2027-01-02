# T-22 · Contribución individual en playoffs, 1997–2026

**El ranking estima lo que aportó cada jugador en la serie.** En las Finales de
2023 Jokić apenas superó su referencia de regular (+0,28 desviaciones) y quedó
primero con 14,29 ± 3,39 puntos por 100 posesiones del equipo. Mantener un
rendimiento extraordinario basta para liderar. El cambio frente a su propia
regular se muestra aparte.

En 369 de las 450 series el segundo queda igualado con el primero según el margen
de la aportación. Para valorar cuánto podría repetir el jugador se muestra un
segundo margen, más amplio, que incluye la variabilidad de la serie.

## Reproducir

Con Gold y el RAPM de cierre de T-58 disponibles, ejecutar desde la raíz

```sh
python -m src.ml.series_importance
python -m src.ml.series_validation
```

El primer comando genera los cuatro [Parquet de F8](contratos_ml.md#datamlseries_importanceplayer_seriesparquet-f8).
El segundo rehace el cálculo en memoria y muestra los diagnósticos. El premio
de MVP de las Finales solo se lee en el segundo comando.

El cálculo abarca 2.440 partidos y 76.178 tramos, incluidos los ocho partidos
que fallan alguna validación de quintetos. Los 2.324 tramos sin posesiones de
ningún lado aportan 206 puntos. Los marcadores, el +/- y el on/off incluyen
todos los tramos. El on/off compara el rating neto con el jugador y sin él
dentro de la serie. Solo se muestra si hay posesiones suficientes para dividir.

Para reproducir el grupo de 10.985 jugadores-serie del prototipo, cada actuación
individual requiere minutos positivos en el box score. Sus posesiones son la
semisuma de las de ambos equipos en sus tramos de ese partido, con dos por minuto
si faltan sus tramos. Hay 1.172 apariciones en los quintetos sin minutos positivos
en el box score, que suman 1.196,5 de 2.245.395 posesiones de jugador (0,053 %).
Estas apariciones cuentan en los marcadores y en los datos de pista, pero quedan
fuera de la suma individual de estadísticas y posesiones para el ranking.
En 132 casos el jugador no tiene otra aparición con minutos positivos en la serie.
Las 464 series anteriores a 1997 se describen en el [estudio histórico](estudio_series_historicas.md).

## Del nivel de regular a la contribución

Todas las magnitudes de impacto son por 100 posesiones. Se calculan ataque y
defensa por separado. Una defensa positiva indica que se evitan puntos.

1. **Nivel previo P.** Ataque corregido y defensa B de la regular de ese año.
   Si faltan, se asignan −1 en ataque y −0,5 en defensa. El contraste con v1
   sustituye ambos por el RAPM combinado original y repite el cuadre.
2. **Escala común para R y S.** Se estiman OBPM y DBPM por mínimos cuadrados
   ponderados por minutos sobre jugadores con al menos 500 minutos de regular.
   Se usan una constante, el margen medio del equipo y once estadísticas por 100
   posesiones (`pts, fga, fta, fg3, orb, drb, ast, stl, blk, tov, pf`). El bloque
   1997–2001 comparte un ajuste. Desde 2002 solo se incluyen las temporadas de
   1997 al cierre anterior. Los límites son [−15, 20] en ataque y [−10, 12] en defensa.
3. **Regular R.** Se aplica a las estadísticas de regular el margen de regular
   del equipo con el que jugó la serie. En 738 filas cambia la referencia frente
   a v2, que usaba su equipo principal y confundía el efecto de un traspaso con
   un cambio del jugador. El peso de la
   estimación es minutos / (minutos + 200). El resto se asigna a −1 y −0,5.
4. **Serie S.** Se usan los totales individuales de la serie por 100 posesiones
   (denominador mínimo de una posesión). Para n partidos, el margen usado es
   (margen acumulado + n × margen medio de regular del rival + 5 × margen medio
   propio de regular) / (n + 5).
5. **Cambio.** A S − R en ataque se suma 0,166 × defensa previa rival. En
   defensa se suma 0,041 × ataque previo rival. Cada fuerza rival es cinco veces
   la media de P de los jugadores rivales ponderada por sus posesiones de la
   serie, antes de atenuar la defensa por experiencia. El contraste con v1 usa
   este mismo cambio. Se resta la media de los playoffs de ese año ponderada
   por posesiones, para cada lado. El impacto inicial suma P y el cambio con peso 1.
   En la primera y segunda temporadas se resta también la mitad de P − R en defensa.
   Es una decisión de prudencia. Gold cuenta la temporada actual como 1 y aquí se
   cuentan las anteriores. Si falta la fila, se cuentan sus regulares previas.
   Se marcan 1.995 filas de baja fiabilidad por experiencia o falta de P.
6. **Cuadre.** O y D son cinco veces los promedios de impacto ofensivo y defensivo
   ponderados por posesiones de cada equipo. Por cada ataque se calcula lo que falta
   para reproducir los puntos reales por 100, descontando la media de esos playoffs
   y O propio menos D rival. Una décima parte de ese residuo se suma al ataque de
   cada jugador propio y se resta a la defensa de cada rival. Así cada lado absorbe
   la mitad. El ajuste es idéntico dentro de cada equipo.
7. **Contribución.** Se suman ambos impactos, se resta la referencia de −2 y se
   multiplica por posesiones / 100. El resultado admite puntos negativos.
   El indicador frente a lo esperado divide el cambio total por su desviación habitual.
   Al ajustar el cambio al cuadrado sobre una constante y el inverso de las posesiones
   en filas con al menos 60 posesiones, se obtiene √(2,8084 + 1.770,88 / posesiones).

## Comparar actuaciones entre series

Dentro de la serie ordena la contribución acumulada. Entre series se multiplica
esa contribución por 100 y se divide por la semisuma de las posesiones de los dos
equipos en todos los tramos. Así se cuenta la parte de la serie que jugó cada
uno sin premiar más partidos, ritmo o prórrogas. Por partido sigue disponible
como dato secundario, con todos los encuentros de la eliminatoria como divisor.

En esta tabla el cambio y el impacto están por 100 posesiones en pista. Las tres
últimas cifras están por 100 posesiones del equipo. Las ocho filas coinciden
con la auditoría al redondear. O’Neal 2002 y James 2016 encabezan las Finales
en esa escala. Los márgenes superan ampliamente los 0,20 puntos que los separan.

| Finales | Cambio | Impacto | Acumulado | Por 100 del equipo | ± aportación | ± nivel |
|---|---:|---:|---:|---:|---:|---:|
| Jordan 1997 | +1,15 | 10,66 | 57,23 | 11,24 | 3,46 | 5,14 |
| O’Neal 2002 | +6,45 | 15,91 | 55,79 | 15,31 | 3,37 | 5,55 |
| O’Neal 2004 | +0,72 | 8,89 | 41,49 | 9,51 | 3,44 | 5,33 |
| James 2015 | +0,59 | 10,83 | 67,75 | 11,88 | 3,65 | 5,17 |
| Curry 2015 | −4,15 | 6,23 | 40,67 | 7,13 | 3,40 | 4,91 |
| James 2016 | +5,34 | 15,51 | 97,26 | 15,11 | 3,39 | 4,75 |
| Jokić 2023 | +0,75 | 14,65 | 64,95 | 14,29 | 3,39 | 5,21 |
| Wembanyama 2026 | −2,99 | 10,41 | 46,99 | 10,03 | 3,24 | 4,98 |

## Reconstrucción y repetición del rendimiento

| Cambio en el error cuadrático frente a P, IC del 95 % | v2 | v3 |
|---|---:|---:|
| Reconstrucción con los mismos partidos | −0,909 % [−1,019, −0,802] | −0,908 % [−1,017, −0,802] |
| Evaluación en el partido excluido | +0,678 % [+0,563, +0,802] | +0,681 % [+0,565, +0,804] |

El primer contraste es contable. Las canastas que contribuyen al cambio de
box score también aparecen en el marcador usado para medirlo. En el segundo
contraste se retira cada partido por turno, se rehacen el box score de la serie,
el margen de equipo, la fuerza rival y el centrado de fase sin ese partido. Las
otras series se mantienen completas. Se usa P más cambio, sin cuadre ni regla
de experiencia, y se asigna cambio cero si no quedan posesiones. Al excluir el
partido, añadir el cambio a P aumenta el error. Lo ocurrido se refleja en el
marcador y apenas se repite en los demás encuentros. Es una prueba de persistencia
retrospectiva, pues se pueden usar partidos posteriores dentro de la serie.

En ambos casos se centra el error por equipo atacante y partido y se pondera
por posesiones. Solo para esta métrica se omiten los ataques con denominador
cero. El intervalo usa 1.000 remuestreos pareados de temporadas con semilla 3.

La pendiente del margen real sobre el reconstruido es 0,983. La desviación
del error es 2,67 puntos por serie. El margen reconstruido suma los impactos en
puntos de un equipo y resta los del otro. El ajuste por 100 es exacto, pero
la conversión individual promedia las posesiones de ataque y defensa.

El cuadre cambia 25 líderes. Frente a v2, Irving supera a Harden en DAL–LAC
y Turner a Siakam en IND–MIL, ambas de primera ronda en 2024. El MVP de las
Finales queda primero del campeón en 25 de 30 años y entre los dos primeros
en 27. De 120 actuaciones con P ≥ 7, al menos 250 posesiones y desviación
absoluta inferior a 0,5, 77 lideran su serie.

## Estabilidad

| Contraste | Mismo líder de 450 | Pares comunes | Correlación de puestos |
|---|---:|---:|---:|
| P de v1 con nuevo cuadre | 383 | 10.985 | 0,965 |
| Defensa A | 438 | 10.985 | 0,994 |
| Referencia −1 | 446 | 10.985 | 0,974 |
| Referencia −3 | 447 | 10.985 | 0,979 |
| Partidos pares frente a impares | 177 | 9.703 | 0,436 |

Se compara el primer puesto de cada lista completa. Para la correlación de Pearson
se calculan los puestos percentiles dentro de cada serie entre jugadores comunes.
Se numeran los partidos cronológicamente desde 1 y se recalcula cada mitad,
incluidos el centrado y el cuadre. Cambiar los partidos afecta más que cambiar la referencia.

## Dos márgenes del 95 %

Con r = máx(100, 2 × minutos de regular) y n posesiones individuales en la serie,
los semianchos por 100 posesiones individuales responden a preguntas distintas.

- **Lo que aportó en esos partidos.** A = 1,96 × √(1,9² + 2153/r). El acierto o
  desacierto de esa serie forma parte de lo que ocurrió. Quedan el error de P
  y el de la referencia de regular.
- **Su nivel real durante la serie.** B = 1,96 × √(1,9² + 2153/r + 2153/n).
  Para inferir el rendimiento subyacente también cuenta la variación de S.
  Se usa un mínimo de una posesión para dividir.

Si falta la regular se toma r = 100. Para el acumulado se multiplica cada
semiancho por n/100. Para la comparación entre series se multiplica el acumulado
por 100 y se divide por las posesiones del equipo. El empate exige una distancia
estrictamente menor que la raíz de la suma de cuadrados de los dos semianchos
de aportación en la misma escala. Solo 81 de 450 segundos quedan separados del líder.

Con semilla 42 se simularon 3.000 series de 3 a 7 partidos y 96 posesiones por
equipo y encuentro. Cinco parejas por equipo se reparten la pista, con el titular
entre el 52 % y el 92 %. Se usan de 0 a 3.000 minutos de regular, de 0 a 9 campañas
previas y errores normales independientes por lado. El nivel inicial tiene
desviación 2 y el cambio verdadero varianza 2,81/2 por lado. P añade varianza
1,9²/2. Tanto R como S incorporan ruido de varianza 1833 en ataque y 320 en defensa
divididas por sus respectivas posesiones. Se simula S ya corregida por rival.
El marcador usa las aportaciones con ese mismo ruido, base 110 y varianza residual
(12900 − 5 × 2153) dividida por las posesiones del equipo. Se aplican centrado,
regla de experiencia y cuadre.

En 60.000 casos, A cubre el **95,61 %** al comparar con el nivel de la serie
más el ruido de S. B cubre el **95,21 %** al comparar con el nivel sin ese ruido.
La cobertura depende de estos supuestos. En partidos reales ambas verdades son
desconocidas, y los coeficientes del rival y las varianzas se estimaron en estos años.

## Camino al anillo

La [fórmula de v2](contratos_ml.md#dificultad-previa-y-dificultad-observada)
sustituye la bonificación por ronda de `413e649`. El cambio de criterio se hizo
tras examinar los resultados de v1. Para reflejar cuánto costó ganar se tienen
en cuenta las derrotas, los finales ajustados, la fuerza del rival y la localía.
El umbral de cinco puntos y los pesos son convenciones descriptivas. Una victoria
amplia tras una prórroga puede quedar fuera de los partidos ajustados. Perder
partidos también puede reflejar un mal rendimiento propio.

Los pesos escritos son 50 % para derrotas, 25 % para partidos ajustados, 20 %
para fuerza del rival y 5 % para localía. Al dividir la covarianza de cada término
con la dificultad por la varianza de la dificultad en las 450 series se obtiene
**80 %, 9 %, 7 % y 4 %**. Las derrotas explican más variación porque sus valores
difieren mucho entre series.

En cada ronda se pondera la aportación por 100 posesiones del equipo. Usar el acumulado daría
peso a la duración por dos vías, las ocasiones de sumar y las derrotas. Los pesos
normalizados van de 0,734 a 1,298. De 30 campeones, la serie más exigente fue
la primera ronda en 2 casos, las semifinales de conferencia en 8, las finales
de conferencia en 7 y las Finales en 13. En 2014 San Antonio tuvo el mayor
peso ante Dallas (4-3, 1,175) y un peso de 0,911 ante Miami en las Finales (4-1).

Frente al acumulado simple cambian 38 puestos de 398 en 15 temporadas. Ese contraste mezcla
la normalización por posesiones del equipo con el efecto de los pesos. Si mantenemos la misma
escala y comparamos con `unweighted_per100_team`, los pesos cambian 54 puestos en 14 temporadas.
**En ninguna de las 30 cambia el primero.** Frente a v2 cambian 57 puestos y tampoco cambia ningún líder. James en 2016
pasa de 12,67 con pesos iguales a 12,98 puntos por 100 del equipo. Jokić en 2023
pasa de 13,71 a 13,76.

## Límites

- Se describe lo ocurrido. Box score y marcador comparten canastas. No se puede
  inferir cuántos partidos se habrían perdido sin un jugador. Esa pregunta
  requiere T-52 y revisar la escala de su coeficiente, calibrado con v1.
- El box score recoge poco de la defensa de una serie y ahí domina el nivel previo.
  La auditoría detectó sesgo por 100 posesiones de +1,5 en bases, +1,1 en
  escoltas, −1,4 en ala-pívots y −1,6 en pívots.
  Se publica también el puesto por posición sin corregir esos valores.
- P usa coeficientes ajustados con temporadas posteriores. El centrado utiliza
  los playoffs completos. Estos resultados no deben alimentar una predicción.
- Todos los puntos valen lo mismo independientemente del momento del partido.
- Se compararon siete fórmulas en estas mismas series. Los playoffs de 2027
  serán la primera prueba independiente si se conserva el método.
