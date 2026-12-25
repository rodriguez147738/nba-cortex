"""Tests unitarios de la reconstrucción de quintetos (T-38) con partidos sintéticos: sin datos."""
from __future__ import annotations

import duckdb
import pandas as pd
import pytest

from src.silver import lineups
from src.silver.lineups import (
    COLUMNS,
    _causing_foul,
    alias_teams,
    credit_segments,
    infer_starters,
    load_official,
    match_player_name,
    merge_segments,
    merge_spells,
    official_credit,
    official_cuts,
    official_games,
    play_points,
    possession_credit,
    possession_ends,
    reconstruct,
    resolve_by_evidence,
    retained_free_throws,
    rotation_games,
    rotation_lineups,
    run_lineups,
    score_by_value,
    segment_ids,
    to_table,
    validate_games,
)
from src.silver.schemas import LINEUP_STINTS, validate

HOME, AWAY = 1610612766, 1610612737   # Charlotte (para el ID antiguo de sus jugadas de equipo) y Atlanta
OLD_CHARLOTTE = 1610612740
GID = "0021400001"
DEFAULTS = {"game_id": GID, "period": 1, "v3": True, "paired": True, "elapsed": 0.0, "kind": "other", "made": pd.NA,
            "team": pd.NA, "person": pd.NA, "sub_out": pd.NA, "sub_in": pd.NA, "sub_in_name": None, "ft_n": pd.NA,
            "ft_of": pd.NA, "ft_type": None, "reb_type": None, "tech_foul": False, "foul_sub": None,
            "inbound_tov": False, "pts": 0}


def _events(rows: list[dict]) -> pd.DataFrame:
    """Jugadas como las devuelve load_season: `pts` (puntos de la jugada) es su valor y, acumulado, el marcador."""
    df = pd.DataFrame([{**DEFAULTS, **r} for r in rows])
    df["seq"] = range(1, len(df) + 1)
    for c in ("team", "person", "sub_out", "sub_in", "ft_n", "ft_of"):
        df[c] = df[c].astype("Int64")
    df["made"] = df["made"].astype("boolean")
    df.loc[df["kind"].eq("ft") & df["ft_type"].isna(), "ft_type"] = "normal"
    df["court"] = df["kind"].isin(["fg", "ft", "reb", "tov", "court", "foul"]) & ~df["tech_foul"]
    for side, team in (("home", HOME), ("away", AWAY)):
        own = df["team"].eq(team).fillna(False).astype(bool)
        df[f"{side}_score"] = df["pts"].where(own, 0).groupby(df["game_id"]).cumsum()
    return df.rename(columns={"pts": "value"})


def _ev(kind, t, team, person=None, **kw) -> dict:
    return dict(kind=kind, elapsed=float(t), team=team, person=person, **kw)


# --- Nombres de las sustituciones del formato antiguo ------------------------------------------------------------------

ROSTER = [(1, "Nenê"), (2, "Marcus Morris"), (3, "Markieff Morris"), (4, "Steve Hill"), (5, "Grant Hill"),
          (6, "Tim Hardaway Jr."), (7, "Peja Stojaković"), (8, "Mo Williams"), (9, "Marvin Williams")]


@pytest.mark.parametrize("name, expected", [
    ("Nene", {1}),
    ("Markieff Morris", {3}),
    ("Morris", {2, 3}),                # gemelos: lo resuelve la evidencia
    ("S. Hill", {4}),
    ("Hill", {4, 5}),
    ("Hardaway", {6}),                 # sin el sufijo Jr.
    ("Stojakovic", {7}),               # sin acentos
    ("Mo. Williams", {8}),
    ("Freedom", set()),                # Enes Kanter cambió de nombre: tampoco lo resuelve el nombre
])
def test_match_player_name(name, expected):
    assert match_player_name(name, ROSTER) == expected


def test_resolve_by_evidence_picks_the_candidate_off_court_who_plays_next():
    # Entra un Morris (11 o 12); 11 está en pista (aparece antes), 12 aparece después: es 12.
    # Otro cambio sin candidatos por nombre (Kanter → Freedom): de la plantilla, el único que no está en pista y
    # aparece después del cambio es 14.
    ev = _events([
        _ev("court", 10, HOME, 11), _ev("court", 10, HOME, 13),
        _ev("sub", 100, HOME, 13, sub_out=13, v3=False, paired=False),        # entra un Morris
        _ev("court", 110, HOME, 12),
        _ev("sub", 200, HOME, 11, sub_out=11, v3=False, paired=False),        # entra "Freedom"
        _ev("court", 210, HOME, 14),
    ])
    appear = ev.loc[ev["kind"].eq("court"), ["game_id", "period", "seq", "person"]].astype({"person": "int64"})
    roster = pd.DataFrame({"game_id": GID, "franchise_id": HOME, "nba_person_id": [11, 12, 13, 14, 15]})
    sub_in = resolve_by_evidence(ev, appear, roster, candidates={2: {11, 12}})
    assert sub_in.iloc[2] == 12 and sub_in.iloc[4] == 14


# --- Tramos, crédito de los tiros libres y posesiones ------------------------------------------------------------------

def test_free_throws_go_to_the_stint_of_the_foul():
    ev = _events([
        _ev("foul", 50, AWAY, 21),                                   # 0: falta del rival
        _ev("sub", 50, HOME, 15, sub_out=15), _ev("sub", 50, HOME, 16, sub_in=16),  # 1-2: una tanda
        _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2),         # 3: de la falta, antes del cambio
        _ev("ft", 50, HOME, 12, made=True, ft_n=2, ft_of=2),         # 4
        _ev("sub", 50, AWAY, 25, sub_out=25),                        # 5: otra tanda (hay tiros libres en medio)
        _ev("fg", 70, AWAY, 22, made=False),                         # 6
        _ev("sub", 90, HOME, 16, sub_out=16),                        # 7: cambio ANTES de la técnica: sí cuenta
        _ev("foul", 90, AWAY, 21, tech_foul=True),                   # 8: técnica
        _ev("ft", 90, HOME, 12, made=True, ft_type="technical", ft_n=1, ft_of=1),  # 9
        _ev("fg", 120, HOME, 11, made=True),                         # 10: canasta y falta sin la falta anotada
        _ev("sub", 120, HOME, 15, sub_in=15),                        # 11
        _ev("ft", 120, HOME, 11, made=True, ft_n=1, ft_of=1),        # 12: sin falta en la parada: el primer tramo
        _ev("foul", 300, AWAY, 22),                                  # 13: falta personal
        _ev("sub", 300, HOME, 11, sub_out=11),                       # 14
        _ev("foul", 300, AWAY, 22, tech_foul=True),                  # 15: técnica después del cambio
        _ev("ft", 300, HOME, 13, made=True, ft_type="technical", ft_n=1, ft_of=1),  # 16: de la técnica
        _ev("ft", 300, HOME, 12, made=True, ft_n=1, ft_of=2),        # 17: de la personal, aunque la técnica sea
        _ev("ft", 300, HOME, 12, made=True, ft_n=2, ft_of=2),        # 18: la última falta
    ])
    ev["seg"] = segment_ids(ev)
    assert ev["seg"].tolist() == [0, 1, 1, 1, 1, 2, 2, 3, 3, 3, 3, 4, 4, 4, 5, 5, 5, 5, 5]
    home = pd.Series(HOME, index=ev.index)
    assert credit_segments(ev, home).tolist() == [0, 1, 1, 0, 0, 2, 2, 3, 3, 3, 3, 4, 3, 4, 5, 5, 5, 4, 4]


