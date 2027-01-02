# T-22 · Contribución individual antes de 1997

**Se pueden ordenar actuaciones dentro de una misma serie con reservas.** Al reconstruir
una eliminatoria moderna con los datos típicos de 1984–1996, el líder de la versión con
quintetos conserva el primer puesto en el 86 % de los casos. Con los datos de 1963–1973
lo conserva en el 67 %. En esta última época los valores altos aún se comprimen. Se separan los
rankings por método, incluso al usar la misma unidad de puntos por 100 posesiones del equipo.

## Cobertura

| Temporadas | Series | Partidos valorados | Jugadores-serie valorados | Con minutos estimados | Segundo igualado con el líder |
|---|---:|---:|---:|---:|---:|
| 1984–1996 | 195 | 935 | 4.439 | 0 | 171 |
| 1974–1983 | 102 | 486 | 2.240 | 18 | 95 |
| 1963–1973 | 69 | 377 | 1.460 | 220 | 69 |
| 1947–1962 | 98 | — | — | — | — |

En 1947–1962 hay 1.437 filas de estadísticas en 73 series. Faltan 991 totales de minutos,
701 de rebotes y 687 de asistencias. Se conserva el nulo cuando falta una aparición en el
cálculo de una estadística. De otras 25 series solo se ofrece el resultado y la cobertura.
Evitar inferir la importancia de un jugador a partir de sus puntos sin tiempo de juego.

En 1963–1973 entran en el grupo de cabeza 14,2 de 21,2 jugadores por serie de media
(antes de la corrección, 15,2). En las 69 series el segundo queda dentro del margen del
primero. La API y la web mostrarán el grupo sin destacar un ganador.

## Ajuste por liga

Las relaciones en valores brutos cambian con la época. Una prueba consiste en aprender
el OBPM de regular en 1997–2026 y reconstruirlo en los años anteriores con todos los
campos, usando jugadores con al menos 500 minutos. Al ajustar por liga, la raíz del error
cuadrático medio ponderado por minutos baja de 0,93 a 0,40 en 1980–1983 (primeros años
con triples) y de 0,67 a 0,45 en 1984–1996. Esta comprobación de la escala ofensiva
no garantiza que las relaciones defensivas sean estables.

Para cada estadística por 100 usamos **tasa − media de su liga + media moderna**.
La primera media se calcula sobre la regular de ese año ponderando por minutos solo
a quienes tienen el campo. La segunda es la media simple de las 30 medias de 1997–2026.
Se aplica tanto al entrenar como al calcular P, R y S. La serie se compara con su regular.
El BPM y el margen del equipo se mantienen en sus unidades originales.

Antes de 1974, las tasas de regular y sus medias se estiman con
`4.800 × total / (minutos × ritmo del equipo principal)`. La emulación básica reproduce
esta limitación en el año evaluado. El impacto medio por 100 ponderado por posesiones
en 1963–1973 pasa de −0,23 a +0,81 con el conjunto de correcciones. Para 2011–2026 sigue
en +1,33. El cuadre con el marcador fija diferencias entre equipos y permite que toda
una liga se desplace en la misma dirección.

## Reconstrucción

1. **Tiempo y posesiones.** Estimamos las posesiones como 0,97 × ritmo medio de regular
   de ambos equipos × minutos / 48. Sin el factor, el total de 1997–2026 supera en un 2,7 % al
   de los quintetos. Para los equipos clasificados en 1984–1996, la aproximación por 48 minutos
   con tiros, tiros libres, rebotes ofensivos y pérdidas baja de 99,66 en regular a 96,13
   en playoffs. El factor es común y aproximado. Se incluyen prórrogas. Si falta la duración suponemos
   48 minutos. Para cada jugador usamos sus propios minutos. Cuando faltan minutos
   individuales repartimos solo el tiempo pendiente hasta completar cinco jugadores en pista,
   en proporción a sus minutos por partido de regular, con peso mínimo de uno. Nadie puede
   superar la duración del partido. `minutes_estimated` identifica a los afectados.
