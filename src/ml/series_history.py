"""T-22 antes de 1997. Aproximación retrospectiva con los campos completos de cada serie."""

import numpy as np
import pandas as pd

from src.ml.series_data import PLAYER, STATS, TEAM, YEARS, team_context

KEY = ["season", "player_id"]
BASIC = ["pts", "fga", "fta", "trb", "ast", "pf"]
CURRENT = ["obpm_now", "dbpm_now", "blk", "stl", "drb", "ast"]
LAGS = ["obpm_previous", "dbpm_previous"]
BPM = [*CURRENT, *LAGS]
CONTEXT = ["team_attack", "team_defense", "mpg", "mpg_attack", "mpg_defense"]
SIGNAL = ["game_attack", "game_defense"]
FALLBACK = np.array([-1.0, -0.5])
# El ritmo de regular sobrestima las posesiones observadas de playoffs un 2,7 % desde 1997.
PLAYOFF_PACE_FACTOR = 0.97


def descriptive(con):
    """Antes de 1963, solo totales si se registró el dato en cada aparición."""
    return con.execute(
        """SELECT g.series_id,p.season,p.team_abbr,p.player_id,p.nba_person_id,
                  count(*) games, sum(p.pts) pts,
                  CASE WHEN count(p.minutes)=count(*) THEN sum(p.minutes) END AS minutes,
                  CASE WHEN count(p.trb)=count(*) THEN sum(p.trb) END trb,
                  CASE WHEN count(p.ast)=count(*) THEN sum(p.ast) END ast
           FROM fact_player_game p JOIN fact_game g USING(game_id) JOIN dim_season d ON p.season=d.season
           WHERE p.season_type='playoffs' AND d.season_complete AND p.season < ?
           GROUP BY ALL ORDER BY g.series_id,p.nba_person_id""",
        [1963],
    ).df()


def regular_data(con):
    """Las tasas por 100 de Gold empiezan en 1974. Antes se usa el ritmo del equipo principal."""
    reg = con.execute(
        """SELECT o.season,o.player_id,o.mp,o.mp_per_g,o.pos,o.experience,o.obpm,o.dbpm,
                  t.mov net,t.pace, o.pts,o.fga,o.fta,o.trb,o.ast,o.pf,
                  o.pts_per100,o.fga_per100,o.fta_per100,o.trb_per100,o.ast_per100,o.pf_per100,
                  o.fg3_per100 fg3,o.orb_per100 orb,o.drb_per100 drb,o.stl_per100 stl,
                  o.blk_per100 blk,o.tov_per100 tov
           FROM obt_player_season o JOIN obt_team_season t
             ON o.season=t.season AND o.main_team_abbr=t.team_abbr
           WHERE o.season_complete AND o.season BETWEEN ? AND ? ORDER BY o.season,o.player_id""",
        [1963, 2026],
    ).df()
    for col in BASIC:
        approx = reg[col] * 4800 / (reg.mp.replace(0, np.nan) * reg.pace)
        reg[col + "_estimated"] = approx
        reg[col] = reg.pop(col + "_per100").where(reg.season.ge(1974), approx).fillna(approx)
    return prior_features(reg)


def prior_features(reg):
    reg = reg.copy()
    lag = reg[KEY].assign(season=reg.season + 1)
    for col in ("obpm", "dbpm"):
        reg[col + "_now"] = reg[col] * reg.mp / (reg.mp + 500)
        lag[col + "_previous"] = reg[col] * reg.mp / (reg.mp + 1000)
    reg = reg.merge(lag, on=KEY, how="left", validate="1:1")
    reg["missing_lag"] = reg[LAGS].isna().any(axis=1)
    reg[LAGS] = reg[LAGS].fillna(0)
    return reg


def _league_means(rates, reg):
    weights = rates.notna().mul(reg.mp, axis=0).groupby(reg.season).sum()
    return rates.mul(reg.mp, axis=0).groupby(reg.season).sum() / weights


def league_rates(regular, *, emulate_basic=False):
    """Traslada las tasas de cada regular a la media de las 30 ligas modernas."""
    reg = regular.copy()
    fields = [*STATS, "trb"]
    rates = reg[fields]
    means = _league_means(rates, reg)
    target = means.loc[YEARS[0] : YEARS[1]].mean()
    offsets = target - means
    reg[rates.columns] = rates + offsets.reindex(reg.season).to_numpy()
    if emulate_basic:
        # La emulación sin tasas oficiales tampoco puede usar su media al valorar S.
        estimated = [c + "_estimated" for c in BASIC]
        approx = regular[estimated].set_axis(BASIC, axis=1)
        offsets = target[BASIC] - _league_means(approx, reg)
        reg[estimated] = approx + offsets.reindex(reg.season).to_numpy()
    return reg, offsets


