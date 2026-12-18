"""Candidato de impacto individual con reparto de minutos y ajuste temporal sobre v5.1."""

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from scipy.special import expit, logit
from threadpoolctl import threadpool_limits

from src.ml.game_context import ABSENCES
from src.ml.game_model_v5 import INDEX, _coefficients
from src.ml.matchups import COLUMN
from src.ml.matchups_v5 import HistoryV5, MatchupV5
from src.ml.player_availability import Participation, panel
from src.ml.playoff_rosters import PlayoffCut

ROSTER = ("rotation", "absences", "on_off", "star_score", "star_bpm")
QUALITY = ("bpm", "net", "score36", "ast36", "def36", "relative48")
SIGNALS = (*QUALITY, *("change_" + k for k in QUALITY), "lead")
KEY = ["team_abbr", "game_id"]


def allocate(group, role, probability):
    """240 minutos por equipo. El exceso sobre 42 por jugador disponible se redistribuye.

    Si queda un hueco incluso al agotar la plantilla observada, lo ocupa un
    suplente sin señales por encima del nivel de referencia.
    """
    cap = 42 * probability
    weight = role * probability
    minutes = np.zeros_like(weight, dtype=float)
    remaining = np.full(group.max() + 1, 240.)
    while True:
        scale = remaining / np.maximum(np.bincount(group, weight), 1e-10)
        share = weight * scale[group]
        extra = np.minimum(share, cap)
        minutes += extra
        if not (share > cap).any():
            return minutes
        remaining = np.maximum(0, remaining - np.bincount(group, extra))
        weight = np.where(share > cap, 0., weight)
        cap = np.maximum(0., cap - extra)


def impact(rows, probability):
    """Nivel de la rotación prevista y diferencia con el reparto de minutos observado."""
    group = rows.groupby(KEY, sort=False).ngroup().to_numpy()
    minutes = allocate(group, rows.role_mp.to_numpy(), probability)
    denom = rows.mp + 500
    quality = np.column_stack((
        rows.bpm, rows.net, (36 * rows.production - 10 * rows.mp) / denom,
        (36 * rows.assists - 3 * rows.mp) / denom, (36 * rows.defensive - 2 * rows.mp) / denom,
        48 * rows.relative_pm / denom,
    ))
    baseline = rows.usual.to_numpy()
    baseline = baseline * 240 / np.maximum(240, np.bincount(group, baseline)[group])
    features = np.column_stack((quality * (minutes / 48)[:, None], quality * ((minutes - baseline) / 48)[:, None]))
    values = np.column_stack([np.bincount(group, x) for x in features.T])
    lead = np.zeros(len(values))
    np.maximum.at(lead, group, rows.game_score.to_numpy() * probability)
    meta = rows.drop_duplicates(KEY).set_index(KEY)[["day_played", "next_id"]]
    meta[list(SIGNALS)] = np.column_stack((values, lead))
    return meta


def expected_rotation(rows, probability):
    """Señales originales de v5.1 con la lista probable para el resto del cuadro."""
    # El panel está ordenado por EFF e identificador. No confundir un DNP
    # táctico con una lesión, ni recuperar a quien desapareció del registro.
    active = (probability >= .5) | rows.reason.eq("coach_decision")
    eight = rows.loc[active].groupby(KEY, sort=False).head(8).copy()
    eight["weight"] = eight.value.clip(lower=0)
    eight["weighted"] = eight.net * eight.weight
    grouped = eight.groupby(KEY, sort=False)
    result = grouped.agg(rotation=("value", "sum"), star_bpm=("bpm", "max"))
    result["on_off"] = (grouped.weighted.sum() / grouped.weight.sum().replace(0, np.nan)).fillna(0)
    top = eight.sort_values("game_score", ascending=False).groupby(KEY).head(2)
    result["star_score"] = top.groupby(KEY).game_score.sum()
    result["absences"] = rows.assign(out=~active & rows.reason.isin(ABSENCES)).groupby(KEY).out.sum()
    return result


def season_inputs(rows, model):
    # Dos proyecciones de postemporada independientes de la fecha o identidad
    # de los rivales que realmente acabaron jugando.
    first = model.estimate(rows, postseason=True)
    later = model.estimate(rows, postseason=True, horizon=4)
    projected = impact(rows, first)
    future = impact(rows, later).join(expected_rotation(rows, later))
    regular = model.estimate(rows, postseason=False)
    p = np.where(rows.next_phase.eq("regular").fillna(False), regular, first)
    features = impact(rows, p)
    # Etiquetas de evaluación. Nunca entran en impact() ni en el ajuste del mismo año.
    ranked = rows.assign(p=p, known=rows.reason.isin(ABSENCES)).sort_values("game_score", ascending=False)
    stars = ranked.loc[ranked.role_mp.ge(20)].drop_duplicates(KEY).set_index(KEY)
    features = features.join(stars[["next_played", "known", "p", "streak", "game_score"]])
    return projected, future, features