def test_possession_ends():
    rows = [
        _ev("fg", 10, HOME, 11, made=True),                          # 0: canasta y adicional: la cierra el TL
        _ev("ft", 10, HOME, 11, made=True, ft_n=1, ft_of=1),         # 1: cierra local
        _ev("ft", 30, AWAY, 21, made=False, ft_n=1, ft_of=2),        # 2: fallo de un TL que no es el último
        _ev("reb", 30, AWAY),                                        # 3: rebote de equipo (bola muerta): nada
        _ev("ft", 30, AWAY, 21, made=False, ft_n=2, ft_of=2),        # 4
        _ev("reb", 31, HOME, 12, reb_type="defensive"),              # 5: cierra visitante
        _ev("fg", 40, HOME, 11, made=False),                         # 6
        _ev("reb", 41, HOME, 13, reb_type="offensive"),              # 7: ofensivo: sigue
        _ev("ft", 45, AWAY, 22, made=True, ft_type="technical", ft_n=1, ft_of=1),  # 8: técnico: nada
        _ev("ft", 46, HOME, 13, made=True, ft_type="retain", ft_n=1, ft_of=2),    # 9: flagrante: conserva
        _ev("ft", 46, HOME, 13, made=True, ft_type="retain", ft_n=2, ft_of=2),    # 10
        _ev("tov", 50, HOME, 13),                                    # 11: cierra local
        _ev("fg", 700, AWAY, 21, made=False),                        # 12: fallo y se acaba el periodo: cierra
        _ev("fg", 725, HOME, 11, made=True, period=2),               # 13: canasta (periodo 2)
        _ev("foul", 1400, AWAY, 21, period=2),                       # 14: nada abierto al final
        # el rebote solo cierra justo después de un fallo vivo (revisiones de Codex y Antigravity)
        _ev("fg", 1450, HOME, 11, made=True, period=3),              # 15: cierra local
        _ev("reb", 1451, AWAY, 21, reb_type="defensive", period=3),  # 16: tras una canasta: nada
        _ev("fg", 1460, AWAY, 21, made=False, period=3),             # 17
        _ev("reb", 1461, HOME, 12, reb_type="defensive", period=3),  # 18: cierra visitante
        _ev("reb", 1461, HOME, 12, reb_type="defensive", period=3),  # 19: repetido: nada
        _ev("fg", 1470, HOME, 11, made=False, period=3),             # 20
        _ev("reb", 1471, AWAY, 22, reb_type="defensive", period=3),  # 21: cierra local
        _ev("fg", 1475, AWAY, 22, made=True, period=3),              # 22: cierra visitante
        _ev("ft", 1475, HOME, 13, made=False, ft_type="technical", ft_n=1, ft_of=1, period=3),  # 23: técnico fallado
        _ev("reb", 1475, AWAY, None, reb_type="defensive", period=3),  # 24: rebote de equipo del técnico: nada
        _ev("fg", 1480, HOME, 11, made=True, period=3),              # 25: canasta y adicional, con un técnico
        _ev("ft", 1480, AWAY, 23, made=True, ft_type="technical", ft_n=1, ft_of=1, period=3),  # 26: en medio
        _ev("ft", 1480, HOME, 11, made=True, ft_n=1, ft_of=1, period=3),  # 27: cierra local (una sola vez)
        # canasta y adicional con un técnico FALLADO en medio y su rebote de equipo (ronda 2: 0022200482)
        _ev("fg", 2200, HOME, 11, made=True, period=4),              # 28: la cierra el adicional
        _ev("ft", 2200, HOME, 11, made=False, ft_type="technical", ft_n=1, ft_of=1, period=4),  # 29
        _ev("reb", 2200, HOME, None, reb_type="offensive", period=4),  # 30: rebote de equipo del técnico: nada
        _ev("ft", 2200, HOME, 11, made=False, ft_n=1, ft_of=1, period=4),  # 31: adicional fallado
        _ev("reb", 2201, AWAY, 21, reb_type="defensive", period=4),  # 32: cierra local (una sola vez)
        # numeración contradictoria tras una violación de carril (ronda 2: 0021700103): "1 de 1" y luego "2 de 2"
        _ev("ft", 2300, HOME, 12, made=True, ft_n=1, ft_of=1, period=4),  # 33: no acaba la tanda
        _ev("ft", 2300, HOME, 12, made=False, ft_n=2, ft_of=2, period=4),  # 34
        _ev("reb", 2301, AWAY, 21, reb_type="defensive", period=4),  # 35: cierra local (una sola vez)
        _ev("tov", 2310, AWAY, 21, period=4),                        # 36: cierra visitante
        # "1 de 2", "2 de 2" y otro "1 de 2" (ronda 3: 0021201020), con un cambio en medio: la cierra el último
        _ev("ft", 2400, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 37
        _ev("ft", 2400, HOME, 12, made=True, ft_n=2, ft_of=2, period=4),  # 38
        _ev("sub", 2400, HOME, 15, sub_out=15, period=4),            # 39
        _ev("ft", 2400, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 40: cierra local
        _ev("fg", 2410, AWAY, 21, made=True, period=4),              # 41: cierra visitante
        # "2 de 2" antes de "1 de 2" (ronda 3: 0029600121): la cierra el último
        _ev("ft", 2450, HOME, 12, made=True, ft_n=2, ft_of=2, period=4),  # 42
        _ev("ft", 2450, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 43: cierra local
        # rebote de equipo y pérdida del mismo final (ronda 3: 0022600221, violación de posesión)
        _ev("fg", 2470, AWAY, 21, made=False, period=4),             # 44
        _ev("reb", 2470, HOME, None, reb_type="defensive", period=4),  # 45: cierra visitante
        _ev("tov", 2470, AWAY, None, period=4),                      # 46: el mismo final: nada
        # técnico fallado entre un fallo y su rebote de JUGADOR un segundo después: ese rebote sí cuenta (ronda 3)
        _ev("fg", 2500, HOME, 11, made=False, period=4),             # 47
        _ev("ft", 2500, AWAY, 22, made=False, ft_type="technical", ft_n=1, ft_of=1, period=4),  # 48
        _ev("reb", 2501, AWAY, 21, reb_type="defensive", period=4),  # 49: cierra local
        _ev("tov", 2510, AWAY, 21, period=4),                        # 50: cierra visitante
        # tandas sin "N de N" (ronda 4): las cierra su último tiro libre si sigue una jugada del rival
        _ev("ft", 2600, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 51: "1 de 2" dos veces (0020301086)
        _ev("ft", 2600, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 52: cierra local
        _ev("fg", 2610, AWAY, 21, made=True, period=4),              # 53: cierra visitante
        _ev("ft", 2620, HOME, 12, made=False, ft_n=1, ft_of=2, period=4),  # 54: control: el rebote de equipo del
        _ev("reb", 2620, AWAY, None, period=4),                      # 55: rival tras el primero es bola muerta
        _ev("ft", 2620, HOME, 12, made=False, ft_n=2, ft_of=2, period=4),  # 56   (0021300716)
        _ev("reb", 2621, AWAY, 21, reb_type="defensive", period=4),  # 57: cierra local (una sola vez)
        _ev("tov", 2630, AWAY, 21, period=4),                        # 58: cierra visitante
        _ev("ft", 2640, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 59: doble violación de carril y salto que
        _ev("court", 2640, HOME, 12, period=4),                      # 60: gana el rival (0021300735): cierra local
        _ev("court", 2640, AWAY, 22, period=4),                      # 61
        _ev("fg", 2650, AWAY, 21, made=True, period=4),              # 62: cierra visitante
        _ev("ft", 2660, HOME, 12, made=True, ft_n=1, ft_of=2, period=4),  # 63: el salto lo gana quien lanza: sigue
        _ev("court", 2660, AWAY, 22, period=4),                      # 64
        _ev("fg", 2670, HOME, 11, made=True, period=4),              # 65: cierra local (una sola vez)
        _ev("fg", 2680, AWAY, 21, made=True, period=4),              # 66: control: canasta con el adicional numerado
        _ev("ft", 2680, AWAY, 21, made=True, ft_n=1, ft_of=2, period=4),  # 67: "1 de 2" (0022600070): ya cerrada
        _ev("fg", 2690, HOME, 11, made=True, period=4),              # 68: cierra local
        # rebote de equipo con el balón muerto tras fallar el "1 de 2" (ronda 5): no cuenta como jugada
        _ev("ft", 2700, AWAY, 21, made=False, ft_n=1, ft_of=2, period=4),  # 69: doble violación y salto que gana el
        _ev("reb", 2700, AWAY, None, period=4),                      # 70: rival (0021500497): cierra visitante
        _ev("court", 2700, AWAY, 22, period=4),                      # 71
        _ev("court", 2700, HOME, 12, period=4),                      # 72
        _ev("fg", 2710, HOME, 11, made=True, period=4),              # 73: cierra local
        # pérdida que es el mismo final que la tanda (ronda 5): no cierra otra vez
        _ev("ft", 2720, AWAY, 21, made=True, ft_n=1, ft_of=2, period=4),  # 74: (0049700011)
        _ev("tov", 2720, AWAY, 21, period=4),                        # 75: violación de carril del que lanza: nada
        _ev("ft", 2720, AWAY, 21, made=False, ft_n=2, ft_of=2, period=4),  # 76
        _ev("reb", 2720, HOME, None, period=4),                      # 77: cierra visitante
        _ev("tov", 2730, HOME, 11, period=4),                        # 78: cierra local
        _ev("ft", 2740, AWAY, 21, made=True, ft_n=1, ft_of=1, period=4),  # 79: cierra visitante (0022500054)
        _ev("tov", 2740, AWAY, 22, period=4),                        # 80: violación de carril: nada
        _ev("fg", 2750, HOME, 11, made=True, period=4),              # 81: cierra local
        _ev("fg", 2760, AWAY, 21, made=True, period=4),              # 82: cierra visitante (0022201133)
        _ev("foul", 2760, HOME, 12, period=4),                       # 83: falta del adicional
        _ev("tov", 2760, AWAY, 22, period=4),                        # 84: violación de carril en el adicional: nada
        _ev("fg", 2770, HOME, 11, made=True, period=4),              # 85: cierra local
        _ev("ft", 2780, AWAY, 21, made=True, ft_n=1, ft_of=2, period=4),  # 86: control: último fallado y sin rebote
        _ev("ft", 2780, AWAY, 21, made=False, ft_n=2, ft_of=2, period=4),  # 87
        _ev("tov", 2780, AWAY, 22, period=4),                        # 88: la cierra la pérdida
        _ev("fg", 2790, HOME, 11, made=True, period=4),              # 89: cierra local
        _ev("ft", 2810, AWAY, 21, made=False, ft_n=1, ft_of=2, period=4),  # 90: control: el rebote de equipo tras el
        _ev("reb", 2810, AWAY, None, period=4),                      # 91: primero es bola muerta, pero el que
        _ev("ft", 2810, AWAY, 21, made=False, ft_n=2, ft_of=2, period=4),  # 92: sigue al último es vivo
        _ev("reb", 2810, HOME, None, period=4),                      # 93: cierra visitante
        _ev("fg", 2820, HOME, 11, made=True, period=4),              # 94: cierra local
        # fin de periodo con las filas desordenadas: "2 de 2" y después "1 de 2" (ronda 5: 0029700184)
        _ev("fg", 2900, HOME, 11, made=True, period=5),              # 95: cierra local
        _ev("ft", 3170, AWAY, 21, made=True, ft_n=2, ft_of=2, period=5),  # 96: cierra visitante
        _ev("foul", 3171, HOME, 12, period=5),                       # 97
        _ev("ft", 3171, AWAY, 21, made=True, ft_n=1, ft_of=2, period=5),  # 98: ya cerrada: nada
    ]
    ev = _events(rows)
    opponent = ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64")
    ends = possession_ends(ev, opponent)
    expected = [None, HOME, None, None, None, AWAY, None, None, None, None, None, HOME, AWAY, HOME, None,
                HOME, None, None, AWAY, None, None, HOME, AWAY, None, None, None, None, HOME,
                None, None, None, None, HOME, None, None, HOME, AWAY,
                None, None, None, HOME, AWAY, None, HOME, None, AWAY, None, None, None, HOME, AWAY,
                None, HOME, AWAY, None, None, None, HOME, AWAY, HOME, None, None, AWAY, None, None, HOME,
                AWAY, None, HOME,
                AWAY, None, None, None, HOME,
                None, None, None, AWAY, HOME, AWAY, None, HOME, AWAY, None, None, HOME, None, None, AWAY, HOME,
                None, None, None, AWAY, HOME,
                HOME, AWAY, None, None]
    assert [None if pd.isna(v) else int(v) for v in ends] == expected


TRIP_CASES = {
    # falta, violación de carril y solo el "2 de 2" (ronda 6: 0022300173): una sola posesión
    "pérdida antes del tiro libre": (
        [_ev("foul", 50, AWAY, 21), _ev("tov", 50, HOME, 15), _ev("ft", 50, HOME, 12, made=True, ft_n=2, ft_of=2),
         _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, HOME, AWAY]),
    "pérdida antes del tiro libre fallado": (
        [_ev("foul", 50, AWAY, 21), _ev("tov", 50, HOME, 15), _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2),
         _ev("reb", 51, AWAY, 22, reb_type="defensive"), _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, None, HOME, AWAY]),
    # canasta, falta, pérdida y adicional (ronda 6: 0022600225 y 0020300088): lo cierra el adicional
    "canasta, pérdida y adicional": (
        [_ev("fg", 50, HOME, 12, made=True), _ev("foul", 50, AWAY, 21), _ev("tov", 50, HOME, 15),
         _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=1), _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, None, HOME, AWAY]),
    "canasta, pérdida y adicional fallado": (
        [_ev("fg", 50, HOME, 12, made=True), _ev("foul", 50, AWAY, 21), _ev("tov", 50, HOME, 15),
         _ev("ft", 50, HOME, 12, made=False, ft_n=1, ft_of=1), _ev("reb", 51, AWAY, 22, reb_type="defensive"),
         _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, None, None, HOME, AWAY]),
    # el rebote tras el último tiro libre llega un segundo después: cuenta en la parada del tiro libre
    "rebote un segundo después": (
        [_ev("foul", 50, AWAY, 21), _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2), _ev("tov", 50, HOME, 15),
         _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2), _ev("reb", 51, AWAY, 22, reb_type="defensive"),
         _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, None, None, HOME, AWAY]),
    # control: pérdida y DESPUÉS la falta del rival en el balón suelto: son dos posesiones
    "pérdida y falta en el balón suelto": (
        [_ev("tov", 50, HOME, 15), _ev("foul", 50, AWAY, 21), _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2),
         _ev("ft", 50, HOME, 12, made=True, ft_n=2, ft_of=2), _ev("fg", 60, AWAY, 21, made=True)],
        [HOME, None, None, HOME, AWAY]),
    # falta, cambio, violación de carril, "2 de 2" fallado, rebote ofensivo y canasta (ronda 7: 0021901309): el ataque
    # sigue, lo cierra la canasta
    "la tanda sigue tras el rebote ofensivo": (
        [_ev("foul", 50, AWAY, 21), _ev("sub", 50, HOME, 15, sub_out=15), _ev("sub", 50, HOME, 16, sub_in=16),
         _ev("tov", 50, HOME, 14), _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2),
         _ev("reb", 51, HOME, 14, reb_type="offensive"), _ev("fg", 54, HOME, 14, made=True),
         _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, None, None, None, None, HOME, AWAY]),
    # control: tras el rebote ofensivo juega el rival (falta en ataque, por ejemplo): la pérdida sí la cierra
    "rebote ofensivo y luego juega el rival": (
        [_ev("foul", 50, AWAY, 21), _ev("tov", 50, HOME, 14), _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2),
         _ev("reb", 51, HOME, 14, reb_type="offensive"), _ev("fg", 60, AWAY, 21, made=True)],
        [None, HOME, None, None, AWAY]),
    # control: el rebote ofensivo es de una tanda anterior en el mismo instante (0022200243): la pérdida la cierra
    "rebote ofensivo de la tanda anterior": (
        [_ev("foul", 50, AWAY, 21), _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2),
         _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2), _ev("reb", 50, HOME, 14, reb_type="offensive"),
         _ev("foul", 50, AWAY, 22), _ev("ft", 50, HOME, 13, made=False, ft_n=1, ft_of=2), _ev("tov", 50, HOME, 15),
         _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, None, None, None, None, HOME, AWAY]),
    # control: al final del periodo, un tiro libre que conserva la posesión sí la cierra aunque la anterior fuera suya
    "tiro libre que conserva la posesión al final": (
        [_ev("fg", 700, HOME, 12, made=True), _ev("foul", 710, AWAY, 21),
         _ev("ft", 710, HOME, 12, made=True, ft_type="retain", ft_n=1, ft_of=1)],
        [HOME, None, HOME]),
}


@pytest.mark.parametrize("case", list(TRIP_CASES))
def test_free_throw_trip_closes_once(case):
    """Una tanda de tiros libres (o una canasta y su adicional) con una pérdida del mismo equipo en la misma parada
    cierra una sola posesión (rondas 6 y 7 de la PR #18), con sus controles."""
    rows, expected = TRIP_CASES[case]
    ev = _events(rows)
    ends = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    assert [None if pd.isna(v) else int(v) for v in ends] == expected


