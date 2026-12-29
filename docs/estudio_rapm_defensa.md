# T-57 · Valoración defensiva de cierre, 1997–2026

Se publican dos estimaciones retrospectivas de la defensa por 100 posesiones.
**A** sirve para valorar la temporada de cara a los premios. **B** añade memoria
defensiva para las fichas y como referencia previa al interpretar una serie.
La unidad de observación sigue siendo la temporada regular de un jugador.
El ataque y la defensa de referencia siguen siendo los de T-56.

## Por qué usar coeficientes comunes

El estudio local de `c86846c` calibraba con las últimas cinco transiciones anuales.
En 1997–2001 reproducía v1 por falta de historia. Entre los jugadores elegibles,
la desviación típica de la defensa saltaba de 1,32 en 2001 a 1,95 en 2002.

Para publicar, cada variante se ajusta una vez con las 29 transiciones de regular
desde 1997 → 1998 hasta 2025 → 2026. El ajuste común corrige también los cinco primeros
años. La dispersión de B pasa de 1,74 en 2001 a 1,82 en 2002 y queda entre 1,54 y
1,92 en las 30 temporadas. La referencia de cada año es la media en pista de su liga.
Una escala común permite comparar cuánto destacó alguien en su contexto. Las ligas
de 1997 y de 2026 siguen teniendo jugadores y estilos distintos.

