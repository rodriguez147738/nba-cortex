"""Comparación temporal de los candidatos de T-12b. Uso desde el notebook."""

from dataclasses import dataclass, replace

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml.game_model import MODELS, SEED
from src.ml.game_v5_report import _comparison, _losses
from src.ml.game_v5_sensitivity import sample_lists, sensitivity
from src.ml.player_availability import panel
from src.ml.playoff_rosters import PlayoffCut
from src.ml.playoff_series import N_SIMS, forecast
from src.ml.playoff_sim import _priority, simulate
from src.ml.playoff_sim_v3 import engine, home_court, load_candidate, series_paths, tournament
from src.ml.rotation_impact import SIGNALS, impact

BASE = "v5.1"
CLASSIC = "v4"
SIM = "v5.1 + sim3"
PLAYER = "Impacto + sim3"
STATIC = "Impacto fijo"
SHOCK = "Impacto + correlación"
MODELS_PO = (CLASSIC, BASE, SIM, PLAYER, STATIC, SHOCK)


@dataclass
class Study:
    games: pd.DataFrame
    series: pd.DataFrame
    titles: pd.DataFrame
    sensitivity: pd.DataFrame
    availability: pd.DataFrame
    players: pd.DataFrame
    example: pd.DataFrame


def _games(h):
    games = h.reference.context.games
    frame = games[["season", "season_type", "game_id", "home_win"]].join(h.flags)
    for name, p in [(CLASSIC, games[MODELS[0]]), (BASE, h.reference.prediction.probability),
                    (SIM, h.reference.prediction.probability), (PLAYER, h.probability)]:
        _losses(frame, name, games.home_win, p)
    return frame.loc[games.season_complete & games.season.ge(1997)]


def _cuts(history, year, day):
    candidate = history.at(year, day)
    return {CLASSIC: history.reference.history.at(year, day), BASE: history.reference.at(year, day),
            SIM: history.at(year, day, individual=False), PLAYER: candidate, STATIC: candidate, SHOCK: candidate}


def _title(cuts, group, draw, scale, champion):
    title = {"season": group.season.iloc[0], "Campeón": champion}
    for name, cut in cuts.items():
        state = cut.current
        if name in (CLASSIC, BASE, STATIC):
            priority = (home_court(group, state) if name == STATIC else _priority(group, state.teams, state.date))
            table = simulate(cut, draw, priority)
        else:
            table = tournament(cut, draw, group, scale, .05 if name == SHOCK else 0.)
        won = table.team_abbr.eq(champion)
        p = table.p_champion.loc[won].item()
        title[name] = p
        title[f"Brier {name}"] = ((table.p_champion - won) ** 2).sum()
        title[f"Log-loss {name}"] = -np.log(max(p, 1.e-15))
    return title


def _series(history, draws, champions, scales):
    rows, titles = [], []
    seasons = history.reference.context.games.groupby("season")
    for year, draw in draws.items():
        if year < 1997:
            continue
        group = seasons.get_group(year)
        day = min(s.first.day for s in draw)
        titles.append(_title(_cuts(history, year, day), group, draw, scales[year], champions[year]))
        for i, tie in enumerate(draw):
            first = tie.first
            diff = np.cumsum([1 if g.winner == first.home else -1 for g in tie.games])
            won = diff[-1] > 0
            row = {"season": year, "depth": tie.depth, "real": len(diff),
                   "remontada": (diff.min() <= -2 if won else diff.max() >= 2)}
            seed = [SEED, year, i]
            for name, cut in _cuts(history, year, first.day).items():
                if name in (CLASSIC, BASE, STATIC):
                    f = forecast(cut, first.home, first.away, tie.depth)
                    p = f.closed_form
                    probs = np.asarray(f.probabilities)
                    outcome = np.random.default_rng(seed).random((len(probs), N_SIMS)) < probs[:, None]
                    target = len(probs) // 2 + 1
                    left, right = outcome.cumsum(axis=0), (~outcome).cumsum(axis=0)
                    end = ((left == target) | (right == target)).argmax(axis=0)
                    mask = np.arange(len(probs))[:, None] <= end
                    winner = left[end, np.arange(len(end))] == target
                    behind = np.where(winner, right - left, left - right)
                    comeback = ((behind >= 2) & mask).any(axis=0)
                    played = end + 1
                else:
                    simulator = engine(group, cut.current, scales[year], .05 if name == SHOCK else 0.)
                    result = series_paths(cut, tie, simulator, seed)
                    p, played, comeback = result.won.mean(), result.played, result.comeback
                _losses(row, name, won, p)
                if year >= 2003 or tie.depth < 3:
                    row[name] = np.bincount(played, minlength=8)[4:] / len(played)
                    row["R " + name] = comeback.mean()
            rows.append(row)
    return pd.DataFrame(rows), pd.DataFrame(titles)

