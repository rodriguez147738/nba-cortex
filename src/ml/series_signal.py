"""T-61. Señal de regular a partir del rendimiento no explicado por las rotaciones."""

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.linalg import solve
from threadpoolctl import threadpool_limits

from src.ml import series_history as history

GAME = ["game_id", "team_abbr"]
CLUB = ["season", "team_abbr", "player_id"]
PRIOR = ["prior_off", "prior_def"]


def _project(x, groups, totals, caps):
    """Proyección sobre sumas de equipo-partido con límites individuales [0, duración]."""
    count = np.bincount(groups)
    y = x + ((totals - np.bincount(groups, x)) / count)[groups]
    for _ in range(40):
        y = y.clip(0, caps)
        gap = (totals - np.bincount(groups, y))[groups]
        if np.max(np.abs(gap)) < 1e-9:
            return y
        free = np.where(gap > 0, y < caps, y > 0)
        y += free * gap / np.bincount(groups, free)[groups].clip(min=1)
    raise ValueError("No se pueden cuadrar los minutos del partido")


def _starting_minutes(players):
    """Estima el reparto inicial solo con actuaciones conocidas de esa misma regular."""
    stats = ["pts", "fga", "trb", "pf"]
    average = (players.mp / players.g).fillna(players.groupby(CLUB).minutes.transform("mean")).fillna(0)
    if not set(stats).issubset(players):
        return average.to_numpy()
    centered = players[stats] - players.groupby(CLUB)[stats].transform("mean")
    x = np.column_stack([np.ones(len(players)), average, centered.fillna(0)]).astype(float)
    estimates = average.to_numpy(copy=True)
    for indices in players.groupby("season").indices.values():
        known = players.minutes.iloc[indices].notna().to_numpy()
        if known.sum() >= x.shape[1]:
            train = indices[known]
            beta = np.linalg.lstsq(x[train], players.minutes.iloc[train].to_numpy(), rcond=None)[0]
            estimates[indices[~known]] = x[indices[~known]] @ beta
    return estimates


def allocate_minutes(players):
    """Conserva minutos observados si son compatibles. Da prioridad a duración y suma por partido."""
    players = players.copy()
    players["minutes"] = players.minutes.astype(float).clip(lower=0, upper=players.duration)
    missing = players.minutes.isna()
    if not missing.any():
        return players
    # Solo se ajustan partidos con huecos. Los demás ya vienen redondeados por la fuente.
    games = players[missing.groupby([players.game_id, players.team_abbr]).transform("any")]
    known = games.minutes.notna()
    remaining = 5 * games.duration - games.groupby(GAME).minutes.transform("sum")
    room = games.duration * (~known).groupby([games.game_id, games.team_abbr]).transform("sum")
    bad = games[known & ((remaining < 0) | (remaining > room))]
    if not bad.empty:
        codes, _ = pd.factorize(pd.MultiIndex.from_frame(bad[GAME]))
        first = ~pd.Series(codes).duplicated().to_numpy()
        target = 5 * bad.duration - remaining.loc[bad.index].clip(lower=0, upper=room.loc[bad.index])
        players.loc[bad.index, "minutes"] = _project(
            bad.minutes.to_numpy(), codes, target.to_numpy()[first], bad.duration.to_numpy()
        )
    unknown = players[missing]
    games, _ = pd.factorize(pd.MultiIndex.from_frame(unknown[GAME]))
    ids, _ = pd.factorize(pd.MultiIndex.from_frame(unknown[CLUB]))
    caps = unknown.duration.to_numpy()
    due = (5 * unknown.duration - players.groupby(GAME).minutes.transform("sum")[missing]).to_numpy()
    totals = due[~pd.Series(games).duplicated().to_numpy()]
    player_due = (unknown.mp - players.groupby(CLUB).minutes.transform("sum")[missing]).to_numpy(dtype=float)
    if not np.isfinite(player_due).all():
        raise ValueError("Falta el total de temporada para repartir minutos")
    subset = players[players.season.isin(unknown.season.unique())]
    initial = _starting_minutes(subset)[subset.minutes.isna()]
    x = _project(initial, games, totals, caps)
    # Proyecciones alternas. Si las dos sumas se contradicen, se minimiza el residuo
    # cuadrático de cada total individual dividido por el número de huecos.
    n = np.bincount(ids)[ids]
    for _ in range(2000):
        trial = x + (player_due - np.bincount(ids, x)[ids]) / n
        y = _project(trial, games, totals, caps)
        if np.max(np.abs(y - x)) < 1e-8:
            break
        x = y
    else:
        raise ValueError("No convergió el reparto de minutos")
    players.loc[missing, "minutes"] = y
    return players


