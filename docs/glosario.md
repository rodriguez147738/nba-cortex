# Glosario de NBA Cortex

Qué significa cada estadística, desde cuándo existe y cómo leerla. Lo consulta el agente con la herramienta
`search_notes` (`src/mcp_server/notes.py`): cada apartado `###` es una ficha y tiene que entenderse sin leer las demás.
Las temporadas se nombran por sus dos años; en los datos, `season` es el año en que acaban.

## Cómo se cuentan las cosas

### Temporada, `season` y temporada en curso
Una temporada se identifica por el año en que acaba: 2016 es la 2015-16. `season_complete: false` marca la que está en
curso: sus cifras son parciales y cambian cada día. La primera es la 1946-47, cuando la liga se llamaba BAA; pasó a
llamarse NBA en 1949-50. La ABA (1967-68 a 1975-76) fue otra liga y sus estadísticas no cuentan aquí.

### Temporada regular, play-in y playoffs
Se cuentan siempre por separado: un récord de temporada regular no incluye los playoffs. El play-in decide las últimas
plazas de los playoffs; lo hubo por primera vez en 2019-20 y sus partidos no cuentan en ninguna de las dos fases.

### Jugador traspasado y fila TOT
Quien cambia de equipo a mitad de temporada tiene una fila por equipo y otra, `TOT`, con la temporada completa. Sus
promedios de la temporada son los de `TOT`. En las listas de una franquicia solo cuenta lo que hizo con ella.

### Franquicia y nombres anteriores
Una franquicia es la misma aunque cambie de ciudad o de nombre: los Lakers incluyen a los de Minneapolis (MNL) y
Oklahoma City Thunder, a los Seattle SuperSonics (SEA). Hay 30 actuales y 15 que desaparecieron entre 1947 y 1955. Las
abreviaturas son las de Basketball-Reference: Brooklyn es BRK, Charlotte es CHO y Phoenix es PHO.

### Dato que falta (null) y cero
`null` significa que el dato no se registraba o no consta; nunca es un cero. En los partidos antiguos puede faltar una
estadística de un jugador concreto, y a veces el box score entero.

### Desde cuándo se registra cada estadística
Puntos, tiros de campo, tiros libres, asistencias y faltas personales: desde 1946-47. Rebotes: desde 1950-51. Minutos:
desde 1951-52. Rebotes ofensivos y defensivos por separado, robos y tapones: desde 1973-74. Pérdidas: desde 1977-78.
Triples: desde 1979-80. +/- y On-Off: desde 1996-97. Por eso a Bill Russell y a Wilt Chamberlain no les consta ningún
tapón, aunque pusieron muchos.

### Mínimos para liderar un promedio
Para liderar un promedio en temporada regular hay que jugar 55 partidos en las temporadas de 82; 45 en 2019-20 y
2020-21, 42 en 2011-12 y 30 en 1998-99. En las anteriores a 1967-68 y en la que está en curso, el 65 % de los que ha
jugado el equipo que más lleva, redondeado hacia arriba. En playoffs, 4 partidos. Las tasas (PER, TS%, BPM…) piden
además un mínimo de minutos en total: 15 por cada partido del mínimo, o sea, 825 en una temporada de 82 y 60 en
playoffs; hasta 1950-51 no, porque los minutos no se registraban. El On-Off de playoffs pide también 60 minutos de su
equipo sin él. Son criterios de NBA Cortex, distintos de los oficiales de la NBA: el líder oficial puede ser otro. Los
totales no tienen mínimo.

### Temporadas con menos partidos
El calendario es de 82 partidos desde 1967-68, salvo 1998-99 (50) y 2011-12 (66), por cierres patronales (lockouts);
2019-20 (entre 64 y 75, parada por la pandemia y acabada en la burbuja de Orlando) y 2020-21 (72). Antes de 1967-68 era
más corto: de 48 en 1947-48 a 81 en 1966-67. Un equipo puede haber jugado menos que los demás: los Washington Capitols
se retiraron en 1950-51 tras 35 partidos, y Boston e Indiana se quedaron en 81 en 2012-13 por uno cancelado. Un total de
una temporada corta no se puede comparar sin más con el de una de 82; un promedio, sí.

## Estadísticas básicas

### Puntos, rebotes, asistencias, robos, tapones y pérdidas (PTS, TRB, AST, STL, BLK, TOV)
Son cuentas. `_per_g` es el promedio por partido jugado: el total entre los partidos. ORB y DRB son los rebotes
ofensivos y los defensivos; TRB, la suma.

