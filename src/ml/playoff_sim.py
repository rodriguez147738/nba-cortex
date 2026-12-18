"""Simulación F1. Regenerar odds.parquet con `python -m src.ml.playoff_sim`."""

from dataclasses import dataclass
from itertools import permutations
from pathlib import Path
from tempfile import NamedTemporaryFile

import duckdb
import numpy as np
import pandas as pd
from scipy.special import expit

from src.common import paths
from src.ml.game_model import SEED
from src.ml.playoff_rosters import PlayoffCut, PlayoffHistory
from src.ml.playoff_series import N_SIMS, draw_series, forecast, game_probabilities, standard_venues, venues
from src.ml.schemas import PLAYOFF_ODDS, SIM_VERSION

OUTPUT = paths.DATA_DIR / "ml" / "playoff_sim" / "odds.parquet"


@dataclass(frozen=True)
class Game:
    day: np.datetime64
    game_id: str
    home: str
    away: str
    winner: str


@dataclass(frozen=True)
class Series:
    depth: int
    games: tuple[Game, ...]

    @property
    def first(self):
        return self.games[0]

    def score(self, date):
        played = [g for g in self.games if g.day < date]
        wins = sum(g.winner == self.first.home for g in played)
        return wins, len(played) - wins

    @property
    def bye_1948(self):
        return self.depth == 1 and {self.first.home, self.first.away} == {"STB", "PHW"}


def load_draws(con):
    """El cuadro solo aporta la ronda y las parejas. El marcador se consulta al llegar al corte."""
    rows = con.execute("""
        SELECT g.season, s.depth_from_finals, g.game_date::DATE, g.game_id,
               g.home_team_abbr, g.away_team_abbr, g.home_win
        FROM fact_game g JOIN fact_playoff_series s USING (season, series_id)
        JOIN dim_season d USING (season)
        WHERE g.season_type = 'playoffs' AND d.season_complete AND g.season > 1947
        ORDER BY g.season, g.game_date, g.game_id
    """).fetchall()
    draws = {}
    for year, depth, day, game_id, home, away, won in rows:
        key = (depth, *sorted((home, away)))
        game = Game(np.datetime64(day), game_id, home, away, home if won else away)
        draws.setdefault(year, {}).setdefault(key, []).append(game)
    return {year: [Series(key[0], tuple(games)) for key, games in draw.items()] for year, draw in draws.items()}


def series_at(history, year, series, from_game_id=None, *, freeze_rest=False, legacy=False):
    """start en J1 o from_game antes del partido solicitado, con las victorias previas fijadas."""
    game = series.first
    if from_game_id is not None:
        game = next((g for g in series.games if g.game_id == from_game_id), None)
        if game is None:
            raise ValueError("El partido no pertenece a la serie.")
    cut = history.at(year, game.day)
    return forecast(cut, series.first.home, series.first.away, series.depth, *series.score(game.day),
                    bye_1948=series.bye_1948, freeze_rest=freeze_rest, legacy=legacy,
                    next_at_home=game.home == series.first.home)


@dataclass(frozen=True)
class Slot:
    series: Series
    left: tuple[str, ...]
    right: tuple[str, ...]

    @property
    def teams(self):
        return tuple(sorted(self.left + self.right))


def bracket(series):
    """Sustituye a cada clasificado real por TODAS las hojas de su rama, incluidas las exenciones."""
    branches = {}
    slots = []
    for tie in sorted(series, key=lambda s: -s.depth):
        children = [branches.get(team, (team,)) for team in (tie.first.home, tie.first.away)]
        slot = Slot(tie, *sorted(children))
        slots.append(slot)
        for team in slot.teams:
            branches[team] = slot.teams
    # El orden de muestreo tampoco depende de qué equipo real pasó de ronda.
    return sorted(slots, key=lambda s: (-s.series.depth, s.teams))


def _priority(games, teams, date):
    """Orden para localías hipotéticas. Usa el balance acumulado de liga hasta el corte."""
    regular = games.loc[games.season_type.eq("regular") & games.game_date.lt(pd.Timestamp(date))]
    home = regular.groupby("home_team_abbr").home_win.agg(["sum", "size"])
    away = regular.groupby("away_team_abbr").home_win.agg(["sum", "size"])
    pct = (home["sum"] + away["size"] - away["sum"]) / (home["size"] + away["size"])
    return pct.reindex(teams).fillna(0).rank(ascending=False, method="first").to_numpy()


def _groups(series):
    """Dos grupos de tres en 1954. La liguilla clasificó a los dos primeros de cada grupo."""
    groups = {}
    for tie in series:
        pair = {tie.first.home, tie.first.away}
        group = next((key for key in groups if key & pair), frozenset())
        groups[group | pair] = groups.pop(group, []) + list(tie.games)
    return groups


def _round_robin(group, games, state, priority, rng):
    ids = [state.teams.index(team) for team in sorted(group)]
    results = np.zeros((3, N_SIMS), dtype=int)
    played = {(g.home, g.away): g for g in games if g.day < state.date}
    p = expit(state.without_previous().logits(rest=False))
    for a, b in permutations(range(3), 2):
        home, away = state.teams[ids[a]], state.teams[ids[b]]
        game = played.get((home, away))
        if game is None:
            # La vuelta ROC–MNL no consta en Gold. Se simula si aún puede decidir algo.
            won = rng.random(N_SIMS) < p[ids[a], ids[b]]
        else:
            won = int(game.winner == home)
        results[a] += won
        results[b] += 1 - won
    ranking = np.argsort(priority[ids, None] - results * len(priority), axis=0)
    return np.asarray(ids)[ranking[:2]]