**La tabla publicada es retrospectiva.** Solo los coeficientes pueden incorporar
información posterior al cierre valorado. La prueba temporal se calcula aparte.
El comando `python -m src.ml.rapm_defense` reproduce la tabla, imprime los coeficientes
y muestra la validación. Véase el [contrato de T-57](contratos_ml.md#t-57--rapm-defensivo-de-cierre).

## Qué conoce el modelo en cada cierre

Se reproducen el RAPM combinado y el ajuste puro anterior con las mismas reglas
de T-56. Los tramos de regular deben tener tanto quintetos como posesiones validados.
Se excluyen por lado las filas sin posesiones. Cada jugador tiene una única estimación
por temporada, aunque haya cambiado de equipo.

### Defensa de referencia y estadísticas

La corrección parte de la defensa de v1. A ella se añaden los porcentajes de tapones,
robos y rebotes defensivos, y las faltas por 100 posesiones. Para reducir la influencia
de muestras pequeñas se multiplica la distancia a la media por `minutos / (minutos + 200)`.
Los datos ausentes reciben la media. A continuación se centra y estandariza cada señal
en la temporada, ponderando por posesiones defensivas.

`history_change` es la diferencia entre la defensa de un ajuste histórico y la de v1.
Ese ajuste utiliza como previa por lado la mitad del BPM actual y la mitad de su
propia estimación anterior. Utiliza el BPM de 1996 para inicializar 1997, con las reglas
de T-51, y la misma penalización de 7.000 de T-56. Tanto A como B conservan la
información previa que ya tenía v1.

### Tiros al aro y triples del rival

Se leen los eventos de regular de Eoin Moore en Bronze. Para los ocho partidos de
regular de 2020 con datos cortados se usa íntegramente la copia de NBA API de T-47.
Se cruza cada lanzamiento con el periodo, reloj y jugadores en pista de Gold.
Si el tiro coincide con una sustitución, se elige el tramo que acaba si el tirador
estaba en pista. Los lanzamientos de equipo se asignan por equipo y reloj.

- **Aro.** Se cuentan los intentos a menos de seis pies según las coordenadas.
  Los tiros de equipo de fin de periodo sin coordenadas son lejanos. Así se conservan
  1.099 tramos de 2026. Cuando falta la posición de un tiro individual se excluye
  el tramo completo del ajuste del aro (2.046 en 2020). La regresión por 100 posesiones
  incluye los diez jugadores, constante, localía y pabellón. En la burbuja se usa una
  sede común. El pabellón recibe el 2 % de la penalización de los jugadores.
  Se selecciona entre 300, 600, 1.000, 1.500 y 2.500 con el error de dos mitades
  por partidos de las regulares anteriores. En 1997 se parte de 1.500. Se invierte
  el signo y se estandariza por exposición defensiva. Un valor positivo indica menos
  tiros rivales cerca del aro. Un jugador sin estimación recibe cero.
- **Triples.** El acierto esperado del tirador se calcula con los demás partidos de
  esa regular y 100 intentos adicionales al acierto de la liga, también sin el partido
  observado. Se conserva el resultado real de los lanzamientos de equipo y de los
  triples desde 40 pies o más, excluidos de ambas tasas. En los demás triples
  individuales se aplica la diferencia de puntos `3 × (probabilidad esperada − acierto)`.
  La ausencia de coordenadas no excluye por sí sola el triple. Se fija el ataque
  del RAPM puro y se reajustan defensa, constante y localía con penalización 2.500.
  `luck` recoge el cambio de la defensa centrado por posesiones.

### Memoria defensiva de B

En cada transición u → u+1 se resta la predicción de v1 en u a lo observado en
la regular u+1. Dentro de cada partido y equipo atacante se centran tanto el residuo
por 100 posesiones (`r`) como el indicador de que el defensor está en pista (`g`),
con las posesiones como peso (`w`).

La memoria en t es `−Σ(w × g × r) / (5.000 + Σ(w × g²))`. Se incluye una vez
cada transición que termina como máximo en t. La penalización se suma una sola vez.
Se empieza en cero, sin descuento por antigüedad ni estandarización. Un valor positivo
indica que con ese defensor el rival anotó menos de lo previsto. Al ajustar s → s+1
se conserva la memoria disponible en s. Los resultados de s+1 se incorporan después.

## Ajuste y comprobación

Se estima una ridge por variante, con todas sus columnas simultáneamente y penalización
50.000 hacia corrección cero. Se suman los valores del quinteto defensor con signo
negativo. Se centra cada predictor y el residuo de v1 dentro del partido por equipo
atacante, ponderando por posesiones. Se corrige solo la defensa. Al publicar se resta
la media de cada defensa por temporada ponderada por posesiones defensivas de toda la
liga, antes de filtrar por participación. El centrado mantiene el orden de los jugadores.

| Variable | A | B |
|---|---:|---:|
| Defensa v1 | −0,1738 | −0,3455 |
| Tapones | 0,4310 | 0,4489 |
| Robos | 0,1512 | 0,1886 |
| Rebote defensivo | 0,0070 | 0,0186 |
| Faltas por 100 | 0,1360 | 0,1332 |
| Cambio histórico | 1,8501 | 1,5908 |
| Aro | 0,3035 | 0,2705 |
| Triples | 0,3336 | 0,3566 |
| Memoria | — | 0,3676 |

Son coeficientes de una corrección conjunta sobre v1. El signo de una variable
aislada, como las faltas, no establece un efecto causal.

### Validación temporal frente a v1

En cada cierre t se ajusta con **todas** las transiciones que ya terminaron,
sin ventana móvil. Se empieza a evaluar en 2002, con cinco transiciones disponibles.
Se congelan las variables y los coeficientes antes de puntuar el destino. Se evalúa
la corrección en la escala original del ajuste, antes del centrado de publicación.
Un jugador ausente en origen recibe los valores de v1 (−1 en ataque y −0,5 en defensa)
y corrección cero. Se usan quintetos y posesiones observados, en 28.792 partidos de
regular siguiente y 2.085 de playoffs, incluidos todos los de esa fase desde 2002.
Los playoffs nunca alimentan la calibración ni la memoria.

| Variante | Error dentro del partido en regular siguiente, % [IC95] | En playoffs, % [IC95] | Cambio del RMSE del margen en playoffs, puntos [IC95] |
|---|---:|---:|---:|
| A | −0,0207 [−0,0257, −0,0156] | −0,0104 [−0,0268, +0,0079] | +0,032 [−0,019, +0,082] |
| B | −0,0253 [−0,0312, −0,0193] | −0,0141 [−0,0337, +0,0066] | +0,044 [−0,013, +0,101] |

Un cambio negativo es favorable. Los intervalos se estiman con 2.000 remuestreos
pareados de temporadas, semilla 42. El primer error mide la variación de la anotación
al cambiar los quintetos dentro de un partido. El margen conserva las diferencias
entre equipos. La auditoría encontró que por cada punto de margen previsto por v1 se
observaban 0,71 en la regular siguiente y 0,83 en playoffs. Aumentar la valoración
de los buenos defensores puede ampliar diferencias entre equipos que v1 ya exagera.
La mejora individual es pequeña y en playoffs no resulta concluyente.

## Decisiones de uso

| Uso | Decisión |
|---|---|
| Fichas | B, con un decimal, incertidumbre y v1 como referencia. |
| DPOY · T-21 | A desde 1997. Antes se mantiene el índice estadístico por falta de quintetos. |
| MVP · T-20 | Combinar la defensa A con el ataque de v1 tras recalibrarlo en T-20. |
| Importancia por serie · T-22 | Usar B como referencia previa y contrastar el orden con v1. Medir lo ocurrido en todos los partidos y tramos de la serie. |
| Simulador | Se mantiene sin cambios y no consume esta tabla. |

Los premios valoran la temporada. La memoria añade errores de campañas anteriores
y cambia el primer puesto entre A y B en 7 de 30 temporadas. Para el MVP, la
auditoría estima que cada punto de ataque previsto por v1 se confirma en 1,11
[1,06, 1,15], frente a 0,98 [0,93, 1,03] de defensa B. Sumarlos directamente
daría a la defensa cerca de un 13 % de peso de más. La recalibración queda para T-20.

## Límites

- El error individual ronda ±1,7 puntos por 100 posesiones. Medio punto de diferencia
  es un empate práctico. En 2026, Wembanyama encabeza las tres estimaciones. Frente
  a +5,6 de v1, la lectura prudente de los estudios defensivos es entre +7 y +9.
- La memoria empieza en cero en 1997. Los primeros cierres disponen de menos historia.
  También son menos fiables los jugadores de primer y segundo año.
- La memoria mezcla jugador y contexto. La auditoría estima que se confirma 1,11
  veces la corrección al seguir en el equipo y 0,55 al cambiar. También influye
  quién sustituye al jugador.
- En B no se aprecia un sesgo claro por posición. Holiday, LeBron e Iguodala pueden
  seguir infravalorados. En playoffs se puede favorecer a los pívots taponadores
  y quedarse corto con exteriores de muchos robos. B por sí sola no descompone
  la contribución del equipo en una serie.
- La validación no es independiente. Se eligieron las señales y la calibración común
  con estas mismas temporadas. Los casos de Gobert y Wembanyama motivaron la exploración
  de la memoria. La primera prueba limpia será la de 2026-27 cuando termine.
