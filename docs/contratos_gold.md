# Contrato de Gold (`data/gold/nba_cortex.duckdb`)

Generado con `python -m src.gold.document` a partir del esquema real. Cambiar Gold exige una PR revisada por Codex
(ver `docs/plan_trabajo.md`). Conexión de lectura: `duckdb.connect('data/gold/nba_cortex.duckdb', read_only=True)`.

Convenciones: `season` = año de cierre · `season_type` ∈ {regular, playoffs, play_in} · porcentajes en 0–1 ·
`player_id` = ID BBRef · `nba_person_id` = ID NBA · `team_abbr` = abreviatura BBRef de esa temporada · `franchise_id` = ID NBA.

| Tabla | Grano | Clave | Filas | Descripción |
|---|---|---|---:|---|
| `dim_season` | 1 fila por temporada | `season` | 81 | Liga, nº de equipos, partidos por tipo, campeón, flags de era (triple, posesiones) y época de datos (`era` 0-3: E0 1947-73, E1 1974-79, E2 1980-96, E3 1997+). |
| `dim_franchise` | 1 fila por franquicia NBA | `franchise_id` | 45 | Nombre y abreviatura actuales, primera y última temporada. |
| `dim_team_season` | 1 fila por equipo y temporada | `season, team_abbr` | 1,754 | Cruce abreviatura BBRef ↔ franchise_id; ¿jugó playoffs? Clasificación final 1947-2026: división y puesto en ella, puesto en la liga (`league_rank`, por % de victorias) y, desde 1971, conferencia y puesto en la conferencia (hasta 1970 la `division` es el grupo de la liga: Eastern, Western, Central). La temporada en curso hereda conferencia y división, no los puestos. Puestos por balance: el de división, en el orden de BBRef; el de conferencia, con los desempates oficiales de la NBA (las reglas actuales, aplicadas a todas las temporadas desde 1971, salvo el campeón de división, que es el real); el de liga, con los empates compartidos. No son la cabeza de serie. Son puestos finales: no usarlos como variable para predecir esa misma temporada. |
| `dim_player` | 1 fila por jugador NBA/BAA | `player_id` | 5,164 | Bio (altura, peso, nacimiento, draft, país) e ID NBA (`nba_person_id`). |
| `fact_game` | 1 fila por partido | `game_id` | 73,527 | Regular, playoffs y play-in 1947–2027. Marcador, local/visitante, asistencia y `series_id` (la eliminatoria de cada partido de playoffs). |
| `fact_team_game` | 1 fila por equipo y partido | `game_id, franchise_id` | 147,054 | Box score de equipo. Los ceros imposibles de los datos antiguos van a NULL. Los totales que la fuente no trae (o que sus jugadores contradicen) se completan con la suma de sus jugadores solo si cuadra con el marcador (anotados) o con los totales de temporada de BBRef (el resto); `filled_from_players` lista los completados. Nunca las pérdidas (incluyen las de equipo), ni los rebotes antes de 1969 (incluían los de equipo). Los anotados completados (`fg`, `fg3`, `ft`) y todo lo no completado solo dependen de su partido; las demás columnas completadas (`fga`, `fg3a`, `fta`, `orb`, `drb`, `trb`, `ast`, `stl`, `blk`, `pf`), de la temporada completa: no usar esos valores para predecir partidos de esa temporada (o de esos playoffs). |
| `fact_player_game_absence` | 1 fila por jugador ausente y partido (1997+) | `game_id, nba_person_id` | 269,292 | Jugadores del equipo que no jugaron: `status` (dnp, dnd, dnt, nwt, inactive, other), `category` (injury_illness, coach_decision, rest, personal, suspension, not_with_team, other = motivo que no encaja; unknown = sin motivo: inactivos de Wyatt, filas de Eoin sin comentario confirmadas por el jugada a jugada o hoopR, y comentarios como "DND" a secas) y `reason` de origen. |
| `fact_lineup_stint` | 1 fila por tramo de partido con los mismos diez jugadores en pista (1997+) | `game_id, stint_number` | 1,146,162 | Reconstruido del jugada a jugada (Eoin, con Wyatt para quien entra en el formato antiguo; en playoffs y play-in, con los quintetos de la rotación oficial de stats.nba.com si es coherente y valida al menos igual, y cortando también en sus cambios que faltan en el jugada a jugada si así valida mejor; en temporada regular, eso solo en los partidos en los que el jugada a jugada no pasa las dos validaciones: los demás se quedan con él). Quintetos en formato ancho: `home_player_1..5`/`away_player_1..5` (ID BBRef, nulo si no hay cruce) y `home_nba_person_1..5`/`away_nba_person_1..5` (ID NBA), ordenados por `player_id`. Tiempo en segundos de partido (`start_seconds`, `end_seconds`; prórrogas de 300); los tramos de un partido son seguidos, sin huecos. `home_pts`/`away_pts`: puntos del tramo (≥ 0); los tiros libres, y la posesión de su tanda, son del tramo en el que se cometió la falta, como el +/- oficial (con rotación oficial, los puntos que caen en un cambio, y su posesión, siguen su +/-). `home_poss`/`away_poss`: posesiones de ataque que se cierran en el tramo. `game_validated`: minutos (±1) y +/- exacto de cada jugador iguales al box score (o, con rotación oficial, a su +/- oficial), y nadie aparece en una jugada (autor, asistente, taponador, ladrón o quien recibe la falta) sin estar en el quinteto, salvo en el instante de un cambio, ni sigue en pista después de su expulsión; `possessions_validated`: las posesiones de cada equipo, como mucho un 8 % lejos de las oficiales o, si no se han descargado, de la estimación del box score, y los totales de los dos equipos, a tantas posesiones como periodos jugados como mucho. Faltan ~0,04 % de los partidos (sin jugada a jugada, marcador que no cuadra o un cambio sin resolver), ninguno de playoffs. **Para el RAPM y otras medias de temporada, filtrar por las dos validaciones; para comparar series de playoffs, usar todos los partidos**: los 8 que no las pasan tienen errores mínimos (1 o 2 puntos entre dos compañeros, un expulsado unos segundos de más...) y quitar un partido cambia mucho más la serie (ver `docs/arquitectura_datos.md`). Al agregar, ponderar por posesiones: hay tramos de 0 segundos con puntos (técnicos tras un cambio, o una canasta y su adicional entre dos tandas de cambios) y algunos con puntos y `home_poss + away_poss = 0`, en los que un valor por 100 posesiones no está definido: al sumar, sus puntos cuentan (se suman puntos y posesiones y se divide después); solo una regresión que divida por la exposición de cada tramo tiene que excluirlos. `home_score_start` es la suma de los puntos apuntados a los tramos anteriores. |
| `fact_player_game` | 1 fila por jugador y partido jugado | `game_id, nba_person_id` | 1,454,159 | Box score individual (Eoin). Incluye a quien jugó unos segundos sin registrar nada (visto en pista en el jugada a jugada de Wyatt o, sin él, en hoopR o con 0 minutos en Eoin). Sin las filas que Basketball-Reference contradice (equipo en el que no estuvo, o pasadas al rival si BBRef lo tiene allí). Partidos por jugador y temporada iguales a los de BBRef en 1997-2026 salvo 11 de ~20.600 (un partido de más cada una). `player_id` es nulo si no hay cruce. |
| `fact_player_season` | 1 fila por jugador, temporada, tipo y equipo | `season, season_type, player_id, team_abbr` | 43,925 | Totales, tiro, avanzadas (PER, TS%, USG%, WS, BPM, VORP) y por 100 posesiones. `is_season_total` marca la fila de temporada completa. `stint`: orden de las filas de equipo de un traspasado en BBRef, cronológico (1, 2…; 0 en la fila `TOT`; 1 si jugó en un solo equipo). Si volvió a un equipo, BBRef junta sus etapas en una fila (Pepe Sánchez 2001: PHI, ATL y PHI → ATL, PHI). |
| `fact_player_season_shooting` | 1 fila por jugador, temporada y equipo (regular, 1997+) | `season, player_id, team_abbr` | 18,744 | Distribución de tiro por distancia y % asistido. |
| `fact_player_season_pbp` | 1 fila por jugador, temporada y equipo (regular, 1997+) | `season, player_id, team_abbr` | 18,744 | Minutos por posición, on/off y tipos de pérdida o falta. |
| `fact_player_playoff_on_off` | 1 fila por jugador y playoffs (1997+) | `season, player_id` | 6,098 | +/- en pista y On-Off por 100 posesiones en los playoffs, calculados con los quintetos (`fact_lineup_stint`, todos los partidos), porque la fuente de `fact_player_season_pbp` solo trae la temporada regular. Los mismos nombres y fórmulas que allí: `on_court_plus_minus_per_100_poss` = puntos por 100 posesiones de su equipo menos los del rival con él en pista; `net_plus_minus_per_100_poss` = eso menos lo mismo sin él (`off_*`), contando todos los partidos de su equipo en esos playoffs, también los que no jugó. En temporada regular el cálculo da lo mismo que Basketball-Reference (0,2 de diferencia media desde 2001). `on_*` y `off_*`: minutos, puntos y posesiones con él y sin él. Nulos si no hubo posesiones de los dos equipos con él en pista; el On-Off, también si no las hubo sin él. **Muestras pequeñas**: una estrella descansa tan poco que su On-Off puede salir de 20-100 posesiones sin él. Para juntar varios años, hacer la media de sus On-Off con el peso `on_poss * off_poss / (on_poss + off_poss)`: sumar las posesiones de todos los años compara con él en un equipo y sin él en otro. **Fuga temporal**: es de los playoffs completos; no vale para predecirlos ni para los premios de esa temporada, que se votan antes. Solo valen los de años anteriores. |
| `fact_team_season` | 1 fila por equipo, temporada y tipo | `season, season_type, team_abbr` | 2,743 | Balance, SRS, ratings, ritmo, cuatro factores y totales propios y del rival. |
| `fact_playoff_series` | 1 fila por serie | `series_id` | 914 | Ronda (por profundidad del cuadro), ganador, perdedor, resultado y fechas. |
| `fact_award_vote` | 1 fila por votado, premio y temporada | `season, award, player_id` | 3,426 | MVP, ROY, DPOY, SMOY, MIP y Clutch, con cuota de voto y ganador. |
| `fact_finals_mvp` | 1 fila por temporada (1969+) | `season` | 58 | MVP de las Finales (BBRef, que no recoge su votación). `team_abbr`: el equipo con el que jugó la final, el campeón salvo Jerry West en 1969 (LAL la perdió). |
| `fact_all_league` | 1 fila por jugador seleccionado | `season, selection_type, team_number, player_id` | 2,099 | All-NBA, All-Defense y All-Rookie (1º, 2º y 3º quinteto). |
| `fact_all_star` | 1 fila por selección All-Star | `season, player_id` | 1,850 |  |
| `fact_draft_pick` | 1 fila por elección del draft | `season, overall_pick; si overall_pick es NULL: season, COALESCE(round, -1), player_name` | 8,443 | BBRef no numera parte de las elecciones de 1947-1949 y 1952-1953 (`overall_pick` NULL; en 17 tampoco consta la ronda). 1950 y 1951 sí están numeradas. |
| `fact_salary` | 1 fila por contrato y temporada (1991+) | `—` | 17,517 | Antes de 2023 no hay equipo; `player_id` cruzado por nombre. |
| `fact_payroll` | 1 fila por equipo y temporada (1991+) | `season, team_abbr` | 1,056 | Masa salarial (y ajustada por inflación hasta 2022). |
| `obt_player_season` | 1 fila por jugador y temporada regular | `season, player_id` | 26,237 | **Tabla para ML (arquetipos)**: totales y promedios por partido (`*_per_g`), avanzadas, por 100 posesiones, tiro, posición, bio, premios, salario y playoffs (`po_*`: las mismas estadísticas de jugador que en regular; la distribución de tiro por distancia, los tiros asistidos, los minutos por posición y el +/- en pista son solo de temporada regular; el +/- en pista de playoffs está en `fact_player_playoff_on_off`). Para entrenar: `season_complete AND qualified_500_min` (en la temporada en curso los premios son NULL). |
| `obt_team_season` | 1 fila por equipo y temporada regular | `season, team_abbr` | 1,753 | **Tabla para ML (victoria y Montecarlo)**: fuerza en temporada regular, resultado en playoffs (`playoff_series_won`, `champion`; NULL si `season_complete` es false) y nómina. |

