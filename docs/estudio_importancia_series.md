# T-22 · Contribución individual en playoffs, 1997–2026

¿Puede liderar una serie alguien que simplemente mantenga su nivel habitual? Sí.
En las Finales de 2023, Jokić apenas superó su referencia de regular (+0,17
desviaciones) y quedó primero con 64,2 ± 14,5 puntos de contribución. La
clasificación combina cuánto aportó por posesión y cuánto jugó. El cambio
frente a su propia regular se muestra aparte.

**Los márgenes son nominales.** En la simulación con impactos conocidos solo
cubrieron el 69,8 % de los casos. Incluso con ese margen, en 358 de las 450
series el segundo queda igualado con el primero. Conviene enseñar juntos el
orden, el margen y los empates.

## Reproducir

Con Gold y el RAPM de cierre de T-58 disponibles, ejecutar desde la raíz

```sh
python -m src.ml.series_importance
python -m src.ml.series_validation
```

El primer comando genera los tres [Parquet de F8](contratos_ml.md#datamlseries_importanceplayer_seriesparquet-f8).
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
Las 464 series anteriores a 1997 quedan pendientes de otra metodología.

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
3. **Regular R.** Se usa el margen medio del equipo principal. El peso de la
   estimación es minutos / (minutos + 200). El resto se asigna a −1 y −0,5.
4. **Serie S.** Se usan los totales individuales de la serie por 100 posesiones
   (denominador mínimo de una posesión). Para n partidos, el margen usado es
   (margen acumulado + n × margen medio de regular del rival + 5 × margen medio
   propio de regular) / (n + 5).
5. **Cambio.** A S − R se le resta su media en los playoffs de ese año ponderada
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
   en filas con al menos 60 posesiones, se obtiene √(3,024659 + 1.782,353231 / posesiones).

## Comprobaciones

Primero se reprodujo el prototipo sin atenuación defensiva por experiencia.
Las siete referencias coinciden al redondear. Tras activar la regla cambia
el cuadre de ambos equipos, por lo que también pueden variar los veteranos.

| Finales | Referencia y réplica en puntos | Publicado con margen nominal | Frente a lo esperado |
|---|---:|---:|---:|
| Jordan 1997 | 56,0 | 56,0 ± 16,8 | +0,35 |
| O’Neal 2004 | 40,4 | 40,4 ± 14,2 | +0,07 |
| James 2015 | 65,8 | 65,8 ± 19,7 | −0,07 |
| Curry 2015 | 39,0 | 38,9 ± 18,4 | −1,59 |
| James 2016 | 96,0 | 96,0 ± 20,7 | +1,92 |
| Jokić 2023 | 64,3 | 64,2 ± 14,5 | +0,17 |
| Wembanyama 2026 | 45,6 | 45,6 ± 14,1 | −1,09 |

| Diagnóstico | Réplica | Publicado |
|---|---:|---:|
| Cambio de error cuadrático dentro del partido frente a P, IC del 95 % | −0,909 % [−1,019, −0,803] | −0,909 % [−1,019, −0,802] |
| Pendiente del margen real sobre el reconstruido | 0,983 | 0,983 |
| Desviación del error del margen por serie, puntos | 2,67 | 2,67 |
| Líderes que cambian por el cuadre | 27 | 28 |
| Líderes que cambian con v1 antes del cuadre | 60 | 57 |
| MVP de las Finales primero / entre los dos primeros del campeón | 25 / 27 de 30 | 25 / 27 de 30 |
| Estrellas que mantienen el nivel y lideran la serie | 76 de 120 | 75 de 120 |
| Primero separado del segundo por el margen nominal | 89 de 450 | 92 de 450 |

Una estrella que mantiene el nivel tiene P ≥ 7, al menos 250 posesiones y
desviación absoluta inferior a 0,5. El error dentro del partido se centra por equipo
atacante y partido y se pondera por posesiones. Solo para ese diagnóstico se
omiten los ataques con denominador cero. El intervalo usa 1.000 remuestreos
pareados de temporadas con semilla 3. El margen reconstruido suma los impactos
en puntos de cada equipo y resta los del rival. Puede haber diferencias pese
al cuadre exacto por 100 porque se promedian posesiones de ataque y defensa.

## Estabilidad e incertidumbre

| Contraste | Mismo líder de 450 | Pares comunes | Correlación de puestos |
|---|---:|---:|---:|
| P de v1 | 382 | 10.985 | 0,965 |
| Defensa A | 437 | 10.985 | 0,994 |
| Referencia −1 | 444 | 10.985 | 0,974 |
| Referencia −3 | 446 | 10.985 | 0,979 |
| Partidos pares frente a impares | 178 | 9.703 | 0,438 |

Se compara el primer puesto de cada lista completa. Para la correlación de Pearson
se calculan los puestos percentiles dentro de cada serie entre jugadores comunes.
Se numeran los partidos cronológicamente desde 1 y se recalcula cada mitad,
incluidos el centrado y el cuadre. Cambiar los partidos afecta más que cambiar la referencia.

El semiancho nominal es 1,96 × 1,9 × posesiones / 100. Se consideran igualados dos
jugadores si su distancia es estrictamente inferior a la raíz de la suma de
cuadrados de sus semianchos. Esta aproximación solo propaga el error previo.

Con semilla 42 se simularon 3.000 series de 3 a 7 partidos equiprobables y 96
posesiones por equipo y partido. Cinco parejas por equipo se reparten la pista,
con el titular entre el 52 % y el 92 %. Por lado se genera nivel normal de
desviación 2 y cambio normal de varianza 3,02 / 2. Se añade ruido independiente
de varianza 1,9² / 2 a P y 1.782 / (2 × posesiones) al cambio observado. R es el
nivel inicial. Los puntos de equipo se generan por Poisson a partir de los
impactos verdaderos y una base de 110. Se asignan de 0 a 9 temporadas previas
y se repiten el centrado, la regla defensiva y el cuadre.

El margen cubre la contribución verdadera en el **69,8 % de 60.000 casos**,
el 62,0 % por debajo de 250 posesiones y el 80,7 % a partir de 250. Esta prueba
depende del ruido supuesto. La cobertura real en la NBA es desconocida.
El margen se conserva tal como se especificó y debe identificarse como nominal.

## Comparar actuaciones entre series

El acumulado permite ordenar a los compañeros. Para comparar actuaciones entre
eliminatorias se divide por todos los partidos de la serie, incluso si el jugador
se perdió alguno. Esta media recoge su tiempo en cancha y sigue dependiendo del
ritmo y las prórrogas. El impacto por 100 posesiones mide el nivel mientras jugó.
Puede ser muy ruidoso con pocos minutos. Cada margen se muestra en su propia unidad.

| Finales | Partidos de la serie | Por partido | Impacto por 100 | Acumulado |
|---|---:|---:|---:|---:|
| James 2016 | 7 | 13,72 ± 2,96 | 15,28 ± 3,72 | 96,01 ± 20,69 |
| O’Neal 2002 | 4 | 13,68 ± 2,90 | 15,56 ± 3,72 | 54,70 ± 11,60 |

Las dos actuaciones con mayor contribución por partido en las Finales de 1997–2026
quedan prácticamente igualadas. La diferencia acumulada refleja en gran medida
que James disputó tres encuentros más.

## Camino al anillo

La [fórmula de v2](contratos_ml.md#dificultad-previa-y-dificultad-observada)
sustituye la bonificación por ronda de `413e649`. El cambio de criterio se hizo
tras examinar los resultados de v1. Para reflejar cuánto costó ganar se tienen
en cuenta las derrotas, los finales ajustados, la fuerza del rival y la localía.
El umbral de cinco puntos y los pesos son convenciones descriptivas. Una victoria
amplia tras una prórroga puede quedar fuera de los partidos ajustados. Perder
partidos también puede reflejar un mal rendimiento propio.

En cada ronda se pondera la contribución por partido. Usar el acumulado daría
peso a la duración por dos vías, las ocasiones de sumar y las derrotas. Los pesos
normalizados van de 0,734 a 1,298. De 30 campeones, la serie más exigente fue
la primera ronda en 2 casos, las semifinales de conferencia en 8, las finales
de conferencia en 7 y las Finales en 13. En 2014 San Antonio tuvo el mayor
peso ante Dallas (4-3, 1,175) y un peso de 0,911 ante Miami en las Finales (4-1).

Frente al acumulado simple cambian 34 puestos de 398 en 14 temporadas.
**En ninguna de las 30 cambia el primero.** En 2016 James acumuló 249,7 puntos.
La media de sus cuatro aportaciones por partido pasa de 11,43 con pesos iguales
a 11,71 al ponderar la dificultad.

## Límites

- Se describe lo ocurrido. Box score y marcador comparten canastas. No se puede
  inferir cuántos partidos se habrían perdido sin un jugador. Esa pregunta
  requiere T-52 y revisar la escala de su coeficiente, calibrado con v1.
- El box score recoge poco de la defensa de una serie y ahí domina el nivel previo.
  La auditoría detectó sesgo posicional de +1,28 en bases y −1,48 en pívots.
  Se publica también el puesto por posición sin corregir esos valores.
- P usa coeficientes ajustados con temporadas posteriores. El centrado utiliza
  los playoffs completos. Estos resultados no deben alimentar una predicción.
- Todos los puntos valen lo mismo independientemente del momento del partido.
- Se compararon siete fórmulas en estas mismas series. Los playoffs de 2027
  serán la primera prueba independiente si se conserva el método.
