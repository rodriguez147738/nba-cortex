"""Genera docs/contratos_gold.md a partir del esquema real de Gold (así no se desincroniza)."""
from __future__ import annotations

import duckdb

from src.common import paths
from src.silver.games import MADE_SHOTS, SEASON_CHECKED


def _cols(cols: tuple[str, ...]) -> str:
    return ", ".join(f"`{c}`" for c in cols)


TABLES = {
    "dim_season": ("1 fila por temporada", "season", "Liga, nº de equipos, partidos por tipo, campeón, flags de era (triple, posesiones) y época de datos (`era` 0-3: E0 1947-73, E1 1974-79, E2 1980-96, E3 1997+)."),
    "dim_franchise": ("1 fila por franquicia NBA", "franchise_id", "Nombre y abreviatura actuales, primera y última temporada."),
    "dim_team_season": ("1 fila por equipo y temporada", "season, team_abbr",
                        "Cruce abreviatura BBRef ↔ franchise_id; ¿jugó playoffs? Clasificación final 1947-2026: división y puesto en "
                        "ella, puesto en la liga (`league_rank`, por % de victorias) y, desde 1971, conferencia y puesto en la conferencia "
                        "(hasta 1970 la `division` es el grupo de la liga: Eastern, Western, Central). La temporada en curso hereda "
                        "conferencia y división, no los puestos. Puestos por balance: el de división, en el orden de BBRef; el de "
                        "conferencia, con los desempates oficiales de la NBA (las reglas actuales, aplicadas a todas las "
                        "temporadas desde 1971, salvo el campeón de división, que es el real); el de liga, con los "
                        "empates compartidos. No son la "
                        "cabeza de serie. Son puestos finales: no usarlos como variable para predecir esa misma temporada."),
    "dim_player": ("1 fila por jugador NBA/BAA", "player_id", "Bio (altura, peso, nacimiento, draft, país) e ID NBA (`nba_person_id`)."),
    "fact_game": ("1 fila por partido", "game_id", "Regular, playoffs y play-in 1947–2027. Marcador, local/visitante, asistencia y `series_id` (la eliminatoria de cada partido de playoffs). "
                  "`source`: de dónde sale el marcador (`eoin+wyatt_fix` y `eoin+reference_fix`, corregido con Wyatt o con `data/reference/game_score_corrections.csv`)."),
    "fact_team_game": ("1 fila por equipo y partido", "game_id, franchise_id",
                       ("Box score de equipo. Los ceros imposibles de los datos antiguos van a NULL. Los totales que la fuente "
                        "no trae (o que sus jugadores contradicen) se completan con la suma de sus jugadores solo si cuadra con "
                        "el marcador (anotados) o con los totales de temporada de BBRef (el resto); `filled_from_players` lista "
                        "los completados. Nunca las pérdidas (incluyen las de equipo), ni los rebotes antes de 1969 (incluían "
                        f"los de equipo). Los anotados completados ({_cols(MADE_SHOTS)}) y todo lo no completado solo dependen "
                        f"de su partido; las demás columnas completadas ({_cols(SEASON_CHECKED)}), de la temporada completa: "
                        "no usar esos valores para predecir partidos de esa temporada (o de esos playoffs). Los anotados se "
                        "completan con los jugadores tal como salen en la fuente: en unos 430 equipos-partido de antes de "
                        "1997 siguen nulos aunque sus jugadores, ya corregidos en `fact_player_game`, suman el marcador.")),
    "fact_player_game_absence": ("1 fila por jugador ausente y partido (1997+)", "game_id, nba_person_id",
                                 "Jugadores del equipo que no jugaron: `status` (dnp, dnd, dnt, nwt, inactive, other), `category` (injury_illness, coach_decision, rest, personal, "
                                 "suspension, not_with_team, other = motivo que no encaja; unknown = sin motivo: inactivos de Wyatt, "
                                 "filas de Eoin sin comentario confirmadas por el jugada a jugada o hoopR, y comentarios como \"DND\" a secas) "
                                 "y `reason` de origen."),
    "fact_lineup_stint": ("1 fila por tramo de partido con los mismos diez jugadores en pista (1997+)",
                          "game_id, stint_number",
                          ("Reconstruido del jugada a jugada (Eoin, con Wyatt para quien entra en el formato antiguo; "
                           "en playoffs y play-in, con los quintetos de la rotación oficial de stats.nba.com si es "
                           "coherente y valida al menos igual, y cortando también en sus cambios que faltan en el jugada "
                           "a jugada si así valida mejor; en temporada regular, eso solo en los partidos en los que el "
                           "jugada a jugada no pasa las dos validaciones: los demás se quedan con él). "
                           "Quintetos en formato ancho: `home_player_1..5`/`away_player_1..5` (ID BBRef, nulo si no hay "
                           "cruce) y `home_nba_person_1..5`/`away_nba_person_1..5` (ID NBA), ordenados por `player_id`. "
                           "Tiempo en segundos de partido (`start_seconds`, `end_seconds`; prórrogas de 300); los tramos "
                           "de un partido son seguidos, sin huecos. `home_pts`/`away_pts`: puntos del tramo (≥ 0); los "
                           "tiros libres, y la posesión de su tanda, son del tramo en el que se cometió la falta, como el "
                           "+/- oficial (con rotación oficial, los puntos que caen en un cambio, y su posesión, siguen "
                           "su +/-). "
                           "`home_poss`/`away_poss`: posesiones de ataque que se cierran en el tramo. "
                           "`game_validated`: minutos (±1) y +/- exacto de cada jugador iguales al box score (o, con "
                           "rotación oficial, a su +/- oficial), y nadie "
                           "aparece en una jugada (autor, asistente, taponador, ladrón o quien recibe la falta) sin estar "
                           "en el quinteto, salvo en el instante de un cambio, ni sigue en pista después de su "
                           "expulsión; `possessions_validated`: las posesiones de "
                           "cada equipo, "
                           "como mucho un 8 % lejos de las oficiales o, si no se han descargado, de la estimación del "
                           "box score, y los totales de los dos equipos, "
                           "a tantas posesiones como periodos jugados como mucho. Faltan ~0,04 % de los partidos (sin "
                           "jugada a jugada, marcador que no cuadra o un cambio sin resolver), ninguno de playoffs. "
                           "**Para el RAPM y otras medias de temporada, filtrar por las dos validaciones; para comparar "
                           "series de playoffs, usar todos los partidos**: los 8 que no las pasan tienen errores mínimos "
                           "(1 o 2 puntos entre dos compañeros, un expulsado unos segundos de más...) y quitar un "
                           "partido cambia mucho más la serie (ver `docs/arquitectura_datos.md`). "
                           "Al agregar, ponderar por posesiones: hay tramos de 0 segundos con puntos (técnicos tras un cambio, o una canasta y "
                           "su adicional entre dos tandas de cambios) y algunos con puntos y `home_poss + away_poss = 0`, "
                           "en los que un valor por 100 posesiones no está definido: al sumar, sus puntos cuentan (se suman "
                           "puntos y posesiones y se divide después); solo una regresión que divida por la exposición de "
                           "cada tramo tiene que excluirlos. `home_score_start` es la suma de los puntos apuntados a los tramos anteriores.")),
    "fact_player_game": ("1 fila por jugador y partido jugado", "game_id, nba_person_id",
                         "Box score individual (Eoin). Incluye a quien jugó unos segundos sin registrar nada (visto en pista en "
                         "el jugada a jugada de Wyatt o, sin él, en hoopR o con 0 minutos en Eoin). Sin las filas que "
                         "Basketball-Reference contradice (equipo en el que no estuvo, o pasadas al rival si BBRef lo "
                         "tiene allí) ni las que la fuente copia de un compañero, y con los errores sueltos de "
                         "`data/reference/box_score_corrections.csv` corregidos y las líneas que faltaban de "
                         "`data/reference/box_score_missing_lines.csv` (1985-1994). Los puntos de los jugadores suman el "
                         "marcador en todos los equipos-partido con box menos 42. NULL es que no se apuntó: también los 0 "
                         "de antes de 1997 en minutos, los de todo un equipo antes de 1984 y los de una línea a medias (casi todas de "
                         "1985), salvo que se demuestre que son reales. Partidos por jugador y temporada iguales a los de BBRef en 1997-2026 salvo 11 "
                         "de ~20.600 (un partido de más cada una). `player_id` es "
                         "nulo si no hay cruce."),
    "fact_player_season": ("1 fila por jugador, temporada, tipo y equipo", "season, season_type, player_id, team_abbr",
                           "Totales, tiro, avanzadas (PER, TS%, USG%, WS, BPM, VORP) y por 100 posesiones. `triple_doubles`: recuento oficial de BBRef, solo en temporada regular y desde 1951. `is_season_total` marca la fila de temporada completa. "
                           "`stint`: orden de las filas de equipo de un traspasado en BBRef, cronológico (1, 2…; 0 en la fila `TOT`; 1 si jugó en un solo equipo). "
                           "Si volvió a un equipo, BBRef junta sus etapas en una fila (Pepe Sánchez 2001: PHI, ATL y PHI → ATL, PHI)."),
    "fact_player_season_shooting": ("1 fila por jugador, temporada y equipo (regular, 1997+)", "season, player_id, team_abbr", "Distribución de tiro por distancia y % asistido."),
    "fact_player_season_pbp": ("1 fila por jugador, temporada y equipo (regular, 1997+)", "season, player_id, team_abbr", "Minutos por posición, on/off y tipos de pérdida o falta."),
    "fact_player_playoff_on_off": (
        "1 fila por jugador y playoffs (1997+)", "season, player_id",
        ("+/- en pista y On-Off por 100 posesiones en los playoffs, calculados con los quintetos (`fact_lineup_stint`, todos "
         "los partidos), porque la fuente de `fact_player_season_pbp` solo trae la temporada regular. Los mismos nombres y "
         "fórmulas que allí: `on_court_plus_minus_per_100_poss` = puntos por 100 posesiones de su equipo menos los del "
         "rival con él en pista; `net_plus_minus_per_100_poss` = eso menos lo mismo sin él (`off_*`), contando todos los "
         "partidos de su equipo en esos playoffs, también los que no jugó. En temporada regular el cálculo da casi lo "
         "mismo que Basketball-Reference (desde 2001, 0,2 puntos de diferencia media con 500 minutos o más y 0,6 con "
         "menos). `on_*` y `off_*`: minutos, puntos y "
         "posesiones con él y sin él. Nulos si no hubo posesiones de los dos equipos con él en pista; el On-Off, también si "
         "no las hubo sin él. **Muestras pequeñas**: una estrella descansa tan poco que su On-Off puede salir de 20-100 "
         "posesiones sin él, y un suplente puede jugar solo unas pocas (Austin Croshere, 1999: +400 con una). Para juntar varios años, hacer la media de sus On-Off con el peso `on_poss * off_poss / "
         "(on_poss + off_poss)`: sumar las posesiones de todos los años compara con él en un equipo y sin él en otro. "
         "**Fuga temporal**: es de los playoffs completos; no vale para predecirlos ni para los premios de esa "
         "temporada, que se votan antes. Solo valen los de años anteriores.")),
    "fact_team_season": ("1 fila por equipo, temporada y tipo", "season, season_type, team_abbr", "Balance, SRS, ratings, ritmo, cuatro factores y totales propios y del rival."),
    "fact_playoff_series": ("1 fila por serie", "series_id", "Ronda (por profundidad del cuadro), ganador, perdedor, resultado y fechas."),
    "fact_award_vote": ("1 fila por votado, premio y temporada", "season, award, player_id", "MVP, ROY, DPOY, SMOY, MIP y Clutch, con cuota de voto y ganador."),
    "fact_finals_mvp": ("1 fila por temporada (1969+)", "season",
                        ("MVP de las Finales (BBRef, que no recoge su votación). `team_abbr`: el equipo con el que jugó "
                         "la final, el campeón salvo Jerry West en 1969 (LAL la perdió).")),
    "fact_all_league": ("1 fila por jugador seleccionado", "season, selection_type, team_number, player_id", "All-NBA, All-Defense y All-Rookie (1º, 2º y 3º quinteto)."),
    "fact_all_star": ("1 fila por selección All-Star", "season, player_id",
                      ("`team_abbr`: el equipo con el que jugaba el día del All-Star (Gary Payton, 2003: SEA; Kevin Durant, 2023: PHO, aunque aún no había debutado); el de Magic Johnson "
                       "en 1992, ya retirado, es el último que tuvo (LAL). `all_star_team`: con qué equipo del All-Star.")),
    "fact_draft_pick": ("1 fila por elección del draft",
                        "season, overall_pick; si overall_pick es NULL: season, COALESCE(round, -1), player_name",
                        ("BBRef no numera parte de las elecciones de 1947-1949 y 1952-1953 (`overall_pick` NULL; "
                         "en 17 tampoco consta la ronda). 1950 y 1951 sí están numeradas.")),
    "fact_salary": ("1 fila por contrato y temporada (1991+)", "—", "Antes de 2023 no hay equipo; `player_id` cruzado por nombre."),
    "fact_payroll": ("1 fila por equipo y temporada (1991+)", "season, team_abbr", "Masa salarial (y ajustada por inflación hasta 2022)."),
    "obt_player_season": ("1 fila por jugador y temporada regular", "season, player_id",
                          ("**Tabla para ML (arquetipos)**: totales y promedios por partido (`*_per_g`), avanzadas, por 100 posesiones, "
                           "tiro, posición, bio, premios, salario y playoffs (`po_*`: las mismas estadísticas de jugador que en "
                           "regular; la distribución de tiro por distancia, los tiros asistidos, los minutos por posición y el +/- "
                           "en pista son solo de temporada regular; el +/- en pista de playoffs está en "
                           "`fact_player_playoff_on_off`; `triple_doubles` también es solo de temporada regular, y los de "
                           "playoffs los cuenta la API en los box scores). "
                           "Para entrenar: `season_complete AND qualified_500_min` (en la temporada en curso los "
                           "premios son NULL).")),
    "obt_team_season": ("1 fila por equipo y temporada regular", "season, team_abbr",
                        "**Tabla para ML (victoria y Montecarlo)**: fuerza en temporada regular, resultado en playoffs (`playoff_series_won`, `champion`; NULL si `season_complete` es false) y nómina."),
}