### `dim_season`

`season` bigint, `league` varchar, `season_complete` boolean, `n_teams` bigint, `games_regular` bigint, `games_playoffs` bigint, `games_play_in` bigint, `champion_abbr` varchar, `runner_up_abbr` varchar, `finals_result` varchar, `champion_verified` boolean, `has_three_point_line` boolean, `has_possession_stats` boolean, `era` integer, `era_name` varchar

### `dim_franchise`

`franchise_id` bigint, `current_abbr` varchar, `current_name` varchar, `first_season` bigint, `last_season` bigint, `n_abbreviations` bigint, `active` boolean

### `dim_team_season`

`season` bigint, `lg` varchar, `team_abbr` varchar, `team_name` varchar, `franchise_id` bigint, `season_complete` boolean, `made_playoffs` boolean, `played_play_in` boolean, `conference` varchar, `division` varchar, `conference_rank` bigint, `division_rank` bigint, `league_rank` bigint

### `dim_player`

`player_id` varchar, `player_name` varchar, `position` varchar, `height_in` bigint, `weight_lb` bigint, `birth_date` timestamp, `colleges` varchar, `from_season` bigint, `to_season` bigint, `hall_of_fame` boolean, `nba_person_id` bigint, `country` varchar, `draft_year` bigint, `draft_round` bigint, `draft_number` bigint

