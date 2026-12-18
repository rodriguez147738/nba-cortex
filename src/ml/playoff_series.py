"""Formatos, probabilidades y simulación de una eliminatoria al mejor de 3, 5 o 7."""

import csv
from dataclasses import dataclass
from functools import cache

import numpy as np
from scipy.special import expit, logit

from src.common import paths
from src.ml.playoff_rosters import PlayoffCut

N_SIMS = 10_000


@cache
def _patterns():
    patterns = {}
    with (paths.REFERENCE_DIR / "playoff_venues.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            key = int(row["season"]), int(row["depth_from_finals"])
            patterns.setdefault(key, {})[row["branch_team"]] = tuple(v == "L" for v in row["pattern"])
    return patterns


def venues(season: int, depth: int, *, teams=(), bye_1948=False) -> tuple[bool, ...]:
    """Secuencia completa del cuadro, sin consultar qué encuentros llegaron a disputarse."""
    rules = _patterns().get((season, depth))
    if rules is None:
        if season > 2026:
            return standard_venues(season, depth)
        raise ValueError(f"Falta el patrón para {season}, profundidad {depth}")
    if bye_1948 and season == 1948 and depth == 1:
        return rules["STB"]
    return next((rules[t] for t in teams if t in rules), rules[""])


def standard_venues(season: int, depth: int, *, bye_1948=False) -> tuple[bool, ...]:
    """Supuesto de v1 para medir el efecto de las sedes históricas."""
    if depth == 3:
        length = 3 if season < 1984 else 5 if season < 2003 else 7
    elif depth == 2:
        length = 3 if season < 1961 else 5 if season < 1968 else 7
    elif depth == 1 and season <= 1957 and not bye_1948:
        length = 3 if season <= 1950 or season == 1954 else 5
    else:
        length = 7
    if depth == 0 and 1985 <= season <= 2013:
        return (True, True, False, False, False, True, True)
    if length == 3:
        return (True, False, True)
    return (True, True, False, False, True, False, True)[:length]


def _conditional(p, previous_win, rebound):
    """La primera probabilidad ya incorpora el resultado real anterior al corte."""
    if not rebound or previous_win is None:
        return p
    return expit(logit(p) + np.where(previous_win, -rebound, rebound))


def lengths(probabilities, *, rebound=0.0):
    """Distribución exacta del número de partidos desde J1, por longitud creciente."""
    target = len(probabilities) // 2 + 1
    mass = np.zeros(target)
    states = {(0, 0, None): 1.0}
    for p in probabilities:
        following = {}
        for (i, j, prev), weight in states.items():
            q = _conditional(p, prev, rebound)
            for a, b, won, part in ((i + 1, j, True, q), (i, j + 1, False, 1 - q)):
                if max(a, b) == target:
                    mass[a + b - target] += part * weight
                else:
                    key = (a, b, won)
                    following[key] = following.get(key, 0) + part * weight
        states = following
    return mass


def exact(probabilities, wins=0, losses=0, *, rebound=0.0) -> float:
    """Recursión por marcador y resultado anterior dentro de la misma serie."""
    target = len(probabilities) // 2 + 1

    @cache
    def solve(i, j, previous_win):
        if i == target or j == target:
            return float(i == target)
        p = _conditional(probabilities[i + j], previous_win, rebound)
        return p * solve(i + 1, j, True) + (1 - p) * solve(i, j + 1, False)

    return float(solve(wins, losses, None))


def draw_series(probabilities, rng, wins=0, losses=0, n_sims=N_SIMS, *, rebound=0.0):
    """Una columna por simulación. Cada partido solo cuenta en series abiertas."""
    target = len(probabilities) // 2 + 1
    a = np.full(n_sims, wins, dtype=np.int8)
    b = np.full(n_sims, losses, dtype=np.int8)
    won = None
    for p in probabilities[wins + losses:]:
        active = (a < target) & (b < target)
        won = rng.random(n_sims) < _conditional(p, won, rebound)
        a += active & won
        b += active & ~won
    return a == target


@dataclass(frozen=True)
class SeriesForecast:
    home: str
    away: str
    wins: int
    losses: int
    probabilities: tuple[float, ...]
    rebound: float = 0.0

    @property
    def closed_form(self):
        return exact(self.probabilities, self.wins, self.losses, rebound=self.rebound)

    def simulate(self, rng):
        return draw_series(self.probabilities, rng, self.wins, self.losses, rebound=self.rebound).mean()


def game_probabilities(schedule, home, away, first, later, played, next_at_home=None):
    """Probabilidades del equipo que abrió la serie, con sedes por formato y próximo partido conocido."""
    result = []
    for i, host in enumerate(schedule):
        matrix = later
        if i == played:
            matrix = first
            if next_at_home is not None:
                host = next_at_home
        result.append(matrix[home, away] if host else 1 - matrix[away, home])
    return tuple(result)


def forecast(
    cut: PlayoffCut, home: str, away: str, depth: int, wins=0, losses=0, *,
    bye_1948=False, freeze_rest=False, next_at_home=None, legacy=False,
):
    """Corte al inicio o con marcador conocido, desde la perspectiva del local de J1."""
    state = cut.current
    schedule = (standard_venues(state.season, depth, bye_1948=bye_1948) if legacy else
                venues(state.season, depth, teams=(home, away), bye_1948=bye_1948))
    if min(wins, losses) < 0 or max(wins, losses) > len(schedule) // 2:
        raise ValueError("El marcador debe corresponder a una serie abierta.")
    a, b = state.teams.index(home), state.teams.index(away)
    first = expit(state.logits())
    later_state = state.without_previous() if legacy or freeze_rest else cut.expected
    later = expit(later_state.logits(rest=freeze_rest))
    probabilities = game_probabilities(schedule, a, b, first, later, wins + losses, next_at_home)
    return SeriesForecast(home, away, wins, losses, probabilities, state.simulated_rebound)