LOST_REBOUNDS = {
    # canasta, adicional fallado y canasta del rival (0020900386)
    "adicional fallado": (
        [_ev("fg", 50, HOME, 12, made=True), _ev("foul", 50, AWAY, 21),
         _ev("ft", 50, HOME, 12, made=False, ft_n=1, ft_of=1), _ev("fg", 63, AWAY, 21, made=True)],
        [None, None, HOME, AWAY]),
    # el rebote del rival va antes que el último tiro libre (0021501180)
    "rebote antes del tiro libre": (
        [_ev("foul", 50, AWAY, 21), _ev("ft", 50, HOME, 12, made=False, ft_n=1, ft_of=2), _ev("reb", 50, HOME),
         _ev("sub", 50, AWAY, 25, sub_out=25), _ev("reb", 50, AWAY),
         _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2), _ev("fg", 72, AWAY, 21, made=True)],
        [None, None, None, None, None, HOME, AWAY]),
    # tiros de campo seguidos de los dos equipos, sin ningún rebote: cada fallo cierra la suya
    "tiros de campo": (
        [_ev("fg", 50, HOME, 11, made=True), _ev("fg", 60, AWAY, 21, made=False), _ev("fg", 70, HOME, 11, made=False),
         _ev("tov", 80, AWAY, 21), _ev("fg", 90, HOME, 11, made=False),
         _ev("ft", 95, AWAY, 21, made=True, ft_n=1, ft_of=1)],
        [HOME, AWAY, HOME, AWAY, HOME, AWAY]),
    # control: la última posesión cerrada ya era suya (canasta y fallo desordenados)
    "ya cerrada": (
        [_ev("fg", 50, HOME, 11, made=True), _ev("fg", 50, HOME, 12, made=False), _ev("fg", 60, AWAY, 21, made=True)],
        [HOME, None, AWAY]),
    # control: la tanda ya la cierra la violación de carril
    "cerrada por la pérdida": (
        [_ev("foul", 50, AWAY, 21), _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2), _ev("tov", 50, HOME, 15),
         _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2), _ev("fg", 60, AWAY, 21, made=True)],
        [None, None, HOME, None, AWAY]),
    # control: lo que sigue es un técnico del rival, y el ataque continúa
    "técnico del rival": (
        [_ev("fg", 50, HOME, 11, made=False), _ev("ft", 50, AWAY, 21, made=True, ft_type="technical", ft_n=1, ft_of=1),
         _ev("reb", 51, HOME, 12, reb_type="offensive"), _ev("fg", 53, HOME, 12, made=True)],
        [None, None, None, HOME]),
}


@pytest.mark.parametrize("case", list(LOST_REBOUNDS))
def test_a_miss_without_its_rebound_closes_the_possession(case):
    """Un fallo al que sigue una jugada del rival, sin rebote en medio, cierra la posesión (Codex, PR #20)."""
    rows, expected = LOST_REBOUNDS[case]
    ev = _events(rows)
    ends = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    assert [None if pd.isna(v) else int(v) for v in ends] == expected


@pytest.mark.parametrize("rebounder, tov_at, inbound, seg", [
    (None, 50, False, 0),      # rebote de equipo: bola muerta (0020800157, 0021000857 y 0021100664)
    (14, 50, False, 1),        # rebote de un jugador: balón vivo, con el quinteto nuevo
    (None, 53, False, 1),      # la pérdida es de otro instante: el ataque siguió
    (None, 50, True, 1),       # cinco segundos al sacar, con el reloj parado: otra jugada (0022000539; Codex, ronda 2)
])
def test_lane_violation_after_a_team_rebound_goes_with_its_free_throws(rebounder, tov_at, inbound, seg):
    """Último tiro libre fallado tras un cambio, rebote de equipo y violación de carril en la misma parada: la posesión
    va al tramo de la falta, como los puntos de la tanda (Codex, PR #20)."""
    ev = _events([
        _ev("foul", 50, AWAY, 21), _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2),
        _ev("sub", 50, HOME, 15, sub_out=15), _ev("sub", 50, HOME, 16, sub_in=16),
        _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2), _ev("reb", 50, HOME, rebounder, reb_type="offensive"),
        _ev("tov", tov_at, HOME, 12, inbound_tov=inbound), _ev("fg", 60, AWAY, 21, made=True),
    ])
    ev["seg"] = segment_ids(ev)
    ev["credit_seg"] = credit_segments(ev, pd.Series(HOME, index=ev.index))
    ev["poss_end"] = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    assert [None if pd.isna(v) else int(v) for v in ev["poss_end"]] == [None] * 6 + [HOME, AWAY]
    assert ev["seg"].iloc[6] == 1 and possession_credit(ev).iloc[6] == seg


def test_subs_at_different_times_are_different_batches():
    """Dos cambios seguidos sin jugadas entre ellos, pero con el reloj distinto, son dos tramos (Antigravity)."""
    ev = _events([_ev("sub", 100, HOME, 15, sub_out=15), _ev("sub", 100, HOME, 16, sub_in=16),
                  _ev("sub", 119, HOME, 14, sub_out=14), _ev("sub", 119, HOME, 17, sub_in=17)])
    assert segment_ids(ev).tolist() == [1, 1, 2, 2]


def test_free_throw_trip_possession_goes_to_the_stint_of_the_foul():
    """Último tiro libre fallado y rebote defensivo tras un cambio: la posesión va al tramo de la falta, como los
    puntos del primer tiro libre (si no, ese tramo tendría puntos y 0 posesiones)."""
    ev = _events([
        _ev("foul", 50, AWAY, 21),
        _ev("sub", 50, HOME, 15, sub_out=15), _ev("sub", 50, HOME, 16, sub_in=16),
        _ev("ft", 50, HOME, 12, made=True, ft_n=1, ft_of=2),
        _ev("ft", 50, HOME, 12, made=False, ft_n=2, ft_of=2),
        _ev("reb", 51, AWAY, 22, reb_type="defensive"),
    ])
    ev["seg"] = segment_ids(ev)
    ev["credit_seg"] = credit_segments(ev, pd.Series(HOME, index=ev.index))
    ev["poss_end"] = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    assert ev["poss_end"].iloc[5] == HOME and ev["seg"].iloc[5] == 1
    assert possession_credit(ev).tolist() == [0, 1, 1, 0, 0, 0]
    # rebote OFENSIVO que cierra la posesión porque se acaba el periodo: se queda en su tramo (ronda 2: 0020900764)
    ev.loc[5, ["team", "reb_type"]] = [HOME, "offensive"]
    ev["poss_end"] = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    assert ev["poss_end"].iloc[5] == HOME
    assert possession_credit(ev).tolist() == [0, 1, 1, 0, 0, 1]
    # rebote sin tipo ni equipo: possession_ends lo toma por defensivo y possession_credit igual (Antigravity, ronda 3)
    ev.loc[5, ["team", "reb_type"]] = [pd.NA, None]
    ev["poss_end"] = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    assert ev["poss_end"].iloc[5] == HOME
    assert possession_credit(ev).tolist() == [0, 1, 1, 0, 0, 0]


@pytest.mark.parametrize("old_format", [True, False])
@pytest.mark.parametrize("first_missed", [False, True])
def test_lane_violation_turnover_possession_goes_to_the_stint_of_the_foul(old_format, first_missed):
    """Violación de carril del equipo que lanza tras el primer tiro libre, anotada como pérdida, con cambios en medio:
    la posesión va al tramo de la falta, como el punto (ronda 4: 0022301133 y, en el formato antiguo, 0020100818).
    También si el primero se falla y le sigue un rebote de equipo con el balón muerto (ronda 5: 0020200046 y, en el
    moderno, 0022301030). Una pérdida en otro instante se queda en su tramo."""
    fmt = {"v3": not old_format, "paired": not old_format}

    def sub(t, team, out_, in_):
        """Formato antiguo: una fila por cambio; moderno: una por jugador que sale o entra."""
        if old_format:
            return [_ev("sub", t, team, out_, sub_out=out_, sub_in=in_, **fmt)]
        return [_ev("sub", t, team, out_, sub_out=out_, **fmt), _ev("sub", t, team, in_, sub_in=in_, **fmt)]

    first = [_ev("ft", 50, HOME, 12, made=not first_missed, ft_n=1, ft_of=2, **fmt)]   # del tramo 0
    if first_missed:
        first.append(_ev("reb", 50, HOME, None, **fmt))                                 # bola muerta
    ev = _events([
        _ev("foul", 50, AWAY, 21, **fmt), *first, *sub(50, HOME, 15, 16),
        _ev("tov", 50, HOME, 16, **fmt),                             # violación de carril: cierra local
        _ev("fg", 60, AWAY, 21, made=True, **fmt),                   # cierra visitante
        _ev("foul", 80, AWAY, 22, **fmt),
        _ev("ft", 80, HOME, 12, made=True, ft_n=1, ft_of=2, **fmt),  # del tramo 1
        *sub(80, AWAY, 25, 26),
        _ev("tov", 85, HOME, 11, **fmt),                             # pérdida en otro instante: cierra local
    ])
    ev["seg"] = segment_ids(ev)
    ev["credit_seg"] = credit_segments(ev, pd.Series(HOME, index=ev.index))
    ev["poss_end"] = possession_ends(ev, ev["team"].map({HOME: AWAY, AWAY: HOME}).astype("Int64"))
    tov = ev.index[ev["kind"].eq("tov")]
    assert ev.loc[ev["poss_end"].notna(), "kind"].tolist() == ["tov", "fg", "tov"]
    assert ev.loc[tov, "poss_end"].tolist() == [HOME, HOME]
    assert ev.loc[tov, "seg"].tolist() == [1, 2]
    assert possession_credit(ev)[tov].tolist() == [0, 2]


@pytest.mark.parametrize("foul, shots, keeps", [
    ("Away From Play", 1, True),
    ("Inbound", 1, True),
    ("Clear Path", 1, True),          # el tiro libre no dice "Clear Path" (los que sí, ya son 'retain' en load_season)
    ("Punching", 1, True),
    ("Away From Play", 2, False),     # con dos tiros libres es una falta normal en bonus (ronda 2: 0020000038)
    ("Inbound", 2, False),            # (ronda 2: 0020000059)
    ("Clear Path", 2, False),
    ("Flagrant Type 1", 2, True),     # flagrante: siempre (ronda 2: 0021700108)
    ("Shooting", 1, False),
])
def test_old_format_free_throws_that_keep_the_ball(foul, shots, keeps):
    """Formato antiguo: el tiro libre de estas faltas no trae nada especial en su fila; la falta sí."""
    old = {"v3": False, "paired": False}
    ev = _events([_ev("foul", 100, AWAY, 21, foul_sub=foul, **old)]
                 + [_ev("ft", 100, HOME, 12, made=True, ft_n=n, ft_of=shots, **old) for n in range(1, shots + 1)])
    ev["seg"] = segment_ids(ev)
    _, cause = _causing_foul(ev, pd.Series(HOME, index=ev.index))
    assert retained_free_throws(ev, cause).tolist() == [False] + [keeps] * shots


def test_infer_starters_and_impossible_subs():
    ev = _events([
        _ev("court", 5, HOME, 11),
        _ev("sub", 10, HOME, 15, sub_out=15), _ev("sub", 10, HOME, 16, sub_in=16),  # 15 sale sin haber entrado
        _ev("court", 20, HOME, 16),                                  # 16 aparece después de entrar: suplente
        _ev("sub", 30, HOME, 11, sub_in=11),                         # entra quien ya está: cambio imposible
    ])
    ev["seg"] = segment_ids(ev)
    appear = ev.loc[ev["kind"].eq("court"), ["game_id", "period", "team", "person", "seq"]]
    subs = ev.loc[ev["kind"].eq("sub"), ["game_id", "period", "team", "seq", "seg", "sub_in", "sub_out"]]
    starters = infer_starters(appear, subs)
    assert sorted(starters["person"]) == [11, 15]
    periods = pd.DataFrame({"game_id": [GID], "period": [1], "home_id": [HOME], "away_id": [AWAY]})
    lineups = run_lineups(periods, subs, {(GID, 1, HOME): set(starters["person"])})
    assert lineups["home"].tolist() == [frozenset({11, 15}), frozenset({11, 16}), frozenset({11, 16})]
    assert lineups["bad"].eq(1).all()


def test_merge_segments():
    a, a2, b = frozenset({1}), frozenset({2}), frozenset({3})
    seg = pd.DataFrame({
        "game_id": GID, "period": 1, "seg": range(5), "home": [a, a2, a, a2, a], "away": [b] * 5, "bad": 0,
        "start": [0.0, 100, 100, 200, 200], "end": [100.0, 100, 200, 200, 720],
        "home_pts": [2, 0, 0, 1, 0], "away_pts": [0, 0, 3, 0, 2], "home_poss": [1, 0, 1, 0, 1], "away_poss": [0, 0, 1, 0, 1],
    })
    out = merge_segments(seg)
    # el tramo 1 (sin duración ni nada) se quita y 0 y 2 quedan seguidos con el mismo quinteto: se unen;
    # el 3 no tiene duración pero sí puntos (un técnico tras el cambio): se queda
    assert out[["start", "end", "home_pts", "away_pts"]].values.tolist() == [[0, 200, 2, 3], [200, 200, 1, 0], [200, 720, 0, 2]]
    assert out["stint_number"].tolist() == [1, 2, 3]
    assert out["home_score_start"].tolist() == [0, 2, 3] and out["away_score_start"].tolist() == [0, 3, 3]


# --- Partido completo --------------------------------------------------------------------------------------------------