### `fact_game`

`game_id` varchar, `season` bigint, `season_type` varchar, `game_date` timestamp, `home_franchise_id` bigint, `home_team_abbr` varchar, `away_franchise_id` bigint, `away_team_abbr` varchar, `home_pts` bigint, `away_pts` bigint, `home_win` boolean, `game_label` varchar, `series_game_number` bigint, `attendance` bigint, `source` varchar, `series_id` varchar

### `fact_team_game`

`game_id` varchar, `season` bigint, `season_type` varchar, `game_date` timestamp, `franchise_id` bigint, `team_abbr` varchar, `opp_franchise_id` bigint, `opp_team_abbr` varchar, `is_home` boolean, `win` boolean, `pts` bigint, `opp_pts` bigint, `game_minutes` double, `fg` bigint, `fga` bigint, `fg3` bigint, `fg3a` bigint, `ft` bigint, `fta` bigint, `orb` bigint, `drb` bigint, `trb` bigint, `ast` bigint, `stl` bigint, `blk` bigint, `tov` bigint, `pf` bigint, `source` varchar, `filled_from_players` varchar[]

### `fact_player_game_absence`

`game_id` varchar, `season` bigint, `season_type` varchar, `game_date` timestamp, `nba_person_id` bigint, `player_id` varchar, `player_name` varchar, `franchise_id` bigint, `team_abbr` varchar, `status` varchar, `category` varchar, `reason` varchar, `source` varchar