def _play(slot, left, right, state, priority, first, later, rng, *, known, legacy, engine=None):
    """Juega todas las parejas posibles de esta rama a la vez."""
    tie = slot.series
    schedule = (standard_venues(state.season, tie.depth, bye_1948=tie.bye_1948) if legacy else
                venues(state.season, tie.depth, teams=slot.teams, bye_1948=tie.bye_1948))
    target = len(schedule) // 2 + 1
    wins, losses = tie.score(state.date)
    if max(wins, losses) >= target:
        team = tie.first.home if wins > losses else tie.first.away
        return np.full(N_SIMS, state.teams.index(team)), True

    # Solo usar el calendario de un cruce ya determinado al corte.
    if known:
        home = state.teams.index(tie.first.home)
        away = state.teams.index(tie.first.away)
        if {int(left[0]), int(right[0])} != {home, away}:
            raise ValueError(f"El cuadro no coincide con los clasificados en {tie.first.game_id}")
        next_game = tie.games[wins + losses]
        at_home = next_game.home == tie.first.home
        initial = first
        if next_game.day > state.date:
            # Solo el descanso cambia entre el corte y el próximo partido programado.
            initial = expit(state.logits(scheduled=next_game.day))
    else:
        take_left = priority[left, right] if priority.ndim == 2 else priority[left] < priority[right]
        home, away = np.where(take_left, left, right), np.where(take_left, right, left)
        at_home = schedule[0]
        initial = later
    probabilities = game_probabilities(schedule, home, away, initial, later, wins + losses, at_home)
    if engine is None:
        won = draw_series(probabilities, rng, wins, losses, rebound=state.simulated_rebound)
    else:
        scheduled = list(schedule)
        scheduled[wins + losses] = at_home
        won = engine.draw(home, away, scheduled, probabilities, rng, wins, losses).won
    return np.where(won, home, away), False


def simulate(cut: PlayoffCut, series: list[Series], priority: np.ndarray, *, legacy=False, engine=None) -> pd.DataFrame:
    """Cuadro completo con el estado del corte, único punto de entrada para ajustes futuros."""
    state = cut.current
    rng = np.random.default_rng(SEED)
    values = {}
    decided = set()
    first = expit(state.logits())
    later = expit((state.without_previous() if legacy else cut.expected).logits(rest=False))
    rounds = np.zeros((4, len(state.teams)))
    entry = {}
    knockout = series
    qualified = {}
    if state.season == 1954:
        knockout = [s for s in series if s.depth != 2]
        for group, games in _groups([s for s in series if s.depth == 2]).items():
            for team in group:
                entry[team] = 2
            top = _round_robin(group, games, state, priority, rng)
            rounds[2] += np.bincount(top.ravel(), minlength=len(state.teams)) / N_SIMS
            qualified[group] = top

    for slot in bracket(knockout):
        depth = slot.series.depth
        if qualified and depth == 1:
            known = slot.series.first.day <= state.date
            left, right = next(top for group, top in qualified.items() if slot.series.first.home in group)
        else:
            for child in (slot.left, slot.right):
                if len(child) == 1:
                    team = child[0]
                    entry[team] = depth
                    decided.add(child)
                    values[child] = np.full(N_SIMS, state.teams.index(team))
            known = slot.left in decided and slot.right in decided
            left, right = values[slot.left], values[slot.right]
        winners, finished = _play(slot, left, right, state, priority, first, later, rng,
                                  known=known, legacy=legacy, engine=engine)
        if finished:
            decided.add(slot.teams)
        values[slot.teams] = winners
        rounds[depth] += np.bincount(winners, minlength=len(state.teams)) / N_SIMS

    rows = []
    for team in sorted(entry):
        i = state.teams.index(team)
        start = entry[team]
        rows.append((team, rounds[start, i], rounds[2, i] if start == 3 else np.nan,
                     rounds[2, i] if start >= 2 else np.nan, rounds[1, i], rounds[0, i]))
    return pd.DataFrame(rows, columns=["team_abbr", "p_round1", "p_round2", "p_conf_finals", "p_finals", "p_champion"])


def odds(history, draws):
    frames = []
    years = history.matchups.evaluation.games.groupby("season")
    for year, series in draws.items():
        by_day = {}
        for tie in series:
            for game in tie.games:
                by_day.setdefault(game.day, []).append(game.game_id)
        games = years.get_group(year)
        last_regular = games.loc[games.season_type.eq("regular"), "game_date"].max().to_datetime64()
        priority_date = None
        for day in sorted(by_day):
            cut = history.at(year, day)
            regular_cutoff = min(day, last_regular + np.timedelta64(1, "D"))
            if priority_date != regular_cutoff:
                priority = _priority(games, cut.current.teams, day)
                priority_date = regular_cutoff
            table = simulate(cut, series, priority)
            if day == min(by_day):
                frames.append(table.assign(season=year, mode="start", from_game_id=None))
            # Todos los partidos del día comparten el mismo corte y las mismas simulaciones.
            for game_id in by_day[day]:
                frames.append(table.assign(season=year, mode="from_game", from_game_id=game_id))
    result = pd.concat(frames, ignore_index=True).assign(scenario_id="base", n_sims=N_SIMS, model_version=SIM_VERSION)
    return PLAYOFF_ODDS.validate(result[list(PLAYOFF_ODDS.columns)])


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        history = PlayoffHistory.load(con)
        draws = load_draws(con)
    result = odds(history, draws)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        result.to_parquet(temporary, index=False)
        temporary.replace(OUTPUT)
    finally:
        temporary.unlink(missing_ok=True)
    return result


if __name__ == "__main__":
    print(f"{len(run()):,} filas en {OUTPUT}")