def _game(old_format: bool, late_play: str | None = None, team_tov: int | None = None,
          ejected: float | None = None):
    """Un periodo: canasta local; falta visitante, cambio local (15 por 16) y dos tiros libres anotados; triple
    visitante. Los tiros libres son del primer tramo, aunque se lancen después del cambio. Con `late_play`, 15
    aparece cuando ya no está en pista: en una jugada suya a mitad del segundo tramo ("own"), recibiendo una falta a
    mitad del segundo tramo ("drawn", solo en `people`) o en una jugada suya justo al final del periodo ("end"). Con
    `team_tov`, una pérdida de equipo (sin jugador) con ese ID de equipo al final. Con `ejected` (100 o 200), 15 es
    expulsado en ese instante."""
    fmt = {"v3": not old_format, "paired": not old_format}
    starters = [_ev("court", 1, HOME, p, **fmt) for p in (11, 12, 13, 14, 15)]
    starters += [_ev("court", 1, AWAY, p, **fmt) for p in (21, 22, 23, 24, 25)]
    if old_format:   # una fila por cambio, con quien entra solo en la descripción
        sub = [_ev("sub", 200, HOME, 15, sub_out=15, sub_in_name="J. Smith", **fmt)]
    else:
        sub = [_ev("sub", 200, HOME, 15, sub_out=15, **fmt), _ev("sub", 200, HOME, 16, sub_in=16, **fmt)]
    eject = {t: [_ev("ejection", t, HOME, 15, **fmt)] if ejected == t else [] for t in (100, 200)}
    rows = starters + [_ev("fg", 100, HOME, 11, made=True, pts=2, **fmt)] + eject[100] + [
        _ev("foul", 200, AWAY, 21, **fmt)] + sub + [
        _ev("ft", 200, HOME, 12, made=True, ft_n=1, ft_of=2, pts=1, **fmt),
        _ev("ft", 200, HOME, 12, made=True, ft_n=2, ft_of=2, pts=1, **fmt), *eject[200],
    ] + {"own": [_ev("court", 300, HOME, 15, **fmt)], "drawn": [_ev("foul", 300, AWAY, 21, **fmt)]}.get(late_play, []) + [
        _ev("fg", 400, AWAY, 22, made=True, pts=3, **fmt),
    ] + ([_ev("court", 720, HOME, 15, **fmt)] if late_play == "end" else []) + (
        [_ev("tov", 500, team_tov, None, **fmt)] if team_tov else [])
    events = _events(rows)
    people = pd.DataFrame({"game_id": pd.Series(dtype=str), "seq": pd.Series(dtype="int64"),
                           "person": pd.Series(dtype="int64")})
    if late_play == "drawn":
        seq = events.loc[events["kind"].eq("foul") & events["elapsed"].eq(300), "seq"]
        people = pd.DataFrame({"game_id": GID, "seq": seq.astype("int64").to_numpy(), "person": [15]})
    games = pd.DataFrame({"game_id": [GID], "home_id": [HOME], "away_id": [AWAY], "home_pts": [4], "away_pts": [3]})
    # minutos enteros truncados, como Eoin hasta 2023-24 (15 jugó 200 s y 16, 520 s)
    box = [(11, 12, 1), (12, 12, 1), (13, 12, 1), (14, 12, 1), (15, 3, 4), (16, 8, -3)]
    box += [(p, 12, -1) for p in (21, 22, 23, 24, 25)]
    roster = pd.DataFrame([{"game_id": GID, "nba_person_id": p, "franchise_id": HOME if p < 20 else AWAY,
                            "player_name": "John Smith" if p == 16 else f"Player {p}", "minutes": float(m),
                            "plus_minus": pm, "starter": p not in (16,)} for p, m, pm in box])
    team_box = pd.DataFrame({"game_id": GID, "franchise_id": [HOME, AWAY], "fga": [1, 1], "orb": [0, 0],
                             "tov": [0, 0], "fta": [2, 0]})
    return events, people, games, roster, team_box