### `fact_lineup_stint`

`game_id` varchar, `season` bigint, `season_type` varchar, `game_date` timestamp, `stint_number` bigint, `period` bigint, `start_seconds` double, `end_seconds` double, `duration_seconds` double, `home_franchise_id` bigint, `home_team_abbr` varchar, `away_franchise_id` bigint, `away_team_abbr` varchar, `home_player_1` varchar, `home_player_2` varchar, `home_player_3` varchar, `home_player_4` varchar, `home_player_5` varchar, `away_player_1` varchar, `away_player_2` varchar, `away_player_3` varchar, `away_player_4` varchar, `away_player_5` varchar, `home_nba_person_1` bigint, `home_nba_person_2` bigint, `home_nba_person_3` bigint, `home_nba_person_4` bigint, `home_nba_person_5` bigint, `away_nba_person_1` bigint, `away_nba_person_2` bigint, `away_nba_person_3` bigint, `away_nba_person_4` bigint, `away_nba_person_5` bigint, `home_score_start` bigint, `away_score_start` bigint, `score_diff_start` bigint, `home_pts` bigint, `away_pts` bigint, `home_poss` bigint, `away_poss` bigint, `game_validated` boolean, `possessions_validated` boolean

### `fact_player_game`

`game_id` varchar, `season` bigint, `season_type` varchar, `game_date` timestamp, `nba_person_id` bigint, `player_id` varchar, `player_name` varchar, `franchise_id` bigint, `team_abbr` varchar, `opp_franchise_id` bigint, `is_home` boolean, `win` boolean, `starter` boolean, `minutes` double, `pts` bigint, `fg` bigint, `fga` bigint, `fg3` bigint, `fg3a` bigint, `ft` bigint, `fta` bigint, `orb` bigint, `drb` bigint, `trb` bigint, `ast` bigint, `stl` bigint, `blk` bigint, `tov` bigint, `pf` bigint, `plus_minus` bigint