def regular_games(teams):
    """Objetivo centrado de cada equipo, con el box completo o los intentos disponibles."""
    teams = teams.copy()
    pace = teams.pace.groupby(teams.game_id).transform("mean") * teams.duration / 48
    poss = pace.copy()
    shots = teams.fga + 0.44 * teams.fta
    by_game = shots.groupby(teams.game_id)
    shots = by_game.transform("mean").where(by_game.transform("count").eq(2))
    for raw in (shots, history.box_possessions(teams)):
        raw = raw.astype(float)
        valid = raw.gt(50)
        scale = pace.where(valid).groupby(teams.season).transform("sum") / raw.where(valid).groupby(
            teams.season
        ).transform("sum")
        adjusted = raw * scale
        poss = poss.mask(valid & (adjusted / pace).between(0.75, 1.3), adjusted)
    rating = 100 * teams.pts.astype(float) / poss.astype(float)
    teams["target"] = rating - rating.groupby(teams.season).transform("mean")
    return teams


def load(con, end=2026):
    teams = con.execute(
        """SELECT t.season, t.season_type, t.game_id, t.team_abbr, t.opp_team_abbr, t.is_home,
                  coalesce(t.game_minutes,48) duration, o.pace, t.pts, t.fga, t.fta, t.orb, t.tov
           FROM fact_team_game t JOIN obt_team_season o USING(season,team_abbr)
           WHERE t.season_type='regular' AND o.season_complete AND t.season BETWEEN ? AND ?
           ORDER BY t.game_id, t.team_abbr""",
        [1972, end],
    ).df()
    players = con.execute(
        """SELECT p.season,p.season_type,p.game_id,p.team_abbr,p.player_id,p.minutes,p.pts,p.fga,p.trb,p.pf,
                  s.mp,s.g,coalesce(t.game_minutes,48) duration
           FROM fact_player_game p JOIN fact_team_game t USING(game_id,team_abbr,season,season_type)
           LEFT JOIN fact_player_season s USING(season,season_type,team_abbr,player_id)
           WHERE p.season_type='regular' AND p.season BETWEEN ? AND ?
           ORDER BY p.game_id,p.team_abbr,p.player_id""",
        [1972, end],
    ).df()
    return teams, players


def _window(frame, start, end):
    return frame.loc[frame.season_type.eq("regular") & frame.season.between(start, end)]


def _solve(teams, players, season):
    """Dos filas por partido. El signo negativo hace positiva la buena defensa."""
    teams = teams.reset_index(drop=True)
    attacker = pd.MultiIndex.from_frame(teams[GAME])
    defender = pd.MultiIndex.from_frame(teams[["game_id", "opp_team_abbr"]])
    rows = pd.MultiIndex.from_frame(players[GAME])
    own = attacker.get_indexer(rows)
    rival = defender.get_indexer(rows)
    if (own < 0).any() or (rival < 0).any():
        raise ValueError("Falta un equipo en el partido de regular")
    col, ids = pd.factorize(players.player_id, sort=True)
    size = len(ids)
    exposure = (players.minutes / players.duration).to_numpy()
    n = len(teams)
    matrix = sparse.csr_matrix(
        (np.r_[exposure, -exposure], (np.r_[own, rival], np.r_[col, col + size])), shape=(n, 2 * size)
    )
    court = teams.is_home.astype(float).to_numpy() - 0.5
    x = sparse.hstack([matrix, sparse.csr_matrix(np.column_stack([court, np.ones(n)]))], format="csr")
    y = (
        teams.target.to_numpy()
        - np.bincount(own, exposure * players.prior_off, n)
        + np.bincount(rival, exposure * players.prior_def, n)
    )
    weights = 0.7 ** (season - teams.season.to_numpy(dtype=int))
    xtw = x.T.multiply(weights)
    gram = (xtw @ x).toarray()
    diag = np.arange(2 * size)
    gram[diag, diag] += 40
    coef = solve(gram, xtw @ y, assume_a="pos")
    active = ids.isin(players.loc[players.season.eq(season), "player_id"])
    return pd.DataFrame(
        {
            "season": season,
            "player_id": ids[active],
            "game_attack": coef[:size][active],
            "game_defense": coef[size : 2 * size][active],
        }
    )


def signals(teams, players, priors, years=(1974, 2026)):
    """Solo tres regulares por ajuste. No se consumen otros partidos para imputar minutos."""
    start, end = years
    teams = regular_games(_window(teams, start - 2, end))
    window = _window(players, start - 2, end)
    players = pd.concat([allocate_minutes(group) for _, group in window.groupby("season")], ignore_index=True)
    players = players.merge(priors[history.KEY + PRIOR], on=history.KEY, how="left", validate="m:1")
    players[PRIOR] = players[PRIOR].fillna(dict(zip(PRIOR, history.FALLBACK, strict=True)))
    players = players[players.minutes.gt(0)]
    with threadpool_limits(limits=1, user_api="blas"):
        estimates = [
            _solve(teams[teams.season.between(y - 2, y)], players[players.season.between(y - 2, y)], y)
            for y in range(start, end + 1)
        ]
    return pd.concat(estimates, ignore_index=True)


def enhanced_regular(con, prior):
    reg = history.add_context(history.regular_data(con), *history.team_inputs(con))
    previous = history.season_priors(reg, prior, years=(1972, 2026))
    signal = signals(*load(con), previous)
    reg = reg.merge(signal, how="left", on=history.KEY, validate="1:1")
    reg[history.SIGNAL] = reg[history.SIGNAL].fillna(0)
    return reg