@pytest.mark.parametrize("old_format", [False, True])
def test_reconstruct_game(old_format):
    stints, status = reconstruct(*_game(old_format))
    assert status["status"].tolist() == ["ok"]
    assert stints["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16})]
    assert stints[["start", "end"]].values.tolist() == [[0, 200], [200, 720]]
    assert stints[["home_pts", "away_pts", "home_score_start", "away_score_start"]].values.tolist() == [
        [4, 0, 0, 0], [0, 3, 4, 0]]
    assert stints[["home_poss", "away_poss"]].values.tolist() == [[2, 0], [0, 1]]
    assert stints["game_validated"].all() and stints["possessions_validated"].all()


def test_table_contract():
    events, people, games, roster, team_box = _game(False)
    stints, _ = reconstruct(events, people, games, roster, team_box)
    meta = games.assign(season=2015, season_type="regular", game_date=pd.Timestamp("2014-10-28"),
                        home_team_abbr="AAA", away_team_abbr="BBB")
    xref = {p: f"player{p:02d}" for p in range(11, 26) if p != 25}   # 25 sin cruce con BBRef: player_id nulo
    table = to_table(stints, meta, xref)
    assert table.columns.tolist() == COLUMNS
    assert table["home_player_5"].tolist() == ["player15", "player16"]
    assert table["away_player_5"].isna().all() and table["away_nba_person_5"].eq(25).all()
    assert table["score_diff_start"].tolist() == [0, 4]
    validate("lineup_stints", LINEUP_STINTS, table)
    broken = table.assign(away_nba_person_1=table["home_nba_person_1"])     # un jugador en los dos equipos
    with pytest.raises(RuntimeError):
        validate("lineup_stints", LINEUP_STINTS, broken)
    with pytest.raises(RuntimeError):
        validate("lineup_stints", LINEUP_STINTS, table.assign(stint_number=[1, 3]))
    # un hueco y un solapamiento que se compensan no pasan (Codex); ni un primer tramo que no empieza 0-0
    shifted = table.assign(start_seconds=[0.0, 190.0], duration_seconds=[200.0, 530.0])
    with pytest.raises(RuntimeError):
        validate("lineup_stints", LINEUP_STINTS, shifted)
    with pytest.raises(RuntimeError):
        validate("lineup_stints", LINEUP_STINTS, table.assign(home_score_start=[1, 5], score_diff_start=[1, 5]))


def test_reconstruct_flags_wrong_plus_minus_and_bad_score():
    events, people, games, roster, team_box = _game(False)
    roster.loc[roster["nba_person_id"].eq(16), "plus_minus"] = -1
    stints, _ = reconstruct(events, people, games, roster, team_box)
    assert not stints["game_validated"].any()
    _, status = reconstruct(events, people, games.assign(home_pts=5), roster, team_box)
    assert status["status"].tolist() == ["score_mismatch"]


@pytest.mark.parametrize("team_id", [HOME, OLD_CHARLOTTE])
def test_old_charlotte_team_id_counts_for_charlotte(team_id):
    """1996-97 a 2001-02: las jugadas de equipo de Charlotte traen su ID antiguo (hoy New Orleans). Su pérdida de
    equipo cierra la posesión de Charlotte igual que con el ID de `silver.games` (Antigravity, ronda 3)."""
    stints, _ = reconstruct(*_game(False, team_tov=team_id))
    assert stints[["home_poss", "away_poss"]].values.tolist() == [[2, 0], [1, 1]]


@pytest.mark.parametrize("late_play", ["own", "drawn", "end"])
def test_reconstruct_flags_plays_by_players_off_the_court(late_play):
    """Alguien que juega sin estar en pista: minutos y +/- cuadran, pero el partido no se valida (Codex, rondas 1 y 2).
    También si solo aparece como participante adicional (recibe la falta) o justo al final del periodo, sin cambios
    en ese instante."""
    stints, _ = reconstruct(*_game(False, late_play=late_play))
    assert not stints["game_validated"].any() and stints["possessions_validated"].all()


@pytest.mark.parametrize("ejected, validated", [(100, False), (200, True)])
def test_a_player_on_court_after_his_ejection_invalidates_the_game(ejected, validated):
    """15 es expulsado a los 100 s y no sale hasta el cambio de los 200 s: los minutos y el +/- cuadran, pero no puede
    seguir en pista (Codex, ronda 9: Chriss en `0042100225`). Si lo expulsan cuando sale, vale."""
    stints, _ = reconstruct(*_game(False, ejected=ejected))
    assert stints["game_validated"].all() == validated and stints["possessions_validated"].all()


def test_silent_starter_is_filled_from_the_box_score():
    """Un titular que juega el periodo entero sin registrar nada (14) no aparece en el jugada a jugada: se completa
    con quien tiene en el box score ese periodo de minutos sin explicar."""
    events, people, games, roster, team_box = _game(False)
    events = events[~(events["kind"].eq("court") & events["person"].eq(14))].reset_index(drop=True)
    stints, status = reconstruct(events, people, games, roster, team_box)
    assert status["status"].tolist() == ["ok"]
    assert stints["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16})]
    assert stints["game_validated"].all()


# --- Rotación y posesiones oficiales (playoffs y play-in) -------------------------------------------------------------

GAMES = pd.DataFrame({"game_id": [GID], "home_id": [HOME], "away_id": [AWAY]})


def _rot(pm15: float = 4, pm16: float = -3, extra: tuple = ()) -> pd.DataFrame:
    """Rotación oficial de `_game`: 15 juega hasta el cambio (200 s) y 16 desde él; el resto, todo el periodo. `pm15`
    y `pm16`: su +/- oficial (4 y -3 si los tiros libres van con 15, como en el box score; 2 y -1 si van con 16)."""
    rows = [(HOME, p, 0, 720, 1) for p in (11, 12, 13, 14)] + [(HOME, 15, 0, 200, pm15), (HOME, 16, 200, 720, pm16)]
    return _rot_rows(rows + [(AWAY, p, 0, 720, -1) for p in (21, 22, 23, 24, 25)] + list(extra))


def _rot_rows(rows) -> pd.DataFrame:
    """Rotación oficial a partir de tuplas (equipo, jugador, entra, sale, +/-)."""
    return pd.DataFrame([{"game_id": GID, "team": t, "person": p, "in_s": float(a), "out_s": float(b),
                          "pt_diff": float(d)} for t, p, a, b, d in rows])


def test_load_official(tmp_path):
    pd.DataFrame({"game_id": [42200103, 42200103], "team_id": [HOME, HOME], "person_id": [11, 12],
                  "in_time_real": [0.0, 1200.0], "out_time_real": [7200.0, 1200.0], "pt_diff": [3.0, None]}
                 ).to_parquet(tmp_path / "game_rotation.parquet")
    pd.DataFrame({"game_id": ["0042200103"], "team_id": [HOME], "possessions": [98]}
                 ).to_parquet(tmp_path / "team_possessions.parquet")
    rot, poss = load_official(tmp_path)
    assert rot.to_dict("records") == [                     # décimas → segundos; el rato de 0 s se conserva
        {"game_id": "0042200103", "team": HOME, "person": 11, "in_s": 0.0, "out_s": 720.0, "pt_diff": 3.0},
        {"game_id": "0042200103", "team": HOME, "person": 12, "in_s": 120.0, "out_s": 120.0, "pt_diff": 0.0}]
    assert poss.to_dict("records") == [{"game_id": "0042200103", "team": HOME, "possessions": 98.0}]
    rot, poss = load_official(tmp_path / "no_existe")
    assert rot.empty and poss.empty


def test_alias_teams_only_in_games_of_the_new_charlotte():
    games = pd.DataFrame({"game_id": [GID, "0040000001"], "home_id": [HOME, OLD_CHARLOTTE], "away_id": [AWAY, AWAY]})
    df = pd.DataFrame({"game_id": [GID, "0040000001"], "team": [OLD_CHARLOTTE, OLD_CHARLOTTE]})
    assert alias_teams(df, games)["team"].tolist() == [HOME, OLD_CHARLOTTE]   # el ID antiguo es hoy New Orleans


@pytest.mark.parametrize("rot, ends, ok", [
    (_rot(), 720.0, True),
    (_rot()[lambda d: d["person"].ne(16)], 720.0, False),                        # un hueco: cuatro en pista
    (_rot(extra=((HOME, 17, 100, 300, 0),)), 720.0, False),                      # un rato solapado: seis en pista
    (_rot(), 1020.0, False),                                                     # acaba antes que el partido
    (_rot().assign(in_s=lambda d: d["in_s"].where(d["in_s"].gt(0), 5.0)), 720.0, False),   # empieza tarde
    (_rot(extra=((1610612738, 31, 0, 720, 0),)), 720.0, False),                  # un equipo que no juega
    (_rot().assign(in_s=lambda d: d["in_s"].replace(200.0, 200.04)), 720.0, True),   # sale a 200,0 y entra a 200,04
    (_rot(extra=((HOME, 19, 300, 300, 2),)), 720.0, True),                       # un rato de 0 s no cuenta
    # cinco por equipo, pero imposibles (Codex y Antigravity, ronda 9): un rato solapado que compensa uno invertido;
    (_rot(extra=((HOME, 17, 250, 300, 0), (HOME, 19, 300, 250, 0))), 720.0, False),
    # 16 dos veces a la vez, en el hueco de 14;
    (pd.concat([_rot()[lambda d: d["person"].ne(14)],
                _rot_rows([(HOME, 14, 0, 300, 0), (HOME, 14, 400, 720, 0), (HOME, 16, 300, 400, 0)])]), 720.0, False),
    # 11 en los dos equipos; empieza antes del partido; acaba después
    (pd.concat([_rot()[lambda d: d["person"].ne(25)], _rot_rows([(AWAY, 11, 0, 720, -1)])]), 720.0, False),
    (_rot().assign(in_s=lambda d: d["in_s"].replace(0.0, -5.0)), 720.0, False),
    (_rot(), 600.0, False),
])
def test_rotation_games_needs_five_per_team_from_start_to_end(rot, ends, ok):
    assert rotation_games(rot, GAMES, pd.Series({GID: ends})) == ({GID} if ok else set())


def test_rotation_lineups_order_changes_of_the_same_instant_with_the_pbp():
    """Dos tandas de cambios en el mismo instante (15 por 16, un tiro libre, 14 por 17): la rotación les da el mismo
    instante y el tramo de en medio, que no dura nada, sale del jugada a jugada. Un cambio que la rotación no
    confirma (11 por 18) no cuenta. Un cambio oficial a mitad de tramo (17 por 18 a los 500 s) lo marca en `bad`."""
    rot = _rot_rows([(HOME, p, 0, 720, 0) for p in (11, 12, 13)] + [(HOME, p, 0, 200, 0) for p in (14, 15)]
                    + [(HOME, 16, 200, 720, 0), (HOME, 17, 200, 500, 0), (HOME, 18, 500, 720, 0)]
                    + [(HOME, 19, 300, 300, 0)]                         # rato de 0 s: ni está en pista ni es un cambio
                    + [(AWAY, p, 0, 720, 0) for p in (21, 22, 23, 24, 25)])
    times = pd.DataFrame({"game_id": GID, "period": 1, "seg": [0, 1, 2], "start": [0.0, 200.0, 200.0],
                          "end": [200.0, 200.0, 720.0]})
    subs = pd.DataFrame({"game_id": GID, "period": 1, "seg": [1, 1, 1, 2],
                         "team": pd.array([HOME] * 4, dtype="Int64"),
                         "sub_out": pd.array([15, None, 11, 14], dtype="Int64"),
                         "sub_in": pd.array([None, 16, 18, 17], dtype="Int64")})
    out = rotation_lineups(rot, times, GAMES, subs)
    assert out["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16}),
                                    frozenset({11, 12, 13, 16, 17})]
    assert out["away"].eq(frozenset({21, 22, 23, 24, 25})).all()
    assert out["bad"].tolist() == [0, 0, 1]
    without = rotation_lineups(rot, times, GAMES)          # sin el jugada a jugada: el quinteto tras los cambios
    assert without.at[1, "home"] == frozenset({11, 12, 13, 16, 17})


@pytest.mark.parametrize("pm15, pm16, pts", [
    (4, -3, [[4, 0], [0, 3]]),       # la NBA da los tiros libres al tramo de la falta, como nosotros
    (2, -1, [[2, 0], [2, 3]]),       # los da al quinteto que los lanza: se mueven al tramo siguiente
])
def test_points_at_a_change_follow_the_official_plus_minus(pm15, pm16, pts):
    """Los tiros libres se lanzan en el instante del cambio: van al tramo con el que cuadra el +/- oficial, y su
    posesión con ellos. El partido se valida con el +/- de la rotación aunque el box score diga otra cosa."""
    events, people, games, roster, team_box = _game(False)
    stints, status = reconstruct(events, people, games, roster, team_box, _rot(pm15, pm16))
    assert status["status"].tolist() == ["ok"]
    assert stints[["home_pts", "away_pts"]].values.tolist() == pts
    assert stints[["home_poss", "away_poss"]].values.tolist() == ([[2, 0], [0, 1]] if pm15 == 4 else [[1, 0], [1, 1]])
    assert stints["game_validated"].all()


@pytest.mark.parametrize("box16, pm15, validated", [
    (-3, 6, True),       # la rotación tiene un error suelto: cuadra con el box score
    (-1, 4, True),       # el box score tiene un error suelto: cuadra con la rotación
    (-1, 6, False),      # no cuadra con ninguno de los dos
])
def test_plus_minus_validates_against_the_box_score_or_the_rotation(box16, pm15, validated):
    events, people, games, roster, team_box = _game(False)
    roster.loc[roster["nba_person_id"].eq(16), "plus_minus"] = box16
    stints, _ = reconstruct(events, people, games, roster, team_box, _rot(pm15=pm15))
    assert stints["home_pts"].tolist() == [4, 0]
    assert stints["game_validated"].all() == validated


def test_rotation_rebuilds_a_game_with_an_unresolvable_sub():
    """Formato antiguo con un cambio cuyo nombre no se resuelve: sin la rotación falta quien entra y el partido se
    pierde; con ella sale entero y se valida."""
    events, people, games, roster, team_box = _game(True)
    events["sub_in_name"] = events["sub_in_name"].replace("J. Smith", "Nadie Conocido")
    _, status = reconstruct(events, people, games, roster, team_box)
    assert status["status"].tolist() == ["incomplete_lineup"]
    stints, status = reconstruct(events, people, games, roster, team_box, _rot())
    assert status["status"].tolist() == ["ok"]
    assert stints["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16})]
    assert stints["game_validated"].all() and stints["possessions_validated"].all()


@pytest.mark.parametrize("rot", [
    _rot(extra=((HOME, 17, 100, 300, 0),)),                                      # incoherente: seis en pista
    _rot().assign(in_s=lambda d: d["in_s"].replace(200.0, 300.0),                # coherente, pero con el cambio a
                  out_s=lambda d: d["out_s"].replace(200.0, 300.0)),             # los 300 s: valida peor
    pd.concat([_rot()[lambda d: d["person"].ne(25)],                            # coherente, pero 11 en los dos
               _rot_rows([(AWAY, 11, 0, 720, -1)])], ignore_index=True),        # equipos: no se puede representar
])
def test_the_pbp_version_stays_when_the_rotation_is_broken_or_validates_worse(rot):
    events, people, games, roster, team_box = _game(False)
    stints, status = reconstruct(events, people, games, roster, team_box, rot)
    assert status["status"].tolist() == ["ok"]
    assert stints["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16})]
    assert stints["game_validated"].all()


def test_points_are_what_each_basket_is_worth_when_they_add_up_to_the_final_score():
    """El marcador de origen trae un valor suelto equivocado (como `0021700026`: 85, 91 con un tiro libre, 87): los
    puntos salen del valor de cada jugada. Si la suma no da el resultado final (falta una canasta), se queda el
    marcador de origen."""
    events, _, games, _, _ = _game(False)
    good = events[["home_score", "away_score"]]
    glitch = events.copy()
    first_ft = glitch.index[glitch["kind"].eq("ft")][0]
    glitch.loc[first_ft:, "home_score"] = 4                               # 2, 4 (y no 3), 4
    glitch.loc[glitch.index < first_ft, "away_score"] = 3                 # y el triple visitante, apuntado antes
    fixed, ids = score_by_value(glitch, games)
    assert ids == {GID}
    pd.testing.assert_frame_equal(fixed[["home_score", "away_score"]], good)
    assert fixed.drop(columns=["home_score", "away_score"]).equals(glitch.drop(columns=["home_score", "away_score"]))
    missing = glitch.assign(value=glitch["value"].where(glitch.index != first_ft, 0))
    source, ids = score_by_value(missing, games)
    assert source[["home_score", "away_score"]].equals(glitch[["home_score", "away_score"]]) and ids == set()


def test_a_wrong_score_in_the_source_does_not_move_points_to_another_stint():
    """El marcador de origen da al triple visitante de los 400 s (segundo tramo) sus puntos en la canasta local de los
    100 s (primer tramo): sin sumar el valor de cada canasta, el +/- no cuadraría y el partido no validaría."""
    events, people, games, roster, team_box = _game(False)
    events.loc[events["elapsed"].ge(100), "away_score"] = 3
    stints, status = reconstruct(events, people, games, roster, team_box)
    assert status["status"].tolist() == ["ok"] and status["by_value"].tolist() == [True]
    assert stints[["home_pts", "away_pts"]].values.tolist() == [[4, 0], [0, 3]]
    assert stints["game_validated"].all()
    # un marcador final equivocado en origen tampoco descarta el partido si las canastas suman el resultado
    events.loc[events.index[-1], "away_score"] = 5
    _, status = reconstruct(events, people, games, roster, team_box)
    assert status["status"].tolist() == ["ok"]


def test_the_rotation_only_replaces_regular_season_games_that_do_not_validate():
    """Con `only_failing`, un partido que ya pasa las dos validaciones se queda con el jugada a jugada aunque la
    rotación también valide (sin él, si empatan manda la rotación, que aquí mueve los tiros libres de tramo); uno que
    no valida, o que no se puede reconstruir, sí la usa."""
    events, people, games, roster, team_box = _game(False)
    rot, points = _rot(2, -1), ["home_pts", "away_pts"]
    tie, _ = reconstruct(events, people, games, roster, team_box, rot)
    kept, _ = reconstruct(events, people, games, roster, team_box, rot, only_failing={GID})
    assert tie[points].values.tolist() == [[2, 0], [2, 3]] and kept[points].values.tolist() == [[4, 0], [0, 3]]
    assert (kept["game_validated"] & kept["possessions_validated"]).all()
    other, _ = reconstruct(events, people, games, roster, team_box, rot, only_failing={"0021400002"})
    assert other[points].values.tolist() == [[2, 0], [2, 3]]
    wrong_box = roster.assign(plus_minus=roster["plus_minus"].where(roster["nba_person_id"].ne(16), 5))
    fixed, _ = reconstruct(events, people, games, wrong_box, team_box, rot, only_failing={GID})
    assert fixed[points].values.tolist() == [[2, 0], [2, 3]] and fixed["game_validated"].all()
    # tampoco basta con los minutos y el +/-: si no pasa la validación de posesiones, también se prueba la rotación
    far = pd.DataFrame({"game_id": GID, "team": [HOME, AWAY], "possessions": [20.0, 20.0]})
    fixed, _ = reconstruct(events, people, games, roster, team_box, rot, far, only_failing={GID})
    assert fixed[points].values.tolist() == [[2, 0], [2, 3]]
    assert fixed["game_validated"].all() and not fixed["possessions_validated"].any()
    events, people, games, roster, team_box = _game(True)
    events["sub_in_name"] = events["sub_in_name"].replace("J. Smith", "Nadie Conocido")
    _, status = reconstruct(events, people, games, roster, team_box, _rot(), only_failing={GID})
    assert status["status"].tolist() == ["ok"]


def _build(monkeypatch, ids: dict[str, str], without_plays: tuple = ()) -> pd.DataFrame:
    """`build_lineup_stints` con el partido de `_game` repetido en cada ID de `ids` (ID → tipo de partido). Los de
    `without_plays` no tienen jugada a jugada."""
    events, people, games, roster, team_box = _game(False)

    def both(df: pd.DataFrame) -> pd.DataFrame:
        return pd.concat([df.assign(game_id=i) for i in ids], ignore_index=True)

    def plays(df: pd.DataFrame) -> pd.DataFrame:
        return pd.concat([df.assign(game_id=i) for i in ids if i not in without_plays], ignore_index=True)

    con = duckdb.connect()
    tables = {
        "silver_games": both(games.rename(columns={"home_id": "home_franchise_id", "away_id": "away_franchise_id"})
                             ).assign(season=2015, season_type=list(ids.values()), game_date=pd.Timestamp("2015-01-01"),
                                      home_team_abbr="CHO", away_team_abbr="ATL"),
        "silver_player_games": both(roster).assign(season=2015),
        "silver_team_games": both(team_box).assign(season=2015),
        "xref_players": pd.DataFrame({"nba_person_id": [11], "player_id": ["unojug01"]}),
        "wyatt_pbp": pd.DataFrame({"x": [1]}),
    }
    for name, df in tables.items():
        con.register("df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM df")
    monkeypatch.setattr(lineups, "load_season", lambda con, season: (plays(events), plays(people)))
    monkeypatch.setattr(lineups, "register_wyatt", lambda con: None)
    poss = pd.DataFrame({"game_id": GID, "team": [HOME, AWAY], "possessions": [2.0, 1.0]})
    monkeypatch.setattr(lineups, "load_official", lambda: (both(_rot(2, -1)), both(poss)))
    return lineups.build_lineup_stints(con)


def test_build_uses_the_rotation_by_season_type(monkeypatch, capsys):
    """En la tabla Silver, un partido de temporada regular que valida se queda con el jugada a jugada, y el mismo
    partido en playoffs usa la rotación."""
    out = _build(monkeypatch, {GID: "regular", "0041400101": "playoffs"})
    pts = {k: v[["home_pts", "away_pts"]].values.tolist() for k, v in out.groupby("season_type")}
    assert pts == {"regular": [[4, 0], [0, 3]], "playoffs": [[2, 0], [2, 3]]}
    assert (out["game_validated"] & out["possessions_validated"]).all()
    assert "sin quintetos" not in capsys.readouterr().out


def test_build_warns_of_postseason_games_without_lineups(monkeypatch, capsys):
    """Un partido de playoffs o play-in sin quintetos se dice por su ID, con la descarga que lo arregla (T-47); uno de
    temporada regular, no: solo cuenta en el resumen."""
    ids = {GID: "regular", "0021400999": "regular", "0041400101": "playoffs", "0041400305": "playoffs"}
    out = _build(monkeypatch, ids, without_plays=("0021400999", "0041400305"))
    assert sorted(out["game_id"].unique()) == sorted([GID, "0041400101"])
    warning = [line for line in capsys.readouterr().out.splitlines() if "sin quintetos" in line]
    assert len(warning) == 1 and "AVISO: 1 partidos" in warning[0] and "(0041400305)" in warning[0]
    assert "src.ingestion.download_nba_pbp" in warning[0]


def _three_batch_times():
    return pd.DataFrame({"game_id": GID, "period": 1, "seg": [0, 1, 2], "start": [0.0, 200.0, 200.0],
                         "end": [200.0, 200.0, 720.0]})


def test_zero_segment_falls_back_to_the_lineup_after_the_changes():
    """Si con el orden del jugada a jugada no salen cinco (falta quién entra), el tramo de 0 s se queda con el
    quinteto de tras los cambios de ese instante."""
    subs = pd.DataFrame({"game_id": GID, "period": 1, "seg": [1], "team": pd.array([HOME], dtype="Int64"),
                         "sub_out": pd.array([15], dtype="Int64"), "sub_in": pd.array([None], dtype="Int64")})
    out = rotation_lineups(_rot(), _three_batch_times(), GAMES, subs)
    assert out.at[1, "home"] == frozenset({11, 12, 13, 14, 16})


def test_zero_segment_at_the_end_of_the_game_uses_the_pbp_changes():
    """Cambios en la bocina antes de unos tiros libres: tras el último instante la rotación ya no tiene a nadie en
    pista y no puede confirmar quién entra, así que el tramo de 0 s aplica los cambios del jugada a jugada."""
    times = pd.DataFrame({"game_id": GID, "period": 1, "seg": [0, 1], "start": [0.0, 720.0], "end": [720.0, 720.0]})
    rot = _rot_rows([(HOME, p, 0, 720, 0) for p in (11, 12, 13, 14, 15)]
                    + [(AWAY, p, 0, 720, 0) for p in (21, 22, 23, 24, 25)])
    subs = pd.DataFrame({"game_id": GID, "period": 1, "seg": [1, 1], "team": pd.array([HOME, HOME], dtype="Int64"),
                         "sub_out": pd.array([15, None], dtype="Int64"), "sub_in": pd.array([None, 16], dtype="Int64")})
    out = rotation_lineups(rot, times, GAMES, subs)
    assert out["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16})]
    assert out["away"].eq(frozenset({21, 22, 23, 24, 25})).all()


def _subs(period, seg, out, inn):
    return pd.DataFrame({"game_id": GID, "period": period, "seg": seg,
                         "team": pd.array([HOME] * len(seg), dtype="Int64"),
                         "sub_out": pd.array(out, dtype="Int64"), "sub_in": pd.array(inn, dtype="Int64")})


@pytest.mark.parametrize("zero_spell", [True, False])
def test_zero_segment_keeps_who_comes_in_and_goes_out_in_the_same_instant(zero_spell):
    """Cambio de ida y vuelta con el reloj parado (Codex y Antigravity, ronda 9: Marc Gasol en `0041900216`): 15 por
    16, una jugada (la pérdida de 16) y 16 por 15. El tramo de 0 s es de 16, con o sin su rato de 0 s en la rotación:
    los cambios del jugada a jugada llevan del quinteto oficial de antes al de después."""
    rot = _rot_rows([(HOME, p, 0, 720, 0) for p in (11, 12, 13, 14)] + [(HOME, 15, 0, 200, 0), (HOME, 15, 200, 720, 0)]
                    + ([(HOME, 16, 200, 200, 0)] if zero_spell else []) + [(AWAY, p, 0, 720, 0) for p in range(21, 26)])
    out = rotation_lineups(rot, _three_batch_times(), GAMES, _subs(1, [1, 1, 2, 2], [15, None, 16, None],
                                                                   [None, 16, None, 15]))
    assert out["home"].tolist() == [
        frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16}), frozenset({11, 12, 13, 14, 15})]


def test_zero_segment_when_the_player_who_left_comes_back_for_another():
    """15 sale por 16, una jugada, y 15 vuelve por 14, todo en el mismo instante (Codex y Antigravity, ronda 9:
    `0052100121`): en la rotación 15 no sale nunca. El tramo de 0 s es el de 16 con 14."""
    rot = _rot_rows([(HOME, p, 0, 720, 0) for p in (11, 12, 13, 15)] + [(HOME, 14, 0, 200, 0), (HOME, 16, 200, 720, 0)]
                    + [(AWAY, p, 0, 720, 0) for p in range(21, 26)])
    out = rotation_lineups(rot, _three_batch_times(), GAMES, _subs(1, [1, 1, 2, 2], [15, None, 14, None],
                                                                   [None, 16, None, 15]))
    assert out["home"].tolist() == [
        frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16}), frozenset({11, 12, 13, 15, 16})]


def test_zero_segment_at_the_start_of_a_period_goes_back_from_the_lineup_after():
    """El 2.º periodo empieza con un técnico y un cambio en el mismo instante (Antigravity, ronda 9: `0040800313`).
    El quinteto oficial de antes es el del final del 1.º (con 17), que no vale: se va hacia atrás desde el de después
    (con 16) deshaciendo el cambio (15 por 16)."""
    rot = _rot_rows([(HOME, p, 0, 1440, 0) for p in (11, 12, 13, 14)] + [(HOME, 17, 0, 720, 0), (HOME, 15, 720, 720, 0),
                                                                          (HOME, 16, 720, 1440, 0)]
                    + [(AWAY, p, 0, 1440, 0) for p in range(21, 26)])
    times = pd.DataFrame({"game_id": GID, "period": [1, 2, 2], "seg": [0, 0, 1], "start": [0.0, 720.0, 720.0],
                          "end": [720.0, 720.0, 1440.0]})
    out = rotation_lineups(rot, times, GAMES, _subs(2, [1, 1], [15, None], [None, 16]))
    assert out["home"].tolist() == [
        frozenset({11, 12, 13, 14, 17}), frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16})]