### `fact_player_season`

`season` bigint, `season_type` varchar, `lg` varchar, `player_id` varchar, `player_name` varchar, `team_abbr` varchar, `is_season_total` boolean, `n_teams` bigint, `stint` bigint, `age` bigint, `pos` varchar, `experience` bigint, `g` bigint, `gs` bigint, `mp` double, `fg` bigint, `fga` bigint, `fg3` bigint, `fg3a` bigint, `fg2` bigint, `fg2a` bigint, `ft` bigint, `fta` bigint, `orb` bigint, `drb` bigint, `trb` bigint, `ast` bigint, `stl` bigint, `blk` bigint, `tov` bigint, `pf` bigint, `pts` bigint, `fg_pct` double, `fg3_pct` double, `fg2_pct` double, `efg_pct` double, `ft_pct` double, `per` double, `ts_pct` double, `fg3a_rate` double, `fta_rate` double, `orb_pct` double, `drb_pct` double, `trb_pct` double, `ast_pct` double, `stl_pct` double, `blk_pct` double, `tov_pct` double, `usg_pct` double, `ows` double, `dws` double, `ws` double, `ws_per_48` double, `obpm` double, `dbpm` double, `bpm` double, `vorp` double, `fg_per100` double, `fga_per100` double, `fg3_per100` double, `fg3a_per100` double, `fg2_per100` double, `fg2a_per100` double, `ft_per100` double, `fta_per100` double, `orb_per100` double, `drb_per100` double, `ast_per100` double, `stl_per100` double, `blk_per100` double, `tov_per100` double, `pf_per100` double, `pts_per100` double, `trb_per100` double, `off_rtg` double, `def_rtg` double

### `fact_player_season_shooting`

`season` bigint, `lg` varchar, `player_id` varchar, `player_name` varchar, `team_abbr` varchar, `fg_pct` double, `avg_dist_fga` double, `percent_fga_from_x2p_range` double, `percent_fga_from_x0_3_range` double, `percent_fga_from_x3_10_range` double, `percent_fga_from_x10_16_range` double, `percent_fga_from_x16_3p_range` double, `percent_fga_from_x3p_range` double, `fg_pct_from_x2p_range` double, `fg_pct_from_x0_3_range` double, `fg_pct_from_x3_10_range` double, `fg_pct_from_x10_16_range` double, `fg_pct_from_x16_3p_range` double, `fg_pct_from_x3p_range` double, `percent_assisted_x2p_fg` double, `percent_assisted_x3p_fg` double, `percent_dunks_of_fga` double, `num_of_dunks` bigint, `percent_corner_3s_of_3pa` double, `corner_3_point_pct` double, `num_heaves_attempted` bigint, `num_heaves_made` bigint

### `fact_player_season_pbp`

`season` bigint, `lg` varchar, `player_id` varchar, `player_name` varchar, `team_abbr` varchar, `pg_pct` double, `sg_pct` double, `sf_pct` double, `pf_pct` double, `c_pct` double, `on_court_plus_minus_per_100_poss` double, `net_plus_minus_per_100_poss` double, `bad_pass_turnover` bigint, `lost_ball_turnover` bigint, `shooting_foul_committed` bigint, `offensive_foul_committed` bigint, `shooting_foul_drawn` bigint, `offensive_foul_drawn` bigint, `points_generated_by_assists` bigint, `and1` bigint, `fga_blocked` bigint

### `fact_player_playoff_on_off`

`season` bigint, `player_id` varchar, `team_abbr` varchar, `on_minutes` double, `on_pts` bigint, `on_opp_pts` bigint, `on_poss` bigint, `on_opp_poss` bigint, `off_minutes` double, `off_pts` bigint, `off_opp_pts` bigint, `off_poss` bigint, `off_opp_poss` bigint, `on_court_plus_minus_per_100_poss` double, `net_plus_minus_per_100_poss` double

### `fact_team_season`

