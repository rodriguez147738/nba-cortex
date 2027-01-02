# T-22 y T-61 · Contribución individual antes de 1997

**Se pueden ordenar actuaciones dentro de una misma serie con reservas.** Al reconstruir
una eliminatoria moderna con los datos típicos de 1984–1996, el líder de la versión con
quintetos conserva el primer puesto en el 86 % de los casos. Con los datos de 1963–1973
lo conserva en el 67 %. En esta última época los valores altos aún se comprimen. Se separan los
rankings por método, incluso al usar la misma unidad de puntos por 100 posesiones del equipo.

## Cobertura

| Temporadas | Series | Partidos valorados | Jugadores-serie valorados | Con minutos estimados | Segundo igualado con el líder |
|---|---:|---:|---:|---:|---:|
| 1984–1996 | 195 | 935 | 4.439 | 0 | 169 |
| 1974–1983 | 102 | 486 | 2.240 | 18 | 95 |
| 1963–1973 | 69 | 377 | 1.460 | 220 | 69 |
| 1947–1962 | 98 | — | — | — | — |

En 1947–1962 hay 1.437 filas de estadísticas en 73 series. Faltan 991 totales de minutos,
701 de rebotes y 687 de asistencias. Se conserva el nulo cuando falta una aparición en el
cálculo de una estadística. De otras 25 series solo se ofrece el resultado y la cobertura.
Evitar inferir la importancia de un jugador a partir de sus puntos sin tiempo de juego.

En 1963–1973 entran en el grupo de cabeza 12,2 de 21,2 jugadores por serie de media
(14,2 en v1). En las 69 series el segundo queda dentro del margen del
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
en 1963–1973 pasa de −0,23 en el prototipo a +0,81 en v1 y +1,13 en v2. Para 2011–2026 sigue
en +1,33. El cuadre con el marcador fija diferencias entre equipos y permite que toda
una liga se desplace en la misma dirección.

## Reconstrucción

1. **Tiempo y posesiones.** En 182 de 195 series de 1984–1996 y 8 de 102 de 1974–1983 hay
   `fga`, `fta`, `orb` y `tov` en los dos equipos de todos los partidos. Estimamos las posesiones
   de cada partido como la media de `fga + 0,44 × fta − orb + tov` de ambos equipos multiplicada
   por 0,973078. Este factor se recalcula como la suma de las posesiones de los quintetos
   (media de ambos lados) dividida por la suma de las estimaciones sin escalar en los mismos
   partidos de playoffs de 1997–2026. A cada jugador le corresponde la fracción de partido
   que jugó. Los ratings y la media de anotación por 100 de esa fase usan los nuevos totales.

   Si falta algún dato en la serie o es anterior a 1974, usamos 0,97 × ritmo medio de regular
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
   con los minutos y el ritmo del equipo principal. Para P sustituimos en esa etapa el
   margen medio por cinco variables. Son ORtg menos la media de la liga, media de la liga
   menos DRtg, minutos por partido menos 24 y sus dos productos con los ratings centrados.
   Las medias de equipo dan el mismo peso a cada club. Para los traspasados ponderamos
   por los minutos en cada equipo, excluyendo TOT y las filas que agregan varios equipos.
   Desde 1974 se mantiene el margen del equipo principal y se añaden los dos coeficientes
   por partido de la sección siguiente. El cálculo es retrospectivo.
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

## Señal por partido de regular, solo para la P de 1974–1996

`series_signal.py` estima qué parte del ataque y de la defensa del equipo sigue asociada
a la presencia de cada jugador después de descontar su nivel de referencia. Es una
asociación con los minutos de juego. Sin los diez jugadores en pista en cada tramo no
identifica los emparejamientos ni demuestra causalidad.

1. Partimos de 59.121 partidos de regular de 1972 a 2026. Para cada ataque estimamos
   las posesiones con la media del box de ambos lados y la escalamos a la suma del
   ritmo de regular por duración en los mismos partidos del año. Si falta información
   usamos los intentos de campo + 0,44 × libres con su propia escala, y en último término
   el ritmo por duración. Las aproximaciones brutas deben superar 50 y las ajustadas
   quedar entre el 75 % y el 130 % de la referencia de ritmo. El objetivo es la anotación
   por 100 menos su media de equipo-partido de esa temporada.
2. Restamos la suma de P ofensiva propia y sumamos la P defensiva rival, con cada
   jugador ponderado por minutos / duración. Es la P de la PR #36, con su versión
   básica para 1972 y 1973. Desde 1997 se ajusta excluyendo el año al que corresponde
   y el posterior que lleva su BPM retardado. Esta referencia es retrospectiva.