def test_merge_spells_joins_the_spells_of_a_player_who_goes_out_and_back_in():
    rot = _rot_rows([(HOME, 15, 0, 200, 2), (HOME, 15, 200, 720, -1), (HOME, 16, 200, 200, 3), (HOME, 16, 400, 500, 1),
                     (HOME, 17, 100, 300, 0), (HOME, 17, 300, 300, 4)])
    out = merge_spells(rot).sort_values(["person", "in_s"])
    assert out[["person", "in_s", "out_s", "pt_diff"]].values.tolist() == [
        [15, 0, 720, 1], [16, 200, 200, 3], [16, 400, 500, 1], [17, 100, 300, 4]]


def test_official_credit_counts_once_a_player_who_goes_out_and_back_in():
    """Una canasta en el instante de dos tandas de cambios; 15 sale y vuelve a entrar en él (dos ratos seguidos) y está
    en el tramo de 0 s. Sin unir sus ratos contaría en los dos a la vez, y un +/- oficial con un error (+2 en cada
    rato) se cuadraría llevando la canasta a ese tramo (Antigravity, ronda 9). Unidos, se queda donde estaba."""
    segs = pd.DataFrame({"game_id": GID, "period": 1, "seg": [0, 1, 2], "start": [0.0, 200.0, 200.0],
                         "end": [200.0, 200.0, 720.0], "home": [frozenset({11, 12, 13, 14, 15})] * 3,
                         "away": [frozenset({21, 22, 23, 24, 25})] * 3})
    rot = _rot_rows([(HOME, p, 0, 720, 2) for p in (11, 12, 13, 14)] + [(HOME, 15, 0, 200, 2), (HOME, 15, 200, 720, 2)]
                    + [(AWAY, p, 0, 720, -2) for p in range(21, 26)])
    ev = _events([_ev("fg", 200, HOME, 11, made=True, pts=2)]).assign(credit_seg=0)
    assert official_credit(ev, segs, rot, GAMES).tolist() == [0]


def test_free_throws_between_two_batches_of_the_same_instant():
    """Falta visitante; en el mismo instante, 15 por 16, primer tiro libre, 14 por 17 y segundo tiro libre. La NBA
    da los dos tiros libres al quinteto de en medio (con 14 y 16), un tramo de 0 s: ahí van, con su posesión, y el
    partido se valida (el box score dice lo mismo que la rotación)."""
    rows = [_ev("court", 1, HOME, p) for p in (11, 12, 13, 14, 15)] + [_ev("court", 1, AWAY, p) for p in range(21, 26)]
    rows += [_ev("fg", 100, HOME, 11, made=True, pts=2), _ev("foul", 200, AWAY, 21),
             _ev("sub", 200, HOME, 15, sub_out=15), _ev("sub", 200, HOME, 16, sub_in=16),
             _ev("ft", 200, HOME, 12, made=True, ft_n=1, ft_of=2, pts=1),
             _ev("sub", 200, HOME, 14, sub_out=14), _ev("sub", 200, HOME, 17, sub_in=17),
             _ev("ft", 200, HOME, 12, made=True, ft_n=2, ft_of=2, pts=1),
             _ev("fg", 400, AWAY, 22, made=True, pts=3)]
    events = _events(rows)
    people = pd.DataFrame({"game_id": pd.Series(dtype=str), "seq": pd.Series(dtype="int64"),
                           "person": pd.Series(dtype="int64")})
    games = pd.DataFrame({"game_id": [GID], "home_id": [HOME], "away_id": [AWAY], "home_pts": [4], "away_pts": [3]})
    # +/- oficial: 15 (+2, solo la canasta), 14 (+4, con los tiros libres), 16 (+2 - 3), 17 (-3)
    official = {11: 1, 12: 1, 13: 1, 14: 4, 15: 2, 16: -1, 17: -3}
    rot = _rot_rows([(HOME, p, 0, 720, official[p]) for p in (11, 12, 13)]
                    + [(HOME, p, 0, 200, official[p]) for p in (14, 15)]
                    + [(HOME, p, 200, 720, official[p]) for p in (16, 17)]
                    + [(AWAY, p, 0, 720, -1) for p in range(21, 26)])
    minutes = {11: 12, 12: 12, 13: 12, 14: 3, 15: 3, 16: 8, 17: 8}
    roster = pd.DataFrame([{"game_id": GID, "nba_person_id": p, "franchise_id": HOME, "player_name": f"Player {p}",
                            "minutes": float(minutes[p]), "plus_minus": official[p], "starter": p <= 15}
                           for p in official]
                          + [{"game_id": GID, "nba_person_id": p, "franchise_id": AWAY, "player_name": f"Player {p}",
                              "minutes": 12.0, "plus_minus": -1, "starter": True} for p in range(21, 26)])
    team_box = pd.DataFrame({"game_id": GID, "franchise_id": [HOME, AWAY], "fga": [1, 1], "orb": [0, 0],
                             "tov": [0, 0], "fta": [2, 0]})
    by_foul, _ = reconstruct(events, people, games, roster, team_box)   # sin rotación: al tramo de la falta (15: +4)
    assert by_foul["home_pts"].tolist() == [4, 0] and not by_foul["game_validated"].any()
    stints, status = reconstruct(events, people, games, roster, team_box, rot)
    assert status["status"].tolist() == ["ok"]
    assert stints["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16}),
                                       frozenset({11, 12, 13, 16, 17})]
    assert stints[["start", "end"]].values.tolist() == [[0, 200], [200, 200], [200, 720]]
    assert stints[["home_pts", "away_pts", "home_poss", "away_poss"]].values.tolist() == [
        [2, 0, 1, 0], [2, 0, 1, 0], [0, 3, 0, 1]]
    assert stints["game_validated"].all() and stints["possessions_validated"].all()


def _moved_change(change_at: float) -> pd.DataFrame:
    """La rotación de `_game` con el cambio de 15 por 16 en `change_at` en lugar de a los 200 s."""
    return _rot().assign(in_s=lambda d: d["in_s"].replace(200.0, change_at),
                         out_s=lambda d: d["out_s"].replace(200.0, change_at))


@pytest.mark.parametrize("change_at, cut", [(300.0, True), (200.5, False), (201.0, False), (201.1, True)])
def test_official_cuts_where_the_pbp_misses_a_change(change_at, cut):
    """Un cambio oficial sin ninguna tanda del jugada a jugada a 1 s o menos abre un tramo nuevo; uno a 0,5 s o a 1 s
    justo de la tanda de los 200 s es esa misma tanda (Codex, ronda 10)."""
    events = _game(False)[0]
    out = official_cuts(events, _moved_change(change_at))
    assert len(out) == len(events) + cut
    if cut:
        row = out.index[out["seq"].eq(-1)][0]
        assert out.at[row, "elapsed"] == change_at
        assert out.at[row - 1, "elapsed"] < change_at < out.at[row + 1, "elapsed"]
        assert out["seg"].max() == 2 and out.at[row + 1, "seg"] == 2