def team_inputs(con):
    teams = con.execute(
        """SELECT season, team_abbr, off_rtg - avg(off_rtg) OVER w AS team_attack,
                  avg(def_rtg) OVER w - def_rtg AS team_defense
           FROM obt_team_season WHERE season_complete AND season BETWEEN ? AND ?
           WINDOW w AS (PARTITION BY season) ORDER BY season, team_abbr""",
        [1963, 2026],
    ).df()
    minutes = con.execute(
        """SELECT season, team_abbr, player_id, mp FROM fact_player_season
           WHERE season_type='regular' AND season BETWEEN ? AND ? AND mp > 0
             AND NOT regexp_matches(team_abbr, '^(TOT|[0-9]TM)$')
           ORDER BY season, team_abbr, player_id""",
        [1963, 2026],
    ).df()
    return teams, minutes


def add_context(regular, teams, minutes):
    """Una fila por jugador. El cruce con equipos reales excluye también las filas de total."""
    clubs = minutes.merge(teams, on=["season", "team_abbr"], validate="m:1")
    cols = ["team_attack", "team_defense"]
    clubs[cols] = clubs[cols].mul(clubs.mp, axis=0)
    totals = clubs.groupby(KEY)[[*cols, "mp"]].sum()
    reg = regular.join(totals[cols].div(totals.mp, axis=0), on=KEY, validate="1:1")
    reg["mpg"] = reg.mp_per_g - 24
    reg["mpg_attack"] = reg.mpg * reg.team_attack
    reg["mpg_defense"] = reg.mpg * reg.team_defense
    return reg


def initial_rating(train, reg, year, *, enhanced=False):
    """Sin historial de BPM, un veterano usa solo información de la campaña actual."""

    def project(fields, rows):
        beta = fit(train, fields, ["off_corrected", "def_b"])
        x = np.column_stack([np.ones(len(rows)), rows[fields].fillna(0)])
        return x @ beta

    if year < 1974:
        p = project([*BASIC, *(CONTEXT if enhanced else ["net"])], reg)
    else:
        extra = ["net", *SIGNAL] if enhanced else ["net"]
        p = project([*BPM, *extra], reg)
        veteran = reg.experience.gt(1) & reg.missing_lag.eq(True)
        if veteran.any():
            p[veteran] = project([*CURRENT, *extra], reg.loc[veteran])
    weight = (reg.mp.fillna(0) / 500).clip(upper=1).to_numpy()[:, None]
    return p * weight + FALLBACK * (1 - weight)


def training_rows(regular, prior):
    return regular[regular.mp.ge(500)].merge(prior[[*KEY, "off_corrected", "def_b"]], on=KEY, validate="1:1")


def season_priors(regular, prior, *, enhanced=False, years=(1963, 2026)):
    """P de toda la regular para los cambios de plantilla o el residuo de cada partido."""
    reg, _ = league_rates(regular)
    train = training_rows(reg, prior)
    frames = []
    for year, rows in reg[reg.season.between(*years)].groupby("season"):
        # La P que se resta no ve el objetivo de T-58 de esta campaña ni su retardo.
        sample = train[~train.season.isin([year, year + 1])] if year >= YEARS[0] else train
        p = initial_rating(sample, rows, year, enhanced=enhanced)
        frames.append(rows[KEY].assign(prior_off=p[:, 0], prior_def=p[:, 1]))
    return pd.concat(frames, ignore_index=True)


def complete_minutes(box):
    """Reparte solo los minutos desconocidos, con un máximo de un partido por jugador."""
    result = box.copy()
    result["minutes_estimated"] = result.minutes.isna()
    for _, group in result[result.groupby(["game_id", "team_abbr"]).minutes_estimated.transform("any")].groupby(
        ["game_id", "team_abbr"]
    ):
        duration = group.duration.iloc[0]
        remaining = 5 * duration - group.minutes.sum()
        w = group.loc[group.minutes_estimated, "mp_per_g"].fillna(1).clip(lower=1)
        if not 0 < remaining <= duration * len(w):
            raise ValueError("Minutos incompatibles con la duración del partido")
        while len(w):
            allocated = remaining * w / w.sum()
            capped = allocated > duration
            if not capped.any():
                result.loc[w.index, "minutes"] = allocated
                break
            result.loc[w[capped].index, "minutes"] = duration
            remaining -= capped.sum() * duration
            w = w[~capped]
    return result


