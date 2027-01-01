# T-22 · Contribución individual antes de 1997

**Se pueden ordenar actuaciones dentro de una misma serie con reservas.** Al reconstruir
una eliminatoria moderna con los datos típicos de 1984–1996, el líder de la versión con
quintetos conserva el primer puesto en el 87 % de los casos. Con los datos de 1963–1973
lo conserva en el 68 %. Además, los valores altos se comprimen. Por eso se separan los
rankings por método, incluso al usar la misma unidad de puntos por 100 posesiones del equipo.

## Cobertura

| Temporadas | Series | Partidos valorados | Jugadores-serie valorados | Con minutos estimados | Segundo igualado con el líder |
|---|---:|---:|---:|---:|---:|
| 1984–1996 | 195 | 935 | 4.439 | 0 | 175 |
| 1974–1983 | 102 | 486 | 2.240 | 18 | 97 |
| 1963–1973 | 69 | 377 | 1.460 | 220 | 69 |
| 1947–1962 | 98 | — | — | — | — |

En 1947–1962 hay 1.437 filas de estadísticas en 73 series. Faltan 991 totales de minutos,
701 de rebotes y 687 de asistencias. Se conserva el nulo cuando falta una aparición en el
cálculo de una estadística. De otras 25 series solo se ofrece el resultado y la cobertura.
Evitar inferir la importancia de un jugador a partir de sus puntos sin tiempo de juego.

## Reconstrucción

1. **Tiempo y posesiones.** Usamos el ritmo medio de regular de ambos equipos por 48 minutos.
   Para la serie multiplicamos por su duración, con prórrogas. Si falta la duración suponemos
   48 minutos. Para cada jugador multiplicamos por los minutos que disputó. Cuando faltan minutos
   individuales repartimos solo el tiempo pendiente hasta completar cinco jugadores en pista,
   en proporción a sus minutos por partido de regular, con peso mínimo de uno. Nadie puede
   superar la duración del partido. `minutes_estimated` identifica a los afectados.
2. **Nivel previo P.** En las regulares de 1997–2026, con al menos 500 minutos, ajustamos
   dos regresiones lineales ponderadas por minutos para aproximar el ataque corregido y la
   defensa B de T-58. Desde 1974 usamos OBPM y DBPM de regular del año y del inmediatamente
   anterior, ponderados por minutos / (minutos + 500) y minutos / (minutos + 1.000)
   respectivamente. Si falta la campaña anterior su término vale cero. Se añaden tapones,
   robos, rebotes defensivos y asistencias por 100 posesiones. Para 1963–1973 usamos puntos,
   tiros de campo y libres intentados, rebotes, asistencias y faltas, convertidos a tasas
   con los minutos y el ritmo del equipo principal. Ambas versiones incluyen el margen
   medio por partido del equipo principal. Aplicar coeficientes modernos a otras épocas
   presupone que estas relaciones se conservan. Es una reconstrucción retrospectiva
   y queda excluida de cualquier pronóstico histórico.
3. **Cambio en el box score.** Con la misma muestra de entrenamiento estimamos OBPM y DBPM
   a partir de las estadísticas básicas por 100 y del margen del equipo. Ampliamos los
   campos con tapones, robos y desglose de rebotes desde 1974, pérdidas desde 1978 y triples
   anotados desde 1980. Si falta un dato de un jugador, se omite esa variable para ambos
   equipos en la regular R y la serie S. Si falta parte del desglose se intenta usar el
   total de rebotes. `box_fields` registra la selección exacta. Incluso en 1984–1996
   faltan campos en dos series. R y S emplean el contexto de equipo de la
   [versión moderna](estudio_importancia_series.md). Los límites son [−15, 20] en ataque
   y [−10, 12] en defensa.
4. **Resultado.** Para P y R se da peso minutos / (minutos + 200) a la estimación y el
   resto a (−1, −0,5). Seis jugadores-serie sin regular reciben solo esa referencia.
   Conservamos el ajuste por rival de S − R, el centrado por temporada, el menor peso
   defensivo inicial de los jóvenes y el reparto del residuo del marcador de v3. Los
   márgenes usan la misma fórmula con errores base supuestos de 2,3, 2,5 y 2,8, de la
   época más reciente a la más antigua. Expresan mayor incertidumbre al perder
   información. Su cobertura histórica se desconoce. Toda la etapa 1963–1973 tiene la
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
| 1984–1996 | 390 | 83,1–90,2 % | 446 | 0,945 | 0,449 | −1,207 |
| 1974–1983 | 374 | 79,1–87,1 % | 441 | 0,916 | 0,543 | −1,333 |
| 1963–1973 | 307 | 64,2–72,0 % | 427 | 0,826 | 0,829 | −2,748 |
| 1963–1973, ocultando minutos en el 15 % de partidos | 308 | 64,4–72,2 % | 427 | 0,827 | 0,827 | −2,749 |

El intervalo de coincidencia usa 2.000 remuestreos por temporadas, semilla 42. El orden
se compara con los percentiles dentro de cada serie. Las dos últimas columnas están en
puntos por 100 posesiones del equipo. La última selecciona a los líderes de v3 y resta
su valor de v3 al reconstruido. Parte de esa diferencia puede deberse a seleccionar
los máximos de la referencia. Ocultar minutos al azar apenas cambia el resultado agregado,
pero las ausencias de registro históricas podrían seguir otro patrón.

## Ejemplos de lectura

En las Finales de 1991 Jordan encabeza el orden con 13,64 ± 4,18 por 100 posesiones de
Chicago. En las de 1996 Pippen queda primero con 6,86 ± 4,02 y Jordan alcanza 5,73 ± 4,07.
La separación es demasiado pequeña para distinguirlos con el criterio de incertidumbre.
En el camino completo de 1996 también encabeza Pippen (8,37 frente a 7,69).
Se mantienen los resultados sin ajustar coeficientes por nombres ni por votos.