def test_official_cut_goes_after_the_plays_of_its_instant():
    """Con una falta, una canasta y su tiro libre adicional en el instante del corte, el corte va detrás de las tres:
    no cambia el marcador ni suma puntos ni posesiones (Codex, ronda 10)."""
    fmt = {"v3": True, "paired": True}
    events = _game(False)[0]
    at_300 = _events([_ev("court", 1, HOME, 11, **fmt), _ev("foul", 300, AWAY, 21, **fmt),
                      _ev("fg", 300, HOME, 11, made=True, pts=2, **fmt),
                      _ev("ft", 300, HOME, 11, made=True, ft_n=1, ft_of=1, pts=1, **fmt)]).iloc[1:]
    at_300[["home_score", "away_score"]] += [4, 0]                     # el marcador del partido a los 300 s
    rest = events[events["elapsed"].gt(300)]
    events = pd.concat([events[events["elapsed"].le(300)], at_300, rest], ignore_index=True)
    events["seq"] = range(1, len(events) + 1)
    events["poss_end"] = pd.array([pd.NA] * len(events), dtype="Int64")
    events.loc[events["kind"].eq("ft") & events["elapsed"].eq(300), "poss_end"] = HOME   # el adicional la cierra
    out = official_cuts(events, _moved_change(300.0))
    row = out.index[out["seq"].eq(-1)][0]
    assert out.loc[row - 3:row - 1, "kind"].tolist() == ["foul", "fg", "ft"] and out.at[row + 1, "elapsed"] == 400
    assert (out.at[row, "home_score"], out.at[row, "away_score"]) == (7, 0)
    assert play_points(out).loc[row].tolist() == [0, 0] and pd.isna(out.at[row, "poss_end"])
    assert pd.isna(out.at[row, "team"]) and pd.isna(out.at[row, "person"]) and not out.at[row, "court"]


def test_official_cuts_never_copy_another_game_or_cut_before_the_first_play():
    """Dos partidos seguidos; el segundo empieza a los 100 s (sin filas antes): un cambio oficial a los 50 s no se
    corta (no hay nada que separar) y uno a los 300 s copia el marcador del segundo partido, no el final del primero
    (Codex y Antigravity, ronda 10)."""
    first = _game(False)[0]
    second = first[first["elapsed"].ge(100)].assign(game_id="0021400002")
    events = pd.concat([first, second], ignore_index=True)
    changes = _rot_rows([(HOME, 15, 0, 50, 0), (HOME, 16, 50, 300, 0), (HOME, 17, 300, 720, 0)])
    rot = pd.concat([_rot(), changes.assign(game_id="0021400002")], ignore_index=True)
    out = official_cuts(events, rot)
    cuts = out[out["seq"].eq(-1)]
    assert cuts["elapsed"].tolist() == [300.0] and cuts["game_id"].tolist() == ["0021400002"]
    assert (cuts["home_score"].iloc[0], cuts["away_score"].iloc[0]) == (4, 0)    # el primero acabó 4-3
    assert play_points(out).groupby(out["game_id"]).sum().values.tolist() == [[4, 3], [4, 3]]


def test_rotation_cuts_a_stint_at_an_official_change_missing_in_the_pbp():
    """En el jugada a jugada falta un cambio (13 por 17 a los 300 s; en 2022-23, como Derrick White en `0042200116`):
    con sus cortes, 13 sigue en pista hasta el final del tramo y los minutos no cuadran, también con los quintetos de
    la rotación. Cortando además en el cambio oficial, cuadran los minutos y el +/- de todos."""
    events, people, games, roster, team_box = _game(False)
    roster = pd.concat([roster[roster["nba_person_id"].ne(13)], pd.DataFrame([
        {"game_id": GID, "nba_person_id": 13, "franchise_id": HOME, "player_name": "Player 13", "minutes": 5.0,
         "plus_minus": 4, "starter": True},
        {"game_id": GID, "nba_person_id": 17, "franchise_id": HOME, "player_name": "Player 17", "minutes": 7.0,
         "plus_minus": -3, "starter": False}])], ignore_index=True)
    rot = _rot_rows([(HOME, p, 0, 720, 1) for p in (11, 12, 14)]
                    + [(HOME, 13, 0, 300, 4), (HOME, 17, 300, 720, -3), (HOME, 15, 0, 200, 4), (HOME, 16, 200, 720, -3)]
                    + [(AWAY, p, 0, 720, -1) for p in range(21, 26)])
    stints, _ = reconstruct(events, people, games, roster, team_box)
    assert not stints["game_validated"].any()
    stints, status = reconstruct(events, people, games, roster, team_box, rot)
    assert status["status"].tolist() == ["ok"]
    assert stints["home"].tolist() == [frozenset({11, 12, 13, 14, 15}), frozenset({11, 12, 13, 14, 16}),
                                       frozenset({11, 12, 14, 16, 17})]
    assert stints[["start", "end"]].values.tolist() == [[0, 200], [200, 300], [300, 720]]
    assert stints["game_validated"].all() and stints["possessions_validated"].all()


@pytest.mark.parametrize("in_box, validated", [(True, True), (False, False)])
def test_a_player_of_the_rotation_must_be_in_the_box_score(in_box, validated):
    """Con el +/- de la rotación, un jugador en pista que no está en el box score tampoco vale."""
    events, people, games, roster, team_box = _game(False)
    stints, _ = reconstruct(events, people, games, roster, team_box)
    stints = stints.drop(columns=["game_validated", "possessions_validated"])
    stints["home"] = [h - {16} | {99} if 16 in h else h for h in stints["home"]]       # 99 en lugar de 16
    roster = roster.assign(nba_person_id=roster["nba_person_id"].replace(16, 99))
    if not in_box:
        roster = roster[roster["nba_person_id"].ne(99)]
    rot = _rot().assign(person=lambda d: d["person"].replace(16, 99))
    checks = validate_games(stints, games, roster.assign(plus_minus=0), team_box, None, rot)   # el box, a cero
    assert checks["game_validated"].tolist() == [validated]


def test_zero_second_spells_count_in_the_official_plus_minus():
    """La rotación trae a veces un rato de 0 s con +/- (aquí, +2 de 16 en el instante del cambio y -5 en el resto):
    su suma (-3) es la que vale para validar, aunque no cuenta para saber quién está en pista."""
    events, people, games, roster, team_box = _game(False)
    roster.loc[roster["nba_person_id"].eq(16), "plus_minus"] = -1            # el box score se equivoca con 16
    rot = pd.concat([_rot(pm16=-5), _rot_rows([(HOME, 16, 200, 200, 2)])], ignore_index=True)
    stints, _ = reconstruct(events, people, games, roster, team_box, rot)
    assert stints["home_pts"].tolist() == [4, 0]
    assert stints["game_validated"].all()


def test_official_games_are_required_in_the_postseason_and_optional_in_the_regular_season(capsys):
    games = pd.DataFrame({"game_id": ["0022500001", "0042500101", "0042500102", "0052500101"],
                          "season": 2026, "season_type": ["regular", "playoffs", "playoffs", "play_in"]})
    ids = ["0022500001", "0042500101", "0052500101"]
    rot = pd.DataFrame({"game_id": ids * 2, "team": [HOME] * 3 + [AWAY] * 3, "person": [11] * 3 + [21] * 3,
                        "in_s": 0.0, "out_s": 2880.0, "pt_diff": 0.0})
    poss = pd.DataFrame({"game_id": ids * 2, "team": [HOME] * 3 + [AWAY] * 3, "possessions": 98.0})
    other = rot.assign(game_id="0062400001")                                          # no está en `games`: fuera
    r, p = official_games(pd.concat([rot, other]), poss, games)
    assert sorted(set(r["game_id"])) == sorted(set(p["game_id"])) == ids               # también la regular (T-44)
    out = capsys.readouterr().out
    assert "AVISO: 1 partidos de playoffs y play-in" in out                                 # le falta 0042500102
    assert "temporada regular: 1 de 1 partidos" in out
    # a las posesiones de 0052500101 les falta un equipo: también avisa
    official_games(rot, poss[~(poss["game_id"].eq("0052500101") & poss["team"].eq(AWAY))], games)
    assert "AVISO: 2 partidos" in capsys.readouterr().out
    regular = rot["game_id"].eq("0022500001")
    # sin la temporada regular no falla: solo lo dice
    r, _ = official_games(rot[~regular], poss[~regular], games)
    assert sorted(set(r["game_id"])) == ids[1:] and "temporada regular: 0 de 1" in capsys.readouterr().out
    with pytest.raises(FileNotFoundError, match="download_nba_rotations"):
        official_games(rot[regular], poss[regular], games)                               # solo hay de la regular
    with pytest.raises(FileNotFoundError, match="download_nba_rotations"):
        official_games(rot, poss[regular], games)                                        # faltan las posesiones


@pytest.mark.parametrize("team_id", [HOME, OLD_CHARLOTTE])
def test_official_possessions_replace_the_box_score_estimate(team_id):
    """Con un box score que da una estimación mala, las posesiones no se validan; con las oficiales, sí (también si
    traen el ID antiguo de Charlotte)."""
    events, people, games, roster, team_box = _game(False)
    team_box = team_box.assign(fga=[10, 10])
    stints, _ = reconstruct(events, people, games, roster, team_box)
    assert not stints["possessions_validated"].any()
    official = pd.DataFrame({"game_id": GID, "team": [team_id, AWAY], "possessions": [2.0, 1.0]})
    stints, _ = reconstruct(events, people, games, roster, team_box, None, official)
    assert stints["possessions_validated"].all()


# --- Lectura de Bronze (load_season)-----------------------------------------------------------------------------------

def _pbp_row(game, n, atype, clock, person=None, team=None, sub="", descriptor=None, desc="", home=None, away=None,
             **ids):
    return {"gameId": game, "period": 1, "actionType": atype, "subType": sub, "descriptor": descriptor,
            "description": desc, "clock": clock, "actionNumber": n, "orderNumber": n if game.startswith("00223") else None,
            "actionId": n, "teamId": team, "personId": person, "scoreHome": home, "scoreAway": away,
            "playerteamId": ids.pop("playerteam", None),
            "shotResult": ids.pop("shot", None), **{c: ids.get(c) for c in (
                "assistPersonId", "blockPersonId", "foulDrawnPersonId", "jumpBallWonPersonId", "jumpBallLostPersonId",
                "subsInPersonId")}}


def test_cut_games_come_from_the_nba(tmp_path, monkeypatch):
    """T-47: un partido cortado en Eoin, u otro que no tiene, sale entero del jugada a jugada de stats.nba.com
    (`download_nba_pbp`), sin mezclar jugadas de los dos; los demás no cambian, y sin la descarga queda lo de Eoin."""
    import duckdb

    from src.silver import lineups
    cut, missing, whole = "0041900305", "0051900111", "0041900304"
    home, away = 1610612738, 1610612748
    # en Eoin, el cortado viene en el formato moderno, y los IDs de partido, sin los ceros de delante
    eoin = [_pbp_row(cut.lstrip("0"), 5, "2pt", "PT11M00.00S", "11", str(home), shot="Made", home=2, away=0),
            _pbp_row(cut.lstrip("0"), 6, "substitution", "PT10M00.00S", "15", str(home), sub="out"),
            _pbp_row(whole.lstrip("0"), 1, "2pt", "PT11M00.00S", "21", str(away), shot="Made", home=0, away=2)]
    pd.DataFrame(eoin).astype({"orderNumber": "Int64", "scoreHome": "Int32", "scoreAway": "Int32"}
                              ).to_parquet(tmp_path / "PlayByPlay.parquet", index=False)
    nba = [{"gameId": g, "actionNumber": 10 * n, "actionId": n, "period": 1, "clock": clock, "teamId": team,
            "personId": person, "description": desc, "actionType": atype, "subType": "", "shotResult": shot,
            "scoreHome": h, "scoreAway": 0 if h else None}
           for g in (cut, missing)
           for n, (atype, clock, person, team, desc, shot, h) in enumerate([
               ("Made Shot", "PT11M00.00S", 11, home, "Theis 2' Layup (2 PTS)", "Made", 2),
               ("Substitution", "PT10M00.00S", 11, home, "SUB: Hayward FOR Theis", "", None),
               ("Rebound", "PT09M00.00S", 0, away, "HEAT Rebound", "", None)], 1)]
    wyatt = pd.DataFrame({"game_id": [cut], "eventnum": ["20"], "eventmsgtype": ["8"], "eventmsgactiontype": ["0"],
                          "player1_id": ["11"], "player2_id": ["16"], "player3_id": ["0"]})
    wyatt.to_csv(tmp_path / "play_by_play.csv", index=False)
    monkeypatch.setattr(lineups, "EOIN_PBP", tmp_path / "PlayByPlay.parquet")
    monkeypatch.setattr(lineups, "WYATT_PBP", tmp_path / "play_by_play.csv")
    monkeypatch.setattr(lineups.paths, "NBA_API_GAMES", tmp_path / "nba_api_games")
    con = duckdb.connect()
    con.execute("CREATE TABLE silver_games AS SELECT UNNEST(?) AS game_id, 2020 AS season", [[cut, missing, whole]])
    lineups.register_wyatt(con)

    before, _ = lineups.load_season(con, 2020)                           # sin la descarga
    assert before["game_id"].value_counts().to_dict() == {cut: 2, whole: 1}

    (tmp_path / "nba_api_games").mkdir()
    pd.DataFrame(nba).astype({"scoreHome": "Int64", "scoreAway": "Int64"}
                             ).to_parquet(tmp_path / "nba_api_games" / "play_by_play.parquet", index=False)
    ev, _ = lineups.load_season(con, 2020)
    assert ev["game_id"].value_counts().to_dict() == {cut: 3, missing: 3, whole: 1}
    same = [df[df["game_id"].eq(whole)].drop(columns="sub_in_name").reset_index(drop=True) for df in (ev, before)]
    pd.testing.assert_frame_equal(*same, check_dtype=False)              # (`sub_in_name`, nula en los dos)
    e = ev[ev["game_id"].eq(cut)].set_index("seq")
    assert e["kind"].tolist() == ["fg", "sub", "reb"] and not e["v3"].any()
    assert e.loc[1, "made"] and e["home_score"].tolist() == [2, 2, 2] and e["value"].tolist() == [2, 0, 0]
    # quien entra, por el número de jugada de Wyatt y por la descripción, como en el resto del formato antiguo
    assert (e.loc[2, "sub_out"], e.loc[2, "sub_in"], e.loc[2, "sub_in_name"]) == (11, 16, "Hayward")
    assert pd.isna(e.loc[3, "person"]) and e.loc[3, "team"] == away