3. Para el año s ajustamos una ridge sobre esas diferencias en las regulares s, s−1,
   s−2 con pesos 1, 0,7 y 0,49. La matriz tiene una columna de ataque por jugador con
   su fracción de partido y otra defensiva con la fracción de sus minutos como rival
   cambiada de signo. La penalización es 40. Cancha (+0,5 o −0,5) y constante quedan
   libres. No hay efectos fijos de equipo. Una defensa positiva indica menos puntos
   recibidos. Esos dos coeficientes entran en ambas regresiones de P, incluida la de
   veteranos sin BPM anterior. Se calculan también en la muestra de entrenamiento moderna.
4. Los partidos de playoffs y los de regulares posteriores quedan fuera de cada ventana.
   El cálculo de P aprovecha las relaciones aprendidas en temporadas modernas. No es
   una simulación de lo que se habría podido pronosticar entonces.

### Qué ocurre cuando faltan minutos

Faltan 9.021 tiempos individuales en 1.208 combinaciones de partido y equipo. El reparto
inicial usa los minutos por partido del jugador y la diferencia entre sus puntos, tiros
intentados, rebotes y faltas y su media con ese club. Se estima con registros conocidos
de la misma regular. Alternamos ajustes al total del jugador en ese equipo y a los cinco
jugadores por minuto de partido. Cada aparición queda entre cero y la duración, también
en las prórrogas. Se conservan las actuaciones registradas siempre que sea posible.

No hay una solución exacta para todos los totales. En 105 de los 119 equipos-temporada
con huecos, la suma que falta por partidos difiere de la que falta por jugadores. En ocho
casos el tiempo individual pendiente es negativo o superior a todos los minutos disponibles.
En tres equipos-partido con huecos incluso los minutos conocidos exceden la capacidad.
En estos tres se reduce el exceso en los tiempos conocidos para poder cuadrar el partido.

Se exige que cada equipo-partido imputado sume cinco veces su duración. Si los totales
de temporada son incompatibles, se minimiza la suma de los errores individuales al
cuadrado divididos por el número de huecos de cada jugador en ese club. El error absoluto
medio de temporada es de 1,03 minutos en los 1.289 jugadores-equipo con huecos, con máximo
de 12. Se mantienen los redondeos de partidos sin huecos, con el mismo límite de duración.
Estos ajustes solo existen en memoria.

## Validación de T-61

Con Gold y el cierre de T-58 disponibles, ejecutar desde la raíz en una copia

```sh
python -m src.ml.series_importance --output-dir RUTA_PRIVADA
python -m src.ml.series_history_validation
```

### Comparación en las 450 eliminatorias modernas

Para cada serie se sortea con reemplazo una serie histórica de la época y se toma de ella
tanto el conjunto de campos disponibles como la posibilidad de usar posesiones del box.
Los dos equipos reciben la misma máscara. Se emula la pérdida de información y se compara
con la aportación calculada con v3. La referencia de T-58 es común. Esta prueba mide
parecido a v3, sin establecer la exactitud real del orden en las series antiguas.

La regresión final excluye los años s−2 a s+2 inclusive en todas las variantes, incluida
la referencia v1. Así no se comparten partidos entre ventanas vecinas. Los valores v1
de la tabla corresponden a esta nueva validación de la PR #36. El ECM es el error
cuadrático medio del impacto individual por 100 en pista en las mismas actuaciones con
al menos 250 posesiones observadas de v3. Se comparan las mismas claves y se remuestrean
temporadas completas por parejas 2.000 veces con semilla 42, tanto aquí como en el
contraste de cambios de plantilla.

| Cobertura imitada | Variante | ECM | Cambio del ECM e IC95 | Mismo primero / 450 | Diferencia e IC95 |
|---|---|---:|---:|---:|---:|
| 1984–1996 | v1 | 1,3799 | — | 386 | — |
| | Solo posesiones disponibles | 1,3166 | −4,58 % [−6,47, −2,79] | 387 | +1 [−2, +4] |
| | Solo señal de regular | 1,3435 | −2,64 % [−4,16, −1,01] | 387 | +1 [−6, +8] |
| | **v2 conjunta** | **1,2819** | **−7,10 % [−9,51, −4,66]** | 389 | +3 [−3, +10] |
| 1974–1983 | v1 | 2,1506 | — | 370 | — |
| | Solo posesiones disponibles | 2,1454 | −0,24 % [−0,56, +0,07] | 370 | 0 [0, 0] |
| | Solo señal de regular | 2,1102 | −1,88 % [−3,01, −0,74] | 369 | −1 [−8, +5] |
| | **v2 conjunta** | **2,1054** | **−2,10 % [−3,25, −0,94]** | 369 | −1 [−8, +5] |
| 1963–1973 | v1 | 5,0447 | — | 303 | — |
| | **v2 equipo y minutos** | **4,8630** | **−3,60 % [−5,09, −2,15]** | 301 | −2 [−9, +6] |

