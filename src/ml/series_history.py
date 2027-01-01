"""T-22 antes de 1997. Aproximación retrospectiva con los campos completos de cada serie."""

import numpy as np
import pandas as pd

from src.ml.series_data import PLAYER, STATS, TEAM, team_context

KEY = ["season", "player_id"]
BASIC = ["pts", "fga", "fta", "trb", "ast", "pf"]
BPM = ["obpm_now", "dbpm_now", "obpm_previous", "dbpm_previous", "blk", "stl", "drb", "ast"]
FALLBACK = np.array([-1.0, -0.5])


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
        reg[col] = reg.pop(col + "_per100").fillna(approx)
    return prior_features(reg)


def prior_features(reg):
    reg = reg.copy()
    lag = reg[KEY].assign(season=reg.season + 1)
    for col in ("obpm", "dbpm"):
        reg[col + "_now"] = reg[col] * reg.mp / (reg.mp + 500)
        lag[col + "_previous"] = reg[col] * reg.mp / (reg.mp + 1000)
    reg = reg.merge(lag, on=KEY, how="left", validate="1:1")
    for col in ("obpm_previous", "dbpm_previous"):
        reg[col] = reg[col].fillna(0)
    return reg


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


def aggregate(con, teams, years=(1963, 1996), *, hide_minutes=0):
    games = con.execute(
        """SELECT g.series_id,t.game_id,t.season,t.team_abbr,t.opp_team_abbr opponent,
                  t.pts AS points,t.opp_pts AS opponent_points, coalesce(t.game_minutes,48) duration
           FROM fact_team_game t JOIN fact_game g USING(game_id) JOIN dim_season d ON t.season=d.season
           WHERE t.season_type='playoffs' AND d.season_complete AND t.season BETWEEN ? AND ?
           ORDER BY t.game_id,t.team_abbr""",
        years,
    ).df()
    pace = teams.set_index(["season", "team_abbr"]).pace
    own = pace.reindex(pd.MultiIndex.from_frame(games[["season", "team_abbr"]])).to_numpy()
    games["pace"] = pd.Series(own).groupby(games.game_id).transform("mean")
    games["own_poss"] = games["opponent_poss"] = games.pace * games.duration / 48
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
    box["possessions"] = box.minutes * box.pace / 48
    grouped = box.groupby(["season", *PLAYER, "nba_person_id"])
    totals = grouped.agg(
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


def components(agg, regular, prior, *, emulate=None, profiles=None):
    """Proyecta P sobre la información histórica. La emulación excluye el año evaluado."""
    train = regular[regular.mp.ge(500)].merge(prior[[*KEY, "off_corrected", "def_b"]], on=KEY, validate="1:1")
    fields = profiles or {sid: available_stats(g, emulate or g.season.iloc[0]) for sid, g in agg.groupby("series_id")}
    by_series = {sid: ",".join(cols) for sid, cols in fields.items()}
    frames = []
    for season, group in agg.groupby("season"):
        year = emulate or season
        # Al validar también se aparta la fila posterior que lleva el BPM de la campaña evaluada.
        fit_rows = train[~train.season.isin([season, season + 1])] if emulate else train
        group = group.reset_index(drop=True)
        reg = group[KEY].merge(regular, on=KEY, how="left", validate="m:1")
        if year < 1974:
            reg[BASIC] = reg[[c + "_estimated" for c in BASIC]].to_numpy()
        mp = reg.mp.fillna(0)
        weight = (mp / (mp + 200)).to_numpy()[:, None]
        inputs = BPM if year >= 1974 else BASIC
        beta = fit(fit_rows, [*inputs, "net"], ["off_corrected", "def_b"])
        p = predict(beta, reg, inputs, reg.net.fillna(0))
        p = p * weight + FALLBACK * (1 - weight)
        r = np.empty_like(p)
        s = np.empty_like(p)
        group["box_fields"] = group.series_id.map(by_series)
        if group.box_fields.isna().any():
            raise ValueError("Serie sin perfil de estadísticas")
        for names, idx in group.groupby("box_fields").indices.items():
            cols = names.split(",")
            beta = fit(fit_rows, [*cols, "net"], ["obpm", "dbpm"])
            rates = group.iloc[idx][cols].mul(100 / group.possessions.iloc[idx].clip(lower=1), axis=0)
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