def test_load_season_reads_the_three_formats(tmp_path, monkeypatch):
    import duckdb

    from src.silver import lineups
    old, new, hybrid = "0029700001", "0022300001", "0021900001"
    t_home, t_away = "1610612737", "1610612738"
    rows = [
        # formato antiguo: el cambio solo trae a quien sale; quien entra y el asistente, de Wyatt
        _pbp_row(old, 1, "Made Shot", "PT11M00.00S", "11", t_home, desc="Smith 2' Layup (2 PTS)", home=2, away=0),
        _pbp_row(old, 2, "Foul", "PT10M00.00S", "21", t_away, sub="Personal", desc="Doe P.FOUL (P1.T1)", home=0, away=0),
        _pbp_row(old, 3, "Substitution", "PT10M00.00S", "15", t_home, desc="SUB: Smith FOR Jones", home=0, away=0),
        _pbp_row(old, 4, "Free Throw", "PT10M00.00S", "12", t_home, sub="Free Throw 1 of 2",
                 desc="Lee Free Throw 1 of 2 (1 PTS)", home=3, away=0),
        _pbp_row(old, 5, "Free Throw", "PT10M00.00S", "12", t_home, sub="Free Throw 2 of 2",
                 desc="MISS Lee Free Throw 2 of 2", home=0, away=0),
        _pbp_row(old, 6, "Foul", "PT09M00.00S", "21", t_away, sub="Technical", desc="Doe T.FOUL", home=0, away=0),
        _pbp_row(old, 7, "Free Throw", "PT09M00.00S", "12", t_home, sub="Free Throw Technical",
                 desc="Lee Free Throw Technical (2 PTS)", home=4, away=0),
        _pbp_row(old, 8, "Foul", "PT08M00.00S", "22", t_away, sub="Defense 3 Second", desc="T.Foul (Def. 3 Sec)"),
        _pbp_row(old, 9, "Turnover", "PT07M00.00S", "22", t_away, desc="Yue No Turnover (P1.T14)"),
        # expulsión: tipo propio, con el expulsado (Codex, ronda 9)
        _pbp_row(old, 10, "Ejection", "PT06M00.00S", "21", t_away, sub="Second Technical", desc="Doe Ejection"),
        # tiro libre fallado sin "MISS" ni jugador (T-44: un centenar de partidos), y un triple
        _pbp_row(old, 11, "Free Throw", "PT05M00.00S", None, t_home, sub="Free Throw 2 of 2",
                 desc="Free Throw 2 of 2", home=0, away=0),
        _pbp_row(old, 12, "Made Shot", "PT04M00.00S", "11", t_home, desc="Smith 26' 3PT Jump Shot (5 PTS)", home=7,
                 away=0),
        _pbp_row(old, 13, "Turnover", "PT03M00.00S", "22", t_away, sub="5 Second Inbound Turnover"),
        # formato moderno: una fila por jugador que entra o sale
        _pbp_row(new, 1, "jumpball", "PT12M00.00S", "11", t_home, home=0, away=0,
                 jumpBallWonPersonId="11", jumpBallLostPersonId="21"),
        _pbp_row(new, 2, "substitution", "PT11M00.00S", "15", t_home, sub="out", home=0, away=0),
        _pbp_row(new, 3, "substitution", "PT11M00.00S", "16", t_home, sub="in", home=0, away=0),
        _pbp_row(new, 4, "2pt", "PT10M00.00S", "16", t_home, shot="Made", home=2, away=0, assistPersonId="12"),
        _pbp_row(new, 5, "freethrow", "PT09M00.00S", "16", t_home, sub="1 of 1", descriptor="flagrant",
                 shot="Made", home=3, away=0),
        _pbp_row(new, 6, "foul", "PT08M00.00S", "21", t_away, sub="technical", descriptor="defensive-3-second",
                 home=3, away=0),
        # marcador atrasado en una fila que no es de anotación: no cuenta (Antigravity)
        _pbp_row(new, 7, "stoppage", "PT07M00.00S", home=1, away=0),
        # desde 2024-25: jugada de equipo sin `teamId`, con el equipo en `playerteamId` (Codex y Antigravity)
        _pbp_row(new, 8, "turnover", "PT06M00.00S", "0", None, sub="shot clock", home=3, away=0, playerteam=t_away),
        # desde 2025-26: tiro desesperado sobre la bocina
        _pbp_row(new, 9, "heave", "PT00M00.50S", "21", t_away, home=3, away=0),
        # falta lejos del balón con dos tiros libres: falta normal en bonus, no conserva la posesión (ronda 2)
        _pbp_row(new, 10, "freethrow", "PT00M00.40S", "16", t_home, sub="1 of 2", descriptor="away-from-play",
                 shot="Missed", home=3, away=0),
        # ... y con un tiro libre, sí la conserva (Antigravity, ronda 3)
        _pbp_row(new, 11, "freethrow", "PT00M00.30S", "16", t_home, sub="1 of 1", descriptor="away-from-play",
                 shot="Missed", home=3, away=0),
        # tiros libres normales sin numerar ("Free Throw shot", ronda 3: 0022000711): tanda de dos por su orden
        _pbp_row(new, 12, "freethrow", "PT00M00.20S", "16", t_home, sub="shot", shot="Missed", home=3, away=0),
        _pbp_row(new, 13, "freethrow", "PT00M00.20S", "16", t_home, sub="shot", shot="Missed", home=3, away=0),
        # expulsión en el formato moderno (Codex, ronda 10)
        _pbp_row(new, 14, "ejection", "PT00M00.10S", "21", t_away, sub="other", desc="Doe Ejection", home=3, away=0),
        # el valor de un triple sale del tipo de jugada, aunque el marcador de origen diga otra cosa (T-44)
        _pbp_row(new, 15, "3pt", "PT00M00.05S", "16", t_home, shot="Made", home=9, away=0),
        # cinco segundos al sacar (Codex, PR #20)
        _pbp_row(new, 16, "turnover", "PT00M00.05S", "0", t_away, sub="5-second-violation"),
        # principios de 2019-20: formato moderno con una sola fila por cambio
        _pbp_row(hybrid, 1, "substitution", "PT11M00.00S", "15", t_home, sub="out",
                 desc="[ATL] substitution O'Neale replaced by Ingles", subsInPersonId="16"),
        _pbp_row(hybrid, 2, "ejection", "PT10M00.00S", "16", t_home, sub="other", desc="Ejection Ingles"),
    ]
    pbp = pd.DataFrame(rows).astype({"period": "int32", "actionNumber": "int32", "orderNumber": "Int64",
                                     "actionId": "int64", "scoreHome": "Int32", "scoreAway": "Int32"})
    pbp_path = tmp_path / "PlayByPlay.parquet"
    pbp.to_parquet(pbp_path, index=False)
    wyatt = pd.DataFrame({"game_id": ["0029700001"] * 2, "eventnum": ["1", "3"], "eventmsgtype": ["1", "8"],
                          "eventmsgactiontype": ["5", "0"], "player1_id": ["11", "15"], "player2_id": ["13", "16"],
                          "player3_id": ["0", "0"]})
    wyatt_path = tmp_path / "play_by_play.csv"
    wyatt.to_csv(wyatt_path, index=False)
    monkeypatch.setattr(lineups, "EOIN_PBP", pbp_path)
    monkeypatch.setattr(lineups, "WYATT_PBP", wyatt_path)
    monkeypatch.setattr(lineups.paths, "NBA_API_GAMES", tmp_path)

    con = duckdb.connect()
    con.execute("CREATE TABLE silver_games AS SELECT * FROM (VALUES (?, 1998), (?, 2024), (?, 2020)) t(game_id, season)",
                [old, new, hybrid])
    lineups.register_wyatt(con)
    ev = {}
    for season in (1998, 2024, 2020):
        events, people = lineups.load_season(con, season)
        ev[season] = (events.set_index("seq"), people)

    o, o_people = ev[1998]
    assert o["kind"].tolist() == ["fg", "foul", "sub", "ft", "ft", "foul", "ft", "foul", "tov", "ejection",
                                  "ft", "fg", "tov"]
    assert not o["paired"].any() and not o["v3"].any()
    assert (o.loc[3, "sub_out"], o.loc[3, "sub_in"], o.loc[3, "sub_in_name"]) == (15, 16, "Smith")
    assert o.loc[[4, 5, 7, 11, 12], "made"].tolist() == [True, False, True, False, True]
    assert o.loc[[4, 5, 7], "ft_type"].tolist() == ["normal", "normal", "technical"]
    assert o.loc[[2, 6, 8], "tech_foul"].tolist() == [False, True, True]
    assert o.loc[[2, 6, 8], "court"].tolist() == [True, False, True]     # la técnica no prueba estar en pista
    assert o["home_score"].tolist() == [2, 2, 2, 3, 3, 3, 4, 4, 4, 4, 4, 7, 7]    # las filas sin marcador lo arrastran
    assert o["value"].tolist() == [2, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 3, 0]
    assert o.index[o["inbound_tov"]].tolist() == [13]                   # no la de la fila 9, sin tipo
    assert o.loc[10, "person"] == 21 and not o.loc[10, "court"]
    assert o.loc[1, "elapsed"] == 60 and o.loc[9, "elapsed"] == 300
    assert {13} <= set(o_people["person"])                                # asistente, de Wyatt

    n, n_people = ev[2024]
    assert n["paired"].all() and n["v3"].all()
    assert (n.loc[2, "sub_out"], n.loc[3, "sub_in"]) == (15, 16) and pd.isna(n.loc[2, "sub_in"])
    assert n.loc[5, "ft_type"] == "retain" and n.loc[6, "tech_foul"] and n.loc[6, "court"]
    assert {12, 21} <= set(n_people["person"])
    assert n["home_score"].tolist() == [0, 0, 0, 2, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 9, 9]
    assert n.index[n["inbound_tov"]].tolist() == [16]                   # no la de posesión de la fila 8
    # valor de cada jugada anotada: 2, un tiro libre y un triple; los fallos (también `heave`) no valen nada
    assert n["value"].tolist() == [0, 0, 0, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0]
    assert n.loc[14, "kind"] == "ejection" and n.loc[14, "person"] == 21 and not n.loc[14, "court"]
    assert n.loc[[10, 11, 12, 13], "ft_type"].tolist() == ["normal", "retain", "normal", "normal"]
    assert n.loc[[12, 13], "ft_n"].tolist() == [1, 2] and n.loc[[12, 13], "ft_of"].tolist() == [2, 2]
    assert n.loc[8, "kind"] == "tov" and n.loc[8, "team"] == int(t_away) and pd.isna(n.loc[8, "person"])
    assert n.loc[9, "kind"] == "fg" and not n.loc[9, "made"]
    assert o.loc[2, "foul_sub"] == "Personal" and pd.isna(o.loc[1, "foul_sub"])

    h, _ = ev[2020]
    assert h["v3"].all() and not h["paired"].any()
    assert (h.loc[1, "sub_out"], h.loc[1, "sub_in"], h.loc[1, "sub_in_name"]) == (15, 16, "Ingles")
    assert h.loc[2, "kind"] == "ejection" and h.loc[2, "person"] == 16
