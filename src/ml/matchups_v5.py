"""Cruces de v5 al corte para evaluar series y cuadros sin sustituir el simulador publicado."""

from dataclasses import dataclass, replace

import numpy as np
from scipy.special import expit, logit

from src.ml.game_model import FEATURES
from src.ml.game_model_v5 import INDEX, Fit, Forecast
from src.ml.game_v5_features import EXTRA, PLAYER, GameContext
from src.ml.matchups import Matchup
from src.ml.playoff_rosters import PlayoffCut, PlayoffHistory


@dataclass(frozen=True)
class MatchupV5:
    base: Matchup
    fit: Fit
    extra: np.ndarray
    previous: np.ndarray

    @property
    def season(self):
        return self.base.season

    @property
    def date(self):
        return self.base.date

    @property
    def teams(self):
        return self.base.teams

    @property
    def rebound(self):
        return self.fit.slope * self.fit.weights[INDEX["zigzag"]]

    @property
    def simulated_rebound(self):
        # La pendiente del partido real se aprendió con Elo y margen actualizados.
        # Solo la réplica de v5 la arrastra cuando ambos quedan congelados.
        return self.rebound if self.fit.original else 0.0

    def without_previous(self):
        return replace(self, previous=np.zeros_like(self.previous))

    def logits(self, phase="playoffs", *, rest=True, scheduled=None):
        if phase not in ("regular", "play_in", "playoffs"):
            raise ValueError(phase)
        w = self.fit.phase_weights(phase)
        pair = self.base.strength(w[:len(FEATURES)], phase, rest, scheduled)
        # Sin dos listas observadas se anula la diferencia completa entre jugadores.
        for i, name in enumerate(EXTRA):
            column = self.extra[:, i]
            pair += np.nan_to_num(column[:, None] - column[None, :]) * w[INDEX[name]]
        strength = self.fit.slope * pair
        if phase == "playoffs":
            strength += self.previous * self.rebound
        if self.base.neutral:
            return strength
        delta = self.fit.playoff_delta if phase == "playoffs" else self.fit.regular_delta
        venue = logit(self.base.home_rate)
        return strength + (self.fit.slope * venue if self.fit.original else venue) + delta

    def probability(self, home, away, phase="playoffs"):
        if home == away:
            raise ValueError("El cruce requiere dos equipos distintos.")
        return float(expit(self.logits(phase)[self.teams.index(home), self.teams.index(away)]))


@dataclass
class HistoryV5:
    history: PlayoffHistory
    context: GameContext
    prediction: Forecast

    def at(self, year, day):
        base = self.history.at(year, day)
        fit = self.prediction.fits[year]
        values, previous = self.context.seasons[year].before(base.current.date)
        future = values.copy()
        for team, signals in self.context.expected.get((year, base.current.date), {}).items():
            future[base.current.teams.index(team), -len(PLAYER):] = signals
        # Solo el próximo partido hereda el resultado real.
        return PlayoffCut(
            MatchupV5(base.current, fit, values, previous),
            MatchupV5(base.expected, fit, future, np.zeros_like(previous)),
        )