2. **Nivel previo P.** En las regulares de 1997–2026, con al menos 500 minutos, ajustamos
   dos regresiones lineales ponderadas por minutos para aproximar el ataque corregido y la
   defensa B de T-58. Desde 1974 usamos OBPM y DBPM de regular del año y del inmediatamente
   anterior, ponderados por minutos / (minutos + 500) y minutos / (minutos + 1.000)
   respectivamente. En debutantes los retardos valen cero. Si a un veterano le falta
   alguno, aplicamos una regresión sin ambos retardos. Un cero observado se conserva.
   Esto afecta a los veteranos de 1974 y a 33 jugadores de 1977, de los que 11 cumplen
   el filtro original de la auditoría (más de una campaña previa y al menos 250 posesiones en
   alguna serie). Al ocultar la campaña anterior de los veteranos modernos en 1998–2026
   y apartar el año evaluado y el siguiente del ajuste, el error de P en ataque baja de
   0,85 a 0,71 y en defensa de 0,93 a 0,90 en la prueba previa al ajuste por liga.
   Desde 1974 se añaden tapones, robos, rebotes defensivos y asistencias por 100 posesiones.
   Para 1963–1973 usamos puntos,
   tiros de campo y libres intentados, rebotes, asistencias y faltas, convertidos a tasas
   con los minutos y el ritmo del equipo principal. Ambas versiones incluyen el margen
   medio por partido del equipo principal. El cálculo es retrospectivo
   y queda excluido de cualquier pronóstico histórico.
3. **Cambio en el box score.** Con la misma muestra de entrenamiento estimamos OBPM y DBPM
   a partir de las estadísticas básicas por 100 y del margen del equipo. Ampliamos los
   campos con tapones, robos y desglose de rebotes desde 1974, pérdidas desde 1978 y triples
   anotados desde 1980. Si falta un dato de un jugador, se omite esa variable para ambos
   equipos en la regular R y la serie S. Si falta parte del desglose se intenta usar el
   total de rebotes. `box_fields` registra la selección exacta. Incluso en 1984–1996
   faltan campos en dos series. R y S emplean el contexto de equipo de la
   [versión moderna](estudio_importancia_series.md). Los límites son [−15, 20] en ataque
   y [−10, 12] en defensa.
4. **Resultado.** P recibe todo el peso desde 500 minutos. Por debajo, su peso es minutos / 500.
   R conserva minutos / (minutos + 200). En ambos casos el resto va a (−1, −0,5). Seis jugadores-serie sin regular reciben solo esa referencia.
   Conservamos el ajuste por rival de S − R, el centrado por temporada, el menor peso
   defensivo inicial de los jóvenes y el reparto del residuo del marcador de v3. Los
   errores base se estiman en la validación enmascarada descrita más abajo. Toda la etapa 1963–1973 tiene la
   marca de baja fiabilidad. Sin quintetos no se ofrecen +/- ni on/off individuales.
5. **Camino al título.** Se mantienen los pesos de dificultad de v3, sin premio automático
   a las Finales. Entre 1963 y 2026 hay tres campeones que jugaban dos series, dieciséis
   con tres y cuarenta y cinco con cuatro. La media incluye todas las series que jugó el
   campeón. Una exención no añade una serie y una ausencia del jugador aporta cero.

## Qué se pierde al quitar información

Con Gold y el cierre de T-58 disponibles, ejecutar desde la raíz

```sh
python -m src.ml.series_importance
python -m src.ml.series_history_validation
```

El segundo comando reproduce las 450 eliminatorias modernas sin usar sus quintetos para
calcular las valoraciones históricas. Para cada serie sortea, con reemplazo y semilla 42,
el conjunto de campos observados en una eliminatoria histórica de la época. Ambos equipos
reciben el mismo conjunto. En el ajuste de las regresiones se excluyen la temporada evaluada
y la siguiente, que podría contener el BPM evaluado como antecedente. La referencia de
T-58 es común. Este ejercicio mide cuánto se parece la reconstrucción a v3 en la NBA
moderna. No evalúa la exactitud real de las clasificaciones antiguas.