def build_doc() -> str:
    con = duckdb.connect(str(paths.GOLD_DB), read_only=True)
    lines = [
        "# Contrato de Gold (`data/gold/nba_cortex.duckdb`)",
        "",
        "Generado con `python -m src.gold.document` a partir del esquema real. Cambiar Gold exige una PR revisada por Codex",
        "(ver `docs/plan_trabajo.md`). Conexión de lectura: `duckdb.connect('data/gold/nba_cortex.duckdb', read_only=True)`.",
        "",
        "Convenciones: `season` = año de cierre · `season_type` ∈ {regular, playoffs, play_in} · porcentajes en 0–1 ·",
        "`player_id` = ID BBRef · `nba_person_id` = ID NBA · `team_abbr` = abreviatura BBRef de esa temporada · `franchise_id` = ID NBA.",
        "",
        "| Tabla | Grano | Clave | Filas | Descripción |",
        "|---|---|---|---:|---|",
    ]
    for name, (grain, key, desc) in TABLES.items():
        n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        lines.append(f"| `{name}` | {grain} | `{key}` | {n:,} | {desc} |")
    lines.append("")
    for name in TABLES:
        cols = con.execute(f"DESCRIBE {name}").fetchall()
        lines += [f"### `{name}`", "", ", ".join(f"`{c[0]}` {c[1].lower()}" for c in cols), ""]
    con.close()
    return "\n".join(lines)


def main() -> None:
    out = paths.DOCS_DIR / "contratos_gold.md"
    out.write_text(build_doc(), encoding="utf-8", newline="\n")  # LF también en Windows (git diff --check)
    print(f"Contrato escrito en {out}")


if __name__ == "__main__":
    main()