`season` bigint, `season_type` varchar, `lg` varchar, `team_abbr` varchar, `team_name` varchar, `franchise_id` bigint, `g` bigint, `w` bigint, `l` bigint, `win_pct` double, `mov` double, `srs` double, `off_rtg` double, `def_rtg` double, `net_rtg` double, `pace` double, `poss` double, `ts_pct` double, `efg_pct` double, `tov_pct` double, `orb_pct` double, `ft_per_fga` double, `opp_efg_pct` double, `opp_tov_pct` double, `drb_pct` double, `opp_ft_per_fga` double, `fg3a_rate` double, `fta_rate` double, `avg_age` double, `attendance` double, `game_minutes` double, `fg` double, `fga` double, `fg3` double, `fg3a` double, `ft` double, `fta` double, `orb` double, `drb` double, `trb` double, `ast` double, `stl` double, `blk` double, `tov` double, `pf` double, `pts` double, `opp_fg` double, `opp_fga` double, `opp_fg3` double, `opp_fg3a` double, `opp_ft` double, `opp_fta` double, `opp_orb` double, `opp_drb` double, `opp_trb` double, `opp_ast` double, `opp_stl` double, `opp_blk` double, `opp_tov` double, `opp_pf` double, `opp_pts` double

### `fact_playoff_series`

`series_id` varchar, `season` bigint, `stage` varchar, `round_num` bigint, `round_name` varchar, `depth_from_finals` bigint, `winner_abbr` varchar, `loser_abbr` varchar, `winner_franchise_id` bigint, `loser_franchise_id` bigint, `winner_wins` bigint, `loser_wins` bigint, `series_result` varchar, `games` bigint, `start_date` timestamp, `end_date` timestamp

### `fact_award_vote`

`season` bigint, `award` varchar, `player_id` varchar, `player_name` varchar, `age` double, `first_place_votes` double, `points_won` double, `points_max` double, `award_share` double, `winner` boolean

### `fact_finals_mvp`

`season` bigint, `player_id` varchar, `player_name` varchar, `team_abbr` varchar

### `fact_all_league`

`season` bigint, `selection_type` varchar, `player_id` varchar, `player_name` varchar, `position` varchar, `team_number` bigint

### `fact_all_star`

`season` bigint, `player_id` varchar, `player_name` varchar, `all_star_team` varchar, `replaced` boolean

### `fact_draft_pick`

`season` bigint, `round` bigint, `overall_pick` bigint, `team_abbr` varchar, `player_id` varchar, `player_name` varchar, `college` varchar

### `fact_salary`

`season` bigint, `player_id` varchar, `player_name` varchar, `team_abbr` varchar, `salary` bigint, `salary_infl_adj` bigint, `source` varchar

### `fact_payroll`

`season` bigint, `team_abbr` varchar, `payroll` bigint, `payroll_infl_adj` bigint, `source` varchar

### `obt_player_season`

