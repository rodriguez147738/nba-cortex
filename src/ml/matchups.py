"""Cruces de game-logit-v4 con el estado disponible antes de una fecha."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.special import expit, logit

from src.ml.game_context import ABSENCES, daily_strength, rotation_snapshots
from src.ml.game_model import (
    _TEAM_CONTEXT,
    BUBBLE_START,
    FEATURES,
    PREVIOUS_SEASON_WEIGHT,
    Evaluation,
    SeasonFit,
    evaluate,
    game_features,
)

DAY = np.timedelta64(1, "D")
COLUMN = {name: i for i, name in enumerate(FEATURES)}


@dataclass(frozen=True)
class Matchup:
    season: int
    date: np.datetime64
    fit: SeasonFit
    teams: tuple[str, ...]
    state: np.ndarray
    last_played: np.ndarray
    home_rate: float
    neutral: bool

    @property
    def simulated_rebound(self) -> float:
        """En v4 el resultado simulado anterior no altera la probabilidad."""
        return 0.0

    def without_previous(self):
        return self  # v4 no usa el resultado del último cruce.

    def logits(self, phase: str = "playoffs", *, rest: bool = True, scheduled=None) -> np.ndarray:
        """Matriz [local, visitante]. La semidiferencia de v4 cancela centro e intercepto."""
        if phase not in ("regular", "play_in", "playoffs"):
            raise ValueError(phase)
        scaler, regression = self.fit.model
        weights = regression.coef_[0] / scaler.scale_
        pair = self.strength(weights, phase, rest, scheduled)
        delta = self.fit.playoff_delta if phase == "playoffs" else self.fit.regular_delta
        return pair if self.neutral else pair + logit(self.home_rate) + delta

    def strength(self, weights, phase, rest, scheduled):
        """Diferencias de las nueve variables comunes en unidades originales."""
        values = self.state.copy()
        if phase != "regular":
            values[:, COLUMN["recent_margin"]] = 0
        if scheduled is not None:
            days = (scheduled - self.last_played) / DAY
            _set_rest(values, days)
        if not rest:
            for name in ("rest", "back_to_back"):
                values[:, COLUMN[name]] = 0
        # Si falta una de las listas, v4 anula la diferencia completa de rotación.
        rotation = COLUMN["rotation"]
        available = np.isfinite(values[:, rotation])
        production = np.nan_to_num(values[:, rotation]) * weights[rotation]
        values[:, rotation] = 0
        strength = values @ weights
        pair = strength[:, None] - strength[None, :]
        pair += (production[:, None] - production[None, :]) * np.logical_and.outer(available, available)
        return pair

    def probability(self, home: str, away: str, phase: str = "playoffs") -> float:
        if home == away:
            raise ValueError("El cruce requiere dos equipos distintos.")
        return float(expit(self.logits(phase)[self.teams.index(home), self.teams.index(away)]))


def _set_rest(values, days):
    rest = np.clip(np.nan_to_num(days, nan=4), 1, 4) - 1
    values[:, COLUMN["rest"]] = rest
    values[:, COLUMN["back_to_back"]] = rest == 0


class SeasonStates:
    """Acumulados al cierre de cada jornada. El índice cero representa el inicio del año."""

    def __init__(self, games, boxes, fit, previous):
        self.fit = fit
        self.season = int(games.season.iloc[0])
        self.teams = tuple(sorted(boxes.team_abbr.unique()))
        index = {name: i for i, name in enumerate(self.teams)}
        self.dates, day = np.unique(games.game_date.to_numpy("datetime64[D]"), return_inverse=True)
        shape = (len(self.dates) + 1, len(index))
        self.state = np.zeros((*shape, len(FEATURES)))
        home = games.home_team_abbr.map(index).to_numpy()
        away = games.away_team_abbr.map(index).to_numpy()
        margins = (games.home_pts - games.away_pts).to_numpy(dtype=float)
        reg = games.season_type.eq("regular").to_numpy()
        po = games.season_type.eq("playoffs").to_numpy()
        srs, recent, played = daily_strength(day, home, away, reg, margins, len(index))
        wins = np.zeros(shape)
        playoff_points = np.zeros(shape)
        playoff_count = np.zeros(shape)
        for team, sign in ((home, 1), (away, -1)):
            regular = (day[reg] + 1, team[reg])
            playoffs = (day[po] + 1, team[po])
            np.add.at(wins, regular, (games.home_win.to_numpy(dtype=float)[reg] - 0.5) * sign)
            np.add.at(playoff_count, playoffs, 1)
            np.add.at(playoff_points, playoffs, margins[po] * sign)

        def put(name, values):
            self.state[:, :, COLUMN[name]] = values

        put("srs", srs)
        put("balance", wins.cumsum(axis=0) / (played + 10))
        prior = boxes.groupby("team_abbr").prior.first().reindex(self.teams).fillna(0).to_numpy()
        put("prior", prior * 10 / (played + 10))
        put("po_margin", playoff_points.cumsum(axis=0) / (playoff_count.cumsum(axis=0) + 10))

        put("recent_margin", recent)

        dates = boxes.game_date.to_numpy("datetime64[D]")
        last = np.zeros(shape, dtype=int)
        last[np.searchsorted(self.dates, dates) + 1, boxes.team_abbr.map(index)] = np.arange(1, len(boxes) + 1)
        last = np.maximum.accumulate(last, axis=0)
        self.last = np.concatenate(([np.datetime64("NaT")], dates))[last]
        put("absences", np.r_[0, boxes.missing.to_numpy(dtype=float)][last])
        put("rotation", np.r_[np.nan, boxes.rotation.to_numpy(dtype=float)][last])

        eligible = reg & ~games.neutral.to_numpy()
        home_wins = np.bincount(day[eligible], weights=games.home_win.to_numpy(dtype=float)[eligible],
                                minlength=len(self.dates))
        counts = np.bincount(day[eligible], minlength=len(self.dates))
        self.rates = (1 + previous[0] * PREVIOUS_SEASON_WEIGHT + np.r_[0, home_wins.cumsum()]) / (
            2 + previous[1] * PREVIOUS_SEASON_WEIGHT + np.r_[0, counts.cumsum()]
        )

    def at(self, cutoff) -> Matchup:
        date = np.datetime64(pd.Timestamp(cutoff).date(), "D")
        i = self.dates.searchsorted(date, side="left")
        values = self.state[i].copy()
        days = (date - self.last[i]) / DAY
        _set_rest(values, days)
        neutral = self.season == 2020 and date >= BUBBLE_START.to_datetime64()
        return Matchup(self.season, date, self.fit, self.teams, values, self.last[i],
                       0.5 if neutral else self.rates[i], neutral)


@dataclass
class Matchups:
    evaluation: Evaluation
    seasons: dict[int, SeasonStates]

    def at(self, season: int, cutoff) -> Matchup:
        """Ajuste de esa temporada y estado de todos los equipos antes del día de corte."""
        return self.seasons[season].at(cutoff)

    @classmethod
    def load(cls, con: duckdb.DuckDBPyConnection):
        rotations = rotation_snapshots(con)
        evaluation = evaluate(game_features(con, rotations=rotations))
        boxes = con.execute(_TEAM_CONTEXT + """
            SELECT t.season, game_id, t.game_date::DATE AS game_date, franchise_id, team_abbr, last_margin AS prior,
                   IF(era >= 3, coalesce(missing, 0), 0) AS missing
            FROM fact_team_game t JOIN dim_season USING (season)
            LEFT JOIN previous USING (season, franchise_id)
            LEFT JOIN absent USING (game_id, franchise_id)
            ORDER BY t.season, game_date, game_id
        """, [ABSENCES]).df()
        boxes = boxes.merge(rotations, on=["game_id", "franchise_id"], how="left", validate="1:1")
        by_year = boxes.groupby("season")
        seasons = {}
        previous = (0, 0)
        for year, games in evaluation.games.groupby("season"):
            if year in evaluation.fits:
                seasons[year] = SeasonStates(games, by_year.get_group(year), evaluation.fits[year], previous)
            if games.season_complete.all():
                regular = games.loc[games.season_type.eq("regular") & ~games.neutral]
                previous = (regular.home_win.sum(), len(regular))
        return cls(evaluation, seasons)