Las estimaciones de impacto mejoran en las tres etapas. Todos los intervalos del cambio
de aciertos del primero incluyen el cero. La correlación de percentiles dentro de cada
serie es 0,949, 0,917 y 0,836 respectivamente. El líder de v3 conserva un puesto entre los
tres primeros en 448, 442 y 430 de 450 series. Ocultar los minutos de un 15 % de partidos
al azar en la emulación básica da un ECM de 4,875 y 301 coincidencias.

Como contraste con el experimento de Claude, con todos los box de equipo modernos
disponibles en 1984–1996 el ECM cae a 1,2777 (−7,41 % [−9,85, −4,89]). Al reproducir
la cobertura histórica el beneficio es algo menor. En 1974–1983 el efecto aislado de
las posesiones es incierto porque solo hay ocho series con los datos necesarios.

### Cambios reales de plantilla

Se conserva la P de cada jugador del año s para valorar las rotaciones de s y s+1
con sus minutos reales en cada club. Para los jugadores sin P se utiliza (−1, −0,5).
Por equipo se toma cinco veces la media ponderada de cada lado. Se compara la variación
estimada con el cambio observado de sus ratings relativos a la liga. Se incluyen equipos
con la misma abreviatura en ambos años. Se centran las variaciones dentro de cada
temporada y se descuenta por regresión lineal el nivel ofensivo y defensivo anterior
de ambas diferencias. Se informa del cuadrado de la correlación residual con su signo.
Los años de la primera columna son los de origen, de modo que se llega hasta 1974 y 1997.

| Años de P | Cambios | Lado | R² v1 | R² v2 | Diferencia e IC95 |
|---|---:|---|---:|---:|---:|
| 1963–1973 | 130 | Defensa | 0,026 | 0,088 | +0,062 [+0,012, +0,133] |
| | 130 | Ataque | 0,187 | 0,209 | +0,021 [+0,008, +0,033] |
| 1974–1996 | 534 | Defensa | 0,129 | 0,150 | +0,021 [+0,010, +0,033] |
| | 534 | Ataque | 0,199 | 0,204 | +0,005 [−0,001, +0,011] |

Las dos mejoras de P superan el contraste defensivo. La ganancia en ataque de 1974–1996
no es concluyente. Las posesiones de playoffs no intervienen en esta prueba. Se mantiene
la señal por partido fuera de 1963–1973.

### Incertidumbre y resultados históricos

Como en v1 se calcula **√(1,9² + media de (impacto estimado − impacto v3)²)** sobre
los 450 máximos de cada emulación sin el corte de 250 posesiones. Los valores 2,2402,
2,4454 y 3,2226 se redondean hacia arriba a 2,3, 2,5 y 3,3. Son mínimos empíricos
bajo independencia de errores. Falta el error de trasladar relaciones modernas a otras
épocas. La cobertura histórica del 95 % sigue sin comprobarse.

Respecto a las tablas de la PR #36, cambia el máximo en 4 de 195, 6 de 102 y 4 de 69
series. Los 14 máximos anteriores siguen en el grupo de cabeza. Los 34 caminos al
título conservan el primero. En 1993, Nueva York contra Indiana, valorar los minutos
con las posesiones de cada partido cambia el máximo de Reggie Miller a Doc Rivers.
Aplicar un único factor de posesiones al conjunto de la serie en las filas individuales
reproduce los tres cambios de 1984–1996 del experimento de Claude. Usamos el cálculo
por partido porque un jugador puede perderse precisamente el encuentro de mayor ritmo.

En las Finales de 1991 Jordan aporta 15,89 ± 4,19 por 100 posesiones de Chicago.
En las de 1996 Payton alcanza 6,94 y Pippen 6,85. La diferencia es demasiado pequeña
para distinguirlos con este margen. En el camino de Chicago al título de 1996 encabeza
Pippen con 8,42 frente a 7,92 de Jordan. Ningún nombre o premio interviene en el ajuste.