def _lineup(rows, team, day):
    before = rows.loc[rows.team_abbr.eq(team) & rows.day_played.lt(day)]
    return before.loc[before.day_played.eq(before.day_played.max())]


def _remove(cut, h, team, rows, player):
    """Fijar participación a cero sin borrar los minutos históricos del ausente."""
    year = cut.current.season
    states = []
    for state, horizon in ((cut.current, 1), (cut.expected, 4)):
        p = h.models[year].estimate(rows, postseason=True, horizon=horizon)
        p[rows.player_id.eq(player).to_numpy()] = 0
        values = state.contribution.copy()
        inputs = impact(rows, p)[list(SIGNALS)].to_numpy(float)
        values[state.teams.index(team)] = (inputs @ h.coefficients[year]).item()
        states.append(replace(state, contribution=values))
    return PlayoffCut(*states)


def _sensitivity(con, h, draws, scales):
    cases, lists = sample_lists(con, draws)
    previous = sensitivity(cases, lists, {BASE: h.reference})
    rows = []
    for (year, team, star), tie in cases.items():
        if year not in h.coefficients:
            continue
        roster = _lineup(panel(con, year), team, tie.first.day)
        cut = h.at(year, tie.first.day)
        games = h.reference.context.games
        simulator = engine(games.loc[games.season.eq(year)], cut.current, scales[year])
        base = series_paths(cut, tie, simulator).won
        current = lists.loc[lists.season.eq(year) & ~lists.future]
        for player in (star, current.iloc[7].player_id):
            changed = _remove(cut, h, team, roster, player)
            absent = series_paths(changed, tie, simulator).won
            name = current.loc[current.player_id.eq(player), "player_name"].item()
            old = previous.loc[(year, team, name)]
            a, b = (base, absent) if team == tie.first.home else (~base, ~absent)
            rows.append({"Año": year, "Equipo": team, "Jugador": name,
                         "Con v5.1": old["Con jugador"], "Sin v5.1": old["Sin jugador"],
                         "Δ pp v5.1": old["Δ pp v5.1"], "Con impacto": a.mean(), "Sin impacto": b.mean(),
                         "Δ pp impacto": 100 * (b.mean() - a.mean())})
    return pd.DataFrame(rows).set_index(["Año", "Equipo", "Jugador"]).round(4)


def _availability(con, h):
    # La fecha se refiere al partido objetivo. La última columna solo evalúa.
    cases = [(2018, "GSW", "iguodan01", "2018-05-26"), (2018, "HOU", "paulch01", "2018-05-26"),
             (2018, "HOU", "paulch01", "2018-05-28"), (2024, "MIL", "antetgi01", "2024-04-21"),
             (2024, "BOS", "porzikr01", "2024-05-07"), (2025, "BOS", "brownja02", "2025-04-20"),
             (2025, "BOS", "holidjr01", "2025-04-20"), (2025, "BOS", "tatumja01", "2025-05-16")]
    data = {}
    result = []
    for year, team, player, day in cases:
        if year not in data:
            data[year] = panel(con, year)
        rows = _lineup(data[year], team, day)
        row = rows.loc[rows.player_id.eq(player)]
        result.append({"Fecha": day, "Equipo": team, "Jugador": player, "Registro previo": row.reason.item(),
                       "Sin jugar": row.streak.item(), "P(juega)": h.models[year].estimate(row, postseason=True).item(),
                       "P(juega en 4º)": h.models[year].estimate(row, postseason=True, horizon=4).item(),
                       "Jugó": row.next_played.item()})
    return pd.DataFrame(result).set_index(["Fecha", "Equipo", "Jugador"]).round(3)