def side_features(games, teams):
    by_game = teams.reset_index().dropna(subset="next_id").set_index(["team_abbr", "next_id"])
    sides = [by_game.reindex(pd.MultiIndex.from_arrays([games[f"{s}_team_abbr"], games.game_id]))
             .set_axis(games.index) for s in ("home", "away")]
    a, b = sides
    x = (a[list(SIGNALS)] - b[list(SIGNALS)]).fillna(0)
    missing = [s.next_played.eq(False) & s.game_score.ge(15) for s in sides]
    flags = pd.DataFrame({
        "prior_miss": (a.streak.gt(0) & a.game_score.ge(15)) | (b.streak.gt(0) & b.game_score.ge(15)),
        "miss": missing[0] | missing[1],
        "repeat": (missing[0] & a.streak.gt(0)) | (missing[1] & b.streak.gt(0)),
    })
    return x, flags, a.day_played.notna() & b.day_played.notna()


def fit_impact(games, x, offset, usable):
    """Regresión con el logit colectivo como offset. Se reservan tres años de arranque."""
    fits = {}
    years = games.season.to_numpy()
    with threadpool_limits(limits=1, user_api="blas"):
        for year in sorted(set(years[years >= 1997])):
            train = usable & games.season_complete & (years < year) & (years >= 1997)
            if games.season[train].nunique() < 3:
                continue
            # L2 de 100 observaciones estandarizadas, para estabilizar las
            # señales de jugadores que comparten muchos minutos.
            weights = np.exp2(-(year - 1 - years[train]) / 15) / 100
            fits[year] = _coefficients(x.loc[train].to_numpy(float), games.home_win[train].to_numpy(float),
                                       weights, offset[train])
    return fits


def collective(games, prediction):
    """Quita la rotación antigua antes de estimar el efecto de la nueva."""
    result = logit(prediction.probability)
    for year, fit in prediction.fits.items():
        if year >= 1997:
            take = games.season.eq(year)
            weights = fit.weights[[INDEX[k] for k in ROSTER]]
            result[take] -= fit.slope * (games.loc[take, list(ROSTER)].to_numpy(float) @ weights)
    return result


@dataclass(frozen=True)
class Adjusted(MatchupV5):
    """Misma fuerza colectiva y localía, con una contribución adicional por equipo."""

    contribution: np.ndarray

    def logits(self, *args, **kwargs):
        v = self.contribution
        return super().logits(*args, **kwargs) + v[:, None] - v[None, :]


def adjusted(state, frame, beta):
    weights = state.fit.weights.copy()
    weights[[INDEX[k] for k in ROSTER]] = 0
    contribution = frame[list(SIGNALS)].fillna(0).to_numpy(float) @ beta
    return Adjusted(state.base, replace(state.fit, weights=weights), state.extra, state.previous, contribution)


def rotation(state, frame):
    values = state.base.state.copy()
    extra = state.extra.copy()
    ok = frame.rotation.notna().to_numpy()
    for name in ROSTER[:2]:
        values[ok, COLUMN[name]] = frame.loc[ok, name]
    extra[ok, 2:5] = frame.loc[ok, list(ROSTER[2:])].to_numpy()
    return replace(state, base=replace(state.base, state=values), extra=extra)


@dataclass
class ImpactHistory:
    reference: HistoryV5
    panels: dict
    models: dict
    coefficients: dict
    probability: np.ndarray
    flags: pd.DataFrame
    stars: pd.DataFrame

    @classmethod
    def load(cls, con, reference):
        games = reference.context.games
        panels, models, teams, stars = {}, {}, [], []
        model = Participation()
        for year, group in games.loc[games.season.ge(1997)].groupby("season"):
            rows = panel(con, year)
            current, future, features = season_inputs(rows, model)
            teams.append(features)
            # Guardar las proyecciones de todos los equipos, incluso durante sus días libres.
            if group.season_type.eq("playoffs").any():
                models[year] = Participation({k: v.copy() for k, v in model.counts.items()})
                panels[year] = tuple(f.reset_index().set_index(["team_abbr", "day_played"])
                                     for f in (current, future))
            stars.append(features.loc[features.next_id.notna() & features.game_score.ge(15)]
                         .assign(season=year))
            if group.season_complete.all():
                model.observe(rows)
        x, flags, usable = side_features(games, pd.concat(teams))
        offset = collective(games, reference.prediction)
        fits = fit_impact(games, x, offset, usable)
        probability = reference.prediction.probability.copy()
        for year, beta in fits.items():
            mask = games.season.eq(year) & usable
            probability[mask] = expit(offset[mask] + x.loc[mask].to_numpy(float) @ beta)
        return cls(reference, panels, models, fits, probability, flags, pd.concat(stars))

    def at(self, year, day, *, individual=True):
        cut = self.reference.at(year, day)
        if year not in self.panels:
            return cut
        state = cut.current
        keys = pd.MultiIndex.from_arrays([state.teams, state.base.last_played], names=["team_abbr", "day_played"])
        current, future = (f.reindex(keys) for f in self.panels[year])
        if individual and year in self.coefficients:
            beta = self.coefficients[year]
            return PlayoffCut(adjusted(state, current, beta), adjusted(cut.expected, future, beta))
        return PlayoffCut(state, rotation(cut.expected, future))