### Porcentajes de tiro (FG%, 3P%, FT%)
Anotados entre intentados: tiros de campo, triples y tiros libres. En los datos van de 0 a 1 (0,453 es el 45,3 %).

### Triple-doble y doble-doble
Llegar a 10 o más en tres (triple-doble) o en dos (doble-doble) de estas cinco: puntos, rebotes, asistencias, robos y
tapones. Se cuentan desde 1950-51, la primera temporada con rebotes. Los triples-dobles de temporada regular son el
recuento oficial. Los de playoffs y los dobles-dobles se cuentan partido a partido: `games_missing` dice en cuántos
partidos del jugador no se sabe, porque faltan los rebotes o las asistencias, así que puede tener más.

### Victorias de un jugador
Partidos ganados por su equipo de los que él jugó. Se cuentan en los box scores, y en los partidos antiguos no siempre
consta quién jugó: `games_missing` dice en cuántos del jugador no se sabe. Casi todos son de los años cuarenta y
cincuenta; el último, de 1990-91.

### +/- (más/menos)
Diferencia de puntos del equipo mientras el jugador está en pista. Depende mucho de sus compañeros y del rival. Existe
desde 1996-97.

## Estadísticas avanzadas de tiro y uso

### TS% · porcentaje de tiro verdadero (true shooting)
Eficiencia anotadora contando tiros de dos, triples y tiros libres: PTS / (2 × (FGA + 0,44 × FTA)). Es la mejor medida
sencilla de lo bien que anota alguien. La media de la liga ronda el 57-58 % en los últimos años y era mucho más baja en
los cincuenta y sesenta, así que conviene comparar dentro de la misma época.

### eFG% · porcentaje de tiro efectivo
Como el porcentaje de tiros de campo, pero un triple vale 1,5 canastas: (FG + 0,5 × 3P) / FGA. No cuenta los tiros
libres.

### 3PAr y FTr · cuánto tira de tres y cuánto va a la línea
3PAr: triples intentados por cada tiro de campo intentado. FTr: tiros libres intentados por cada tiro de campo
intentado. Miden el estilo, no el acierto.

### USG% · uso
Porcentaje aproximado de las jugadas de su equipo que acaba el jugador (con un tiro, tiros libres o una pérdida)
mientras está en pista. Lo normal es un 20 %; las grandes estrellas pasan del 30 %. Desde 1977-78.

### TOV% · porcentaje de pérdidas
Pérdidas por cada 100 jugadas: TOV / (FGA + 0,44 × FTA + TOV). Cuanto más bajo, mejor. Desde 1977-78.

### ORB%, DRB% y TRB% · porcentaje de rebotes
Porcentaje aproximado de los rebotes disponibles (ofensivos, defensivos o totales) que captura el jugador mientras está
en pista. Permite comparar épocas con más o menos tiros fallados. TRB% desde 1970-71 (en los playoffs de 1956 y 1957
solo consta el de los Minneapolis Lakers); los otros dos, desde 1973-74.

### AST%, STL% y BLK% · porcentaje de asistencias, robos y tapones
AST%: canastas de sus compañeros a las que asiste mientras está en pista. STL%: posesiones rivales que acaban en un robo
suyo. BLK%: tiros de dos del rival que tapona. Son estimaciones a partir del box score. AST% desde 1964-65 en temporada
regular y desde 1951-52 en playoffs; los otros dos, desde 1973-74.

## Estadísticas de impacto

### PER · índice de eficiencia
Resume en un número la producción por minuto, ajustada al ritmo de juego. La media de la liga es siempre 15; por encima
de 25 es nivel de MVP. Premia mucho la anotación y el volumen, y apenas mide la defensa. Desde 1951-52.

### Win Shares (WS, OWS, DWS, WS/48)
Victorias del equipo que se atribuyen al jugador, por su ataque (OWS) y su defensa (DWS). Se acumulan con los partidos.
WS/48 es la tasa por 48 minutos: la media de la liga ronda 0,100. Depende bastante de lo bueno que sea el equipo.

### BPM, OBPM y DBPM · Box Plus/Minus
Puntos por cada 100 posesiones que aporta el jugador por encima de uno medio, estimados con el box score. 0 es un
jugador medio, -2 un suplente fácil de reemplazar y +8 o más, nivel de MVP. OBPM es la parte del ataque y DBPM, la de la
defensa, que es la menos fiable. Desde 1973-74.

### VORP · valor sobre un jugador de reemplazo
El BPM convertido en un acumulado: (BPM + 2) × parte de las posesiones que jugó × partidos del equipo / 82. Premia ser
bueno y jugar mucho. Desde 1973-74.

