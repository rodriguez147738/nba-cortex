"""Formatos, probabilidades y simulación de una eliminatoria al mejor de 3, 5 o 7."""

from dataclasses import dataclass

import numpy as np
from scipy.special import expit

from src.ml.matchups import Matchup

N_SIMS = 10_000


def venues(season: int, depth: int, *, bye_1948: bool = False) -> tuple[bool, ...]:
    """True si juega en casa quien abre la serie. La profundidad se cuenta desde la Final."""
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


def exact(probabilities, wins=0, losses=0) -> float:
    """Probabilidad de ganar la serie por recursión hacia atrás, sin muestreo."""
    target = len(probabilities) // 2 + 1
    table = np.zeros((target + 1, target + 1))
    table[target] = 1
    for i in reversed(range(wins, target)):
        for j in reversed(range(losses, target)):
            p = probabilities[i + j]
            table[i, j] = p * table[i + 1, j] + (1 - p) * table[i, j + 1]
    return float(table[wins, losses])


def draw_series(probabilities, rng, wins=0, losses=0, n_sims=N_SIMS):
    """Una columna por simulación. Cada partido solo cuenta en series abiertas."""
    target = len(probabilities) // 2 + 1
    a = np.full(n_sims, wins, dtype=np.int8)
    b = np.full(n_sims, losses, dtype=np.int8)
    for p in probabilities[wins + losses:]:
        active = (a < target) & (b < target)
        won = rng.random(n_sims) < p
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

    @property
    def closed_form(self):
        return exact(self.probabilities, self.wins, self.losses)

    def simulate(self, rng):
        return draw_series(self.probabilities, rng, self.wins, self.losses).mean()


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
    state: Matchup, home: str, away: str, depth: int, wins=0, losses=0, *,
    bye_1948=False, freeze_rest=False, next_at_home=None,
):
    """Corte al inicio o con marcador conocido, desde la perspectiva del local de J1."""
    schedule = venues(state.season, depth, bye_1948=bye_1948)
    if min(wins, losses) < 0 or max(wins, losses) > len(schedule) // 2:
        raise ValueError("El marcador debe corresponder a una serie abierta.")
    a, b = state.teams.index(home), state.teams.index(away)
    first = expit(state.logits())
    later = first if freeze_rest else expit(state.logits(rest=False))
    probabilities = game_probabilities(schedule, a, b, first, later, wins + losses, next_at_home)
    return SeriesForecast(home, away, wins, losses, probabilities)