def box_possessions(games):
    """Un valor por partido, repetido en sus dos filas. Exige ambos box scores."""
    raw = games.fga + 0.44 * games.fta - games.orb + games.tov
    pair = raw.groupby(games.game_id)
    return pair.transform("mean").where(pair.transform("count").eq(2))


def possession_scale(con, stints):
    """Iguala los totales en los mismos partidos modernos, incluidos los no validados."""
    games = con.execute(
        """SELECT game_id, fga, fta, orb, tov FROM fact_team_game
           WHERE season_type='playoffs' AND season BETWEEN ? AND ?""",
        YEARS,
    ).df()
    observed = ((stints.home_poss + stints.away_poss) / 2).groupby(stints.game_id).sum()
    box = box_possessions(games).groupby(games.game_id).first().dropna()
    return observed.loc[box.index].sum() / box.sum()


def playoff_possessions(games, scale):
    pace = PLAYOFF_PACE_FACTOR * games.pace.groupby(games.game_id).transform("mean") * games.duration / 48
    if scale is None:
        return pace
    box = box_possessions(games)
    complete = box.notna().groupby(games.series_id).transform("all")
    return pace.mask(complete & games.season.ge(1974), scale * box)


def aggregate(con, teams, years=(1963, 1996), *, hide_minutes=0, box_scale=None):
    games = con.execute(
        """SELECT g.series_id,t.game_id,t.season,t.team_abbr,t.opp_team_abbr opponent,
                  t.pts AS points,t.opp_pts AS opponent_points, coalesce(t.game_minutes,48) duration,
                  t.fga,t.fta,t.orb,t.tov
           FROM fact_team_game t JOIN fact_game g USING(game_id) JOIN dim_season d ON t.season=d.season
           WHERE t.season_type='playoffs' AND d.season_complete AND t.season BETWEEN ? AND ?
           ORDER BY t.game_id,t.team_abbr""",
        years,
    ).df()
    pace = teams.set_index(["season", "team_abbr"]).pace
    games["pace"] = pace.reindex(pd.MultiIndex.from_frame(games[["season", "team_abbr"]])).to_numpy()
    games["own_poss"] = games["opponent_poss"] = playoff_possessions(games, box_scale)
    games["box_complete"] = box_possessions(games).notna().groupby(games.series_id).transform("all") & games.season.ge(
        1974
    )
    games = games.drop(columns=["fga", "fta", "orb", "tov"])
    box = con.execute(
        """SELECT p.game_id,p.team_abbr,p.player_id,p.nba_person_id,p.minutes,o.mp_per_g,
                  p.pts,p.fga,p.fta,p.fg3,p.orb,p.drb,p.trb,p.ast,p.stl,p.blk,p.tov,p.pf,
                  coalesce(o.pos,po.pos) AS position,
                  coalesce(o.experience-1,(SELECT count(*) FROM obt_player_season r
                    WHERE r.player_id=p.player_id AND r.season<p.season)) experience
           FROM fact_player_game p LEFT JOIN obt_player_season o USING(season,player_id)
           LEFT JOIN fact_player_season po ON p.season=po.season AND p.season_type=po.season_type
             AND p.team_abbr=po.team_abbr AND p.player_id=po.player_id
           WHERE p.season_type='playoffs' AND p.season BETWEEN ? AND ? AND (p.minutes>0 OR p.minutes IS NULL)
           ORDER BY p.game_id,p.nba_person_id""",
        years,
    ).df()
    if hide_minutes:
        # Sensibilidad en la era de control. Ocultar partidos completos de forma reproducible.
        ids = pd.Series(box.game_id.unique()).sample(frac=hide_minutes, random_state=42)
        box.loc[box.game_id.isin(ids), "minutes"] = np.nan
    box = complete_minutes(box.merge(games, on=["game_id", "team_abbr"], validate="m:1"))
    box["position"] = box.position.str.split("-").str[0]
    box["possessions"] = box.minutes * box.own_poss / box.duration
    grouped = box.groupby(["season", *PLAYER, "nba_person_id"])
    totals = grouped.agg(
        box_complete=("box_complete", "first"),
        minutes=("minutes", "sum"),
        possessions=("possessions", "sum"),
        games=("game_id", "size"),
        minutes_estimated=("minutes_estimated", "any"),
        position=("position", "first"),
        experience=("experience", "first"),
    )
    # Si falta una actuación, ese campo no entra en la regresión de ninguno de los dos equipos.
    stats = grouped[[*STATS, "trb"]]
    totals = totals.join(stats.sum().where(stats.count().eq(totals.games, axis=0)))
    return totals.reset_index().merge(team_context(games, teams), on=["season", *TEAM], validate="m:1")