### ORtg, DRtg y Net Rating
Puntos anotados (ORtg) y recibidos (DRtg) por cada 100 posesiones; el Net Rating es la diferencia. De un equipo son los
reales. De un jugador son estimaciones de Basketball-Reference (los puntos que produce y los que concede), muy influidas
por su equipo: DRtg desde 1973-74 y ORtg desde 1977-78. En el DRtg, cuanto más bajo, mejor.

### On-Off
Diferencia entre el Net Rating del equipo con el jugador en pista y sin él. +10 quiere decir que el equipo es diez
puntos por cada 100 posesiones mejor con él. Con pocos minutos engaña mucho. Desde 1996-97.

### RAPM
+/- ajustado: una regresión que reparte entre los diez jugadores en pista los puntos de cada tramo de partido, según sus
posesiones, para no premiar a quien juega con buenos compañeros. Separa el ataque de la defensa. Usa los tramos de
temporada regular cuyo quinteto está comprobado, así que solo existe desde 1996-97, y de una sola temporada tiene
bastante margen de error.

## Equipos

### SRS · puntuación de un equipo ajustada al calendario
Diferencia media de puntos por partido, corregida por lo fuertes que son sus rivales. 0 es un equipo medio y +10, uno
histórico. Sirve para comparar equipos mejor que el balance.

### Ritmo (pace) y posesiones
Posesiones por cada 48 minutos. En los años sesenta se jugaba mucho más rápido que en los dos mil, y por eso los
promedios de puntos y rebotes de entonces parecen más altos. Las estadísticas por 100 posesiones corrigen esa
diferencia.

### Hasta dónde llegó un equipo y finales de conferencia
Las conferencias existen desde 1970-71. Antes, como final de conferencia cuenta la ronda anterior a la final, que casi
siempre era la final de división (en 1947, 1948 y 1950, no). En 1954 la primera ronda fue una liguilla de dos grupos de
tres equipos.

## Premios

### Desde cuándo existe cada premio
MVP: 1955-56. Mejor novato (ROY): 1952-53; los de antes son los que recoge Basketball-Reference. MVP de las Finales:
1968-69. Mejor defensor (DPOY) y mejor sexto hombre: 1982-83. Jugador más mejorado (MIP): 1985-86. Mejor jugador en los
finales igualados (Clutch): 2022-23. Quintetos de la liga (All-NBA): 1946-47, con un tercer quinteto desde 1988-89.
Quintetos defensivos: 1968-69. Quinteto de novatos: 1962-63, con un segundo desde 1988-89 (el de ese año no está en los
datos). All-Star: 1950-51; en 1998-99 no se jugó.

### Premios de un jugador traspasado
Un premio que se vota por toda la temporada cuenta para los dos equipos con los que la jugó: Dikembe Mutombo, mejor
defensor de 2000-01, sale en Atlanta y en Philadelphia. El MVP de las Finales y el All-Star, solo para el equipo en el
que estaba en ese momento.

## Simulador de NBA Cortex

### Simulador de playoffs y probabilidades
Un modelo da la probabilidad de ganar de cada equipo en cada partido y se simulan los playoffs 10.000 veces. La
probabilidad de campeón es la parte de las simulaciones en las que gana el título. Solo usa lo que se sabía antes de
jugar: los resultados anteriores y las bajas que se deducen de los partidos ya jugados; una anunciada el mismo día no la
conoce. No es un pronóstico seguro: que gane un equipo con un 20 % es
normal una de cada cinco veces. Hay simulaciones de 1947-48 a 2025-26, desde el inicio de los playoffs o desde un
partido concreto.

## Notas de datos

### Lo que no se puede consultar
No están los salarios y contratos, los traspasos y fichajes, las lesiones de hoy, los mapas de tiro, el jugada a jugada,
las cuotas de apuestas, la ABA, la G League ni las selecciones nacionales. Los partidos tampoco van en directo: llegan
hasta el último día cargado.

### Partidos antiguos sin box score
Los totales de cada temporada están completos desde 1946-47, pero los partidos uno a uno, no: falta el box score de
muchos de antes de 1954-55, y a algunos posteriores les falta alguna estadística. Por eso en las mejores marcas de un
partido `complete_since` dice desde qué temporada constan todos; antes puede faltar alguna.

### De dónde salen los datos
Totales de temporada, avanzadas, premios, quintetos y draft: Basketball-Reference. Box scores de cada partido: NBA.com,
a través de conjuntos públicos de Kaggle. Quintetos en pista y +/- de los playoffs: el jugada a jugada oficial, desde
1996-97. Los errores de las fuentes que se pueden demostrar están corregidos; lo que no se sabe queda como `null`.