def _example(h, draws, scales):
    draw = draws[2018]
    games = h.reference.context.games.query("season == 2018")
    west = next(s for s in draw if any(g.game_id == "0041700316" for g in s.games))
    results = []
    for mode, date in [("Inicio", min(s.first.day for s in draw)), ("Antes de J6", west.games[5].day),
                       ("Antes de J7", west.games[6].day)]:
        cut = h.at(2018, date)
        table = tournament(cut, draw, games, scales[2018])
        subset = table.loc[table.team_abbr.isin(["HOU", "GSW"]), ["team_abbr", "p_finals", "p_champion"]]
        results.append(subset.assign(Modo=mode))
    return pd.concat(results).set_index(["Modo", "team_abbr"])


def study():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        h, draws, scales = load_candidate(con)
        champions = dict(con.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete").fetchall())
        stars = _sensitivity(con, h, draws, scales)
        availability = _availability(con, h)
    series, titles = _series(h, draws, champions, scales)
    return Study(_games(h), series, titles, stars, availability, h.stars, _example(h, draws, scales))


def comparisons(study):
    rows = []
    for label, frame in [("Partido PO", study.games.query("season_type == 'playoffs'")),
                         ("Serie", study.series), ("Campeón", study.titles)]:
        for name in MODELS_PO:
            if "Brier " + name in frame:
                rows.append({"Objetivo": label, "Modelo": name, **_comparison(frame, name, BASE)})
    return pd.DataFrame(rows).set_index(["Objetivo", "Modelo"]).round(6)


def missed(study):
    rows = []
    for phase in ("regular", "playoffs"):
        games = study.games.loc[study.games.season_type.eq(phase)]
        for label, frame in [("Todos", games), ("Faltó antes", games.loc[games.prior_miss]),
                             ("Falta referente", games.loc[games.miss]),
                             ("Ya faltaba", games.loc[games.repeat]), ("Nueva", games.loc[games.miss & ~games.repeat]),
                             ("Sin falta de referente", games.loc[~games.miss])]:
            rows.append({"Fase": phase, "Muestra": label, "Brier v5.1": frame["Brier " + BASE].mean(),
                         **_comparison(frame, PLAYER, BASE)})
    return pd.DataFrame(rows).set_index(["Fase", "Muestra"]).round(6)


def participation(study):
    data = study.players.merge(study.games[["game_id", "season_type"]], left_on="next_id", right_on="game_id")
    rows = []
    for phase, sample in data.groupby("season_type"):
        for label, frame in [("Todos", sample), ("Ya faltaba", sample.loc[sample.streak.gt(0)])]:
            listed = 1 - frame.known.astype(int)
            rows.append({"Fase": phase, "Muestra": label, "N": len(frame), "Juega": frame.next_played.mean(),
                         "Previsto": frame.p.mean(), "Brier listado": ((listed - frame.next_played.astype(int))**2).mean(),
                         "Brier participación": ((frame.p - frame.next_played)**2).mean()})
    return pd.DataFrame(rows).set_index(["Fase", "Muestra"]).round(4)


def durations(study):
    data = study.series.dropna(subset=[BASE])
    actual = data.real.value_counts().reindex(range(4, 8)).to_numpy()
    rows = {"Real": [*actual, data.remontada.sum()]}
    for name in MODELS_PO:
        rows[name] = [*np.stack(data[name]).sum(axis=0), data["R " + name].sum()]
    return pd.DataFrame.from_dict(rows, orient="index", columns=[4, 5, 6, 7, "Remontadas ≥2"]).round(2)


def recent(study):
    return study.titles.tail(10).set_index(["season", "Campeón"])[list(MODELS_PO)]