def available_stats(frame, era):
    """Cada grupo comparte las mismas variables para R y S en los dos lados de la serie."""
    complete = frame[[*STATS, "trb"]].notna().all()
    cols = list(BASIC)
    if era >= 1974:
        cols += ["blk", "stl"]
    if era >= 1978:
        cols.append("tov")
    if era >= 1980:
        cols.append("fg3")
    if era >= 1974 and complete.orb and complete.drb:
        cols.remove("trb")
        cols.extend(["orb", "drb"])
    return tuple(c for c in cols if complete[c])


def fit(train, fields, targets):
    sample = train.dropna(subset=[*fields, *targets])
    x = np.column_stack([np.ones(len(sample)), sample[list(fields)]])
    w = np.sqrt(sample.mp.to_numpy())[:, None]
    return np.linalg.lstsq(x * w, sample[targets].to_numpy() * w, rcond=None)[0]


def predict(beta, frame, cols, net):
    x = np.column_stack([np.ones(len(frame)), frame[list(cols)].fillna(0), net])
    return x @ beta


def components(agg, regular, prior, *, emulate=None, profiles=None, enhanced=False):
    """Proyecta P sobre la información histórica. La emulación excluye el año evaluado."""
    emulating_basic = emulate is not None and emulate < 1974
    regular, offsets = league_rates(regular, emulate_basic=emulating_basic)
    train = training_rows(regular, prior)
    fields = profiles or {sid: available_stats(g, emulate or g.season.iloc[0]) for sid, g in agg.groupby("series_id")}
    by_series = {sid: ",".join(cols) for sid, cols in fields.items()}
    frames = []
    for season, group in agg.groupby("season"):
        year = emulate or season
        # La señal de tres temporadas puede compartir partidos en ambas direcciones.
        fit_rows = train[~train.season.between(season - 2, season + 2)] if emulate else train
        group = group.reset_index(drop=True)
        reg = group[KEY].merge(regular, on=KEY, how="left", validate="m:1")
        if emulating_basic:
            reg[BASIC] = reg[[c + "_estimated" for c in BASIC]].to_numpy()
        mp = reg.mp.fillna(0)
        weight = (mp / (mp + 200)).to_numpy()[:, None]
        p = initial_rating(fit_rows, reg, year, enhanced=enhanced)
        r = np.empty_like(p)
        s = np.empty_like(p)
        group["box_fields"] = group.series_id.map(by_series)
        if group.box_fields.isna().any():
            raise ValueError("Serie sin perfil de estadísticas")
        for names, idx in group.groupby("box_fields").indices.items():
            cols = names.split(",")
            beta = fit(fit_rows, [*cols, "net"], ["obpm", "dbpm"])
            rates = group.iloc[idx][cols].mul(100 / group.possessions.iloc[idx].clip(lower=1), axis=0)
            # S se lleva a la misma escala que R con la regular del año, nunca con la serie.
            rates += offsets.loc[season, cols]
            r[idx] = predict(beta, reg.iloc[idx], cols, group.regular_net.iloc[idx])
            s[idx] = predict(beta, rates, cols, group.series_net.iloc[idx])
        r = np.clip(r, [-15, -10], [20, 12]) * weight + FALLBACK * (1 - weight)
        s = np.clip(s, [-15, -10], [20, 12])
        frames.append(
            group.assign(
                regular_minutes=mp,
                missing_prior=mp.eq(0),
                off_corrected=p[:, 0],
                def_b=p[:, 1],
                regular_off=r[:, 0],
                regular_def=r[:, 1],
                series_off=s[:, 0],
                series_def=s[:, 1],
                plus_minus=np.nan,
                on_off=np.nan,
            )
        )
    return pd.concat(frames, ignore_index=True)