| Datos imitados | Mismo líder / 450 | IC95 de la proporción | Líder moderno en el top 3 | Correlación de puestos | Error absoluto medio | Diferencia media del líder moderno |
|---|---:|---:|---:|---:|---:|---:|
| 1984–1996 | 386 | 82,9–88,7 % | 449 | 0,948 | 0,384 | −0,425 |
| 1974–1983 | 371 | 78,7–86,4 % | 441 | 0,917 | 0,496 | −0,581 |
| 1963–1973 | 302 | 62,9–71,3 % | 426 | 0,830 | 0,783 | −2,014 |
| 1963–1973, ocultando minutos en el 15 % de partidos | 302 | 62,7–71,3 % | 426 | 0,830 | 0,784 | −2,020 |

El intervalo de coincidencia usa 2.000 remuestreos por temporadas, semilla 42. El orden
se compara con los percentiles dentro de cada serie. Las dos últimas columnas están en
puntos por 100 posesiones del equipo. La última selecciona a los líderes de v3 y resta
su valor de v3 al reconstruido. Parte de esa diferencia puede deberse a seleccionar
los máximos de la referencia. Ocultar minutos al azar apenas cambia el resultado agregado,
pero las ausencias de registro históricas podrían seguir otro patrón.

## Comparación con el primer cálculo de la PR (`9428899`)

La mejora está en la magnitud. Para el error cuadrático medio (ECM) del impacto individual
usamos las actuaciones con al menos 250 posesiones de v3. La pendiente se estima con constante
sobre todas las aportaciones por 100 del equipo, con v3 como respuesta. El sesgo resta v3
a la aportación del jugador que encabeza **la estimación** en cada serie.

| Datos imitados | ECM antes → ahora | Cambio e IC95 | Pendiente | Sesgo del líder estimado | Coincidencias / 450 | Cambios de primero en las series históricas |
|---|---:|---:|---:|---:|---:|---:|
| 1984–1996 | 1,7665 → 1,3764 | −22,1 % [−26,5, −17,6] | 1,129 → 1,003 | −0,969 → −0,200 | 390 → 386 | 18 de 195 |
| 1974–1983 | 2,4592 → 2,1478 | −12,7 % [−17,0, −8,2] | 1,126 → 1,000 | −0,957 → −0,195 | 374 → 371 | 14 de 102 |
| 1963–1973 | 5,7354 → 5,0208 | −12,5 % [−15,4, −9,1] | 1,227 → 1,069 | −1,782 → −0,900 | 307 → 302 | 3 de 69 |

Al remuestrear las mismas temporadas para ambos cálculos (2.000 veces, semilla 42),
los IC95 del cambio en coincidencias son [−13, +5], [−12, +7] y [−15, +5]. Todos incluyen
el cero. Se conserva el primer puesto en los 34 caminos históricos al título. La referencia
de Claude usaba factor 0,974 y omitía la corrección de BPM ausente en la emulación.
Aquí se usa 0,97 con la misma regla de veteranos para todas las temporadas aplicables.

### Márgenes orientativos

Se toma el primero de cada serie según la estimación enmascarada, sin exigir 250 posesiones.
Sobre esos 450 casos se calcula **√(1,9² + media de (impacto estimado − impacto v3)²)**.
Se usa el impacto individual por 100 en pista. Los resultados son 2,2582, 2,4504 y 3,2417.
Para evitar redondear a la baja se usan 2,3, 2,5 y 3,3 en la [fórmula de los márgenes](contratos_ml.md).
Son mínimos empíricos bajo el supuesto de errores independientes. No incluyen el error de
trasladar relaciones de la NBA moderna a otra época. La cobertura histórica del 95 % sigue
sin comprobarse.

## Ejemplos de lectura

En las Finales de 1991 Jordan encabeza el orden con 15,00 ± 4,18 por 100 posesiones de
Chicago. En las de 1996 Pippen queda primero con 6,75 ± 4,02 y Jordan alcanza 5,48 ± 4,07.
La separación es demasiado pequeña para distinguirlos con el criterio de incertidumbre.
En el camino completo de 1996 también encabeza Pippen (8,52 frente a 7,94).
Se mantienen los resultados sin ajustar coeficientes por nombres ni por votos.