`season` bigint, `season_complete` boolean, `player_id` varchar, `player_name` varchar, `lg` varchar, `n_teams` bigint, `main_team_abbr` varchar, `team_abbr` varchar, `age` bigint, `pos` varchar, `experience` bigint, `height_in` bigint, `weight_lb` bigint, `nba_person_id` bigint, `g` bigint, `gs` bigint, `mp` double, `mp_per_g` double, `pts_per_g` double, `trb_per_g` double, `orb_per_g` double, `drb_per_g` double, `ast_per_g` double, `stl_per_g` double, `blk_per_g` double, `tov_per_g` double, `pf_per_g` double, `fg_per_g` double, `fga_per_g` double, `fg3_per_g` double, `fg3a_per_g` double, `ft_per_g` double, `fta_per_g` double, `qualified_500_min` boolean, `fg` bigint, `fga` bigint, `fg3` bigint, `fg3a` bigint, `fg2` bigint, `fg2a` bigint, `ft` bigint, `fta` bigint, `orb` bigint, `drb` bigint, `trb` bigint, `ast` bigint, `stl` bigint, `blk` bigint, `tov` bigint, `pf` bigint, `pts` bigint, `fg_pct` double, `fg3_pct` double, `fg2_pct` double, `efg_pct` double, `ft_pct` double, `per` double, `ts_pct` double, `fg3a_rate` double, `fta_rate` double, `orb_pct` double, `drb_pct` double, `trb_pct` double, `ast_pct` double, `stl_pct` double, `blk_pct` double, `tov_pct` double, `usg_pct` double, `ows` double, `dws` double, `ws` double, `ws_per_48` double, `obpm` double, `dbpm` double, `bpm` double, `vorp` double, `fg_per100` double, `fga_per100` double, `fg3_per100` double, `fg3a_per100` double, `fg2_per100` double, `fg2a_per100` double, `ft_per100` double, `fta_per100` double, `orb_per100` double, `drb_per100` double, `ast_per100` double, `stl_per100` double, `blk_per100` double, `tov_per100` double, `pf_per100` double, `pts_per100` double, `trb_per100` double, `off_rtg` double, `def_rtg` double, `avg_dist_fga` double, `fga_share_0_3ft` double, `fga_share_3_10ft` double, `fga_share_10_16ft` double, `fga_share_16ft_3p` double, `fga_share_3p` double, `assisted_fg2_share` double, `assisted_fg3_share` double, `corner3_share` double, `pg_pct` double, `sg_pct` double, `sf_pct` double, `pf_pct` double, `c_pct` double, `on_court_plus_minus_per_100_poss` double, `net_plus_minus_per_100_poss` double, `mvp` boolean, `mvp_share` double, `dpoy` boolean, `dpoy_share` double, `roy` boolean, `all_nba_team` bigint, `all_defense_team` bigint, `all_star` boolean, `salary` hugeint, `playoff_team_abbr` varchar, `po_g` bigint, `po_gs` bigint, `po_mp` double, `po_mp_per_g` double, `po_pts_per_g` double, `po_trb_per_g` double, `po_orb_per_g` double, `po_drb_per_g` double, `po_ast_per_g` double, `po_stl_per_g` double, `po_blk_per_g` double, `po_tov_per_g` double, `po_pf_per_g` double, `po_fg_per_g` double, `po_fga_per_g` double, `po_fg3_per_g` double, `po_fg3a_per_g` double, `po_ft_per_g` double, `po_fta_per_g` double, `po_fg` bigint, `po_fga` bigint, `po_fg3` bigint, `po_fg3a` bigint, `po_fg2` bigint, `po_fg2a` bigint, `po_ft` bigint, `po_fta` bigint, `po_orb` bigint, `po_drb` bigint, `po_trb` bigint, `po_ast` bigint, `po_stl` bigint, `po_blk` bigint, `po_tov` bigint, `po_pf` bigint, `po_pts` bigint, `po_fg_pct` double, `po_fg3_pct` double, `po_fg2_pct` double, `po_efg_pct` double, `po_ft_pct` double, `po_per` double, `po_ts_pct` double, `po_fg3a_rate` double, `po_fta_rate` double, `po_orb_pct` double, `po_drb_pct` double, `po_trb_pct` double, `po_ast_pct` double, `po_stl_pct` double, `po_blk_pct` double, `po_tov_pct` double, `po_usg_pct` double, `po_ows` double, `po_dws` double, `po_ws` double, `po_ws_per_48` double, `po_obpm` double, `po_dbpm` double, `po_bpm` double, `po_vorp` double, `po_fg_per100` double, `po_fga_per100` double, `po_fg3_per100` double, `po_fg3a_per100` double, `po_fg2_per100` double, `po_fg2a_per100` double, `po_ft_per100` double, `po_fta_per100` double, `po_orb_per100` double, `po_drb_per100` double, `po_ast_per100` double, `po_stl_per100` double, `po_blk_per100` double, `po_tov_per100` double, `po_pf_per100` double, `po_pts_per100` double, `po_trb_per100` double, `po_off_rtg` double, `po_def_rtg` double

### `obt_team_season`

`season` bigint, `lg` varchar, `team_abbr` varchar, `team_name` varchar, `franchise_id` bigint, `season_complete` boolean, `g` bigint, `w` bigint, `l` bigint, `win_pct` double, `mov` double, `srs` double, `off_rtg` double, `def_rtg` double, `net_rtg` double, `pace` double, `efg_pct` double, `tov_pct` double, `orb_pct` double, `ft_per_fga` double, `opp_efg_pct` double, `opp_tov_pct` double, `drb_pct` double, `opp_ft_per_fga` double, `ts_pct` double, `fg3a_rate` double, `fta_rate` double, `avg_age` double, `attendance` double, `made_playoffs` boolean, `played_play_in` boolean, `playoff_series_won` bigint, `reached_finals` boolean, `champion` boolean, `po_g` bigint, `po_w` bigint, `po_l` bigint, `po_mov` double, `po_off_rtg` double, `po_def_rtg` double, `po_net_rtg` double, `po_pace` double, `payroll` bigint, `payroll_infl_adj` bigint
