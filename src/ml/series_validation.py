"""Diagnósticos de T-22. Ejecutar python -m src.ml.series_validation sin escribir las tablas."""

import duckdb
import numpy as np
import pandas as pd

from src.common import paths
from src.ml import series_data as source
from src.ml import series_importance as model
from src.ml.series_data import TEAM, YEARS


def within_game(stints, players):
    """Error descriptivo por ataque y partido. Solo aquí hace falta dividir por posesiones."""
    ratings = players.set_index(["series_id", "player_id"])
    w = np.r_[stints.home_poss, stints.away_poss].astype(float)
    keep = w > 0
    w = w[keep]
    points = np.r_[stints.home_pts, stints.away_pts][keep]
    key = pd.factorize(stints.game_id)[0]
    group = np.r_[2 * key, 2 * key + 1][keep]
    seasons = np.tile(stints.season, 2)[keep]
    weight = np.bincount(group, w)

    def quintets(side):
        ids = stints[[f"{side}_player_{i}" for i in range(1, 6)]].to_numpy().ravel()
        ix = pd.MultiIndex.from_arrays([np.repeat(stints.series_id, 5), ids])
        cols = ["prior_off", "prior_def", "impact_off", "impact_def"]
        return ratings[cols].reindex(ix).fillna(0.0).to_numpy().reshape(len(stints), 5, 4).sum(axis=1)

    home = quintets("home")
    away = quintets("away")
    attacks = np.vstack([home, away])[keep]
    defenses = np.vstack([away, home])[keep]
    errors = []
    for i in (0, 2):
        residual = 100 * points / w - (attacks[:, i] - defenses[:, i + 1])
        residual -= np.bincount(group, w * residual)[group] / weight[group]
        errors.append(pd.Series(w * residual**2).groupby(seasons).sum().to_numpy())
    base, new = errors
    # Mismo remuestreo pareado de temporadas que la revisión de la PR #33.
    sample = np.random.default_rng(3).integers(len(base), size=(1000, len(base)))
    changes = 100 * (new[sample].sum(1) / base[sample].sum(1) - 1)
    return 100 * (new.sum() / base.sum() - 1), *np.quantile(changes, [0.025, 0.975])


def leaders(frame, metric):
    return frame.loc[frame.groupby("series_id")[metric].idxmax()].set_index("series_id").player_id.sort_index()


def checks(players, series, mvp, stints):
    p = players.copy()
    p["net_points"] = p.impact * p.possessions / 100
    p["before"] = (p.impact - p.adjustment_off - p.adjustment_def + 2) * p.possessions / 100
    team = p.groupby(TEAM).agg(net=("net_points", "sum"), actual=("margin", "first")).reset_index()
    team["predicted"] = 2 * team.net - team.groupby("series_id").net.transform("sum")
    one = team.drop_duplicates("series_id")
    finals = series.loc[series.round_num.eq(4) & series.season.between(*YEARS), ["season", "series_id", "winner_abbr"]]
    winners = finals.merge(mvp, on="season", validate="1:1").merge(
        p, on=["season", "series_id", "player_id"], validate="1:1"
    )
    if len(winners) != len(finals) or not winners.winner_abbr.eq(winners.team_abbr).all():
        raise ValueError("Falta un MVP de las Finales en el campeón")
    stars = p[(p.prior >= 7) & (p.possessions >= 250) & (p.vs_expected.abs() < 0.5)]
    return {
        "within_pct_ci": within_game(stints, p),
        "slope": np.polyfit(one.predicted, one.actual, 1)[0],
        "margin_error_sd": (one.predicted - one.actual).std(),
        "changed_adjustment": (leaders(p, "before") != leaders(p, "contribution")).sum(),
        "changed_old_unadjusted": (leaders(p, "before") != leaders(p, "v1_before_adjustment")).sum(),
        "mvp_top1": winners.team_rank.eq(1).sum(),
        "mvp_top2": winners.team_rank.le(2).sum(),
        "stars": len(stars),
        "stars_top1": stars.series_rank.eq(1).sum(),
        "clear_leads": (~p.loc[p.series_rank == 2, "tied_first"]).sum(),
    }


def stability(players, components, games, teams, box, prior):
    """Contrastes con el mismo cuadre y la regla de experiencia en cada muestra."""

    def contrast(x, y):
        left = leaders(x, "contribution")
        right = leaders(y, "contribution")
        paired = x.merge(y, on=["series_id", "player_id"], suffixes=("_x", "_y"), validate="1:1")
        rank_x = paired.groupby("series_id").contribution_x.rank(pct=True)
        rank_y = paired.groupby("series_id").contribution_y.rank(pct=True)
        return {"same_leader": int(left.eq(right).sum()), "pairs": len(paired), "rank_corr": rank_x.corr(rank_y)}

    keys = ["series_id", "player_id", "contribution"]
    base = players[keys]
    alt = model.estimate(components, prior="A")
    report = {
        "v1": contrast(base, players[keys].assign(contribution=players.v1_contribution)),
        "A": contrast(base, alt[keys]),
    }
    for ref in (-1, -3):
        report[str(ref)] = contrast(base, base.assign(contribution=(players.impact - ref) * players.possessions / 100))
    halves = []
    for parity in (0, 1):
        agg = source.aggregate(games, teams, parity)
        half = model.components(agg, box, prior)
        halves.append(model.estimate(half)[keys])
    report["even_odd"] = contrast(*halves)
    return report


def coverage(n=3000, seed=42):
    """Simula desde la escala de box ya convertida en puntos por 100, sin usar nombres ni premios."""
    rng = np.random.default_rng(seed)
    # Dos rotaciones de diez. Cada pareja de jugadores cubre una plaza durante toda la serie.
    games = rng.integers(3, 8, n)
    team_poss = np.repeat(96.0 * games, 2)
    shares = rng.uniform(0.52, 0.92, (2 * n, 5))
    pos = (team_poss[:, None] * np.column_stack([shares, 1 - shares])).ravel()
    count = len(pos)
    sid = np.repeat(np.arange(n), 20)
    side = np.tile(np.repeat(["a", "b"], 10), n)
    level = rng.normal(0, 2, (count, 2))
    change = rng.normal(0, np.sqrt(3.02 / 2), (count, 2))
    true = level + change
    prior = level + rng.normal(0, model.ERROR / np.sqrt(2), (count, 2))
    observed = change + rng.normal(size=(count, 2)) * np.sqrt(1782 / (2 * pos[:, None]))
    effects = (true * pos[:, None]).reshape(-1, 10, 2).sum(axis=1) / team_poss[:, None]
    expected = 110 + effects[:, 0] - effects[:, 1].reshape(n, 2)[:, ::-1].ravel()
    points = rng.poisson(expected * team_poss / 100)
    f = pd.DataFrame(
        {
            "series_id": sid,
            "team_abbr": side,
            "opponent": np.where(side == "a", "b", "a"),
            "season": 2000,
            "possessions": pos,
            "experience": rng.integers(0, 10, count),
            "missing_prior": False,
            "off_corrected": prior[:, 0],
            "def_b": prior[:, 1],
            "regular_off": level[:, 0],
            "regular_def": level[:, 1],
            "series_off": level[:, 0] + observed[:, 0],
            "series_def": level[:, 1] + observed[:, 1],
            "rating": np.repeat(100 * points / team_poss, 10),
            "base": 100 * points.sum() / team_poss.sum(),
        }
    )
    result = model.estimate(model.changes(f))
    actual = (true.sum(axis=1) + 2) * pos / 100
    covered = (actual - result.contribution).abs() <= result.margin95
    return {"all": covered.mean(), "below_250": covered[pos < 250].mean(), "from_250": covered[pos >= 250].mean()}


def run():
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        data = source.load(con)
        mvp = con.execute("SELECT season,player_id FROM fact_finals_mvp WHERE season BETWEEN ? AND ?", YEARS).df()
    games = source.game_inputs(data)
    stints = data.stints.merge(data.games[["game_id", "series_id"]], on="game_id", validate="m:1")
    box = model.box_inputs(data.regular)
    frame = model.components(source.aggregate(games, data.teams), box, data.prior)
    print("Desviación", model.deviation_fit(frame))
    for young in (False, True):
        players = model.score(frame, young=young)
        print("Publicación" if young else "Prototipo", checks(players, data.series, mvp, stints))
    print("Estabilidad", stability(players, frame, games, data.teams, box, data.prior))
    print("Cobertura", coverage())
    tables = model.tables(players, data.series, data.teams)
    path = tables["series"].dropna(subset=["title_weight"])
    hardest = path.title_weight.eq(path.groupby("season").title_weight.transform("max"))
    print("Rondas de mayor peso", path[hardest].round_num.value_counts().sort_index().to_dict())
    runs = tables["title_runs"]
    changed = runs["rank"].ne(runs.simple_rank)
    print("Puestos distintos del acumulado", changed.sum(), "en", runs[changed].season.nunique(), "temporadas")
    print("Cambios de líder", runs.loc[runs["rank"].eq(1) & runs.simple_rank.ne(1), "season"].tolist())


if __name__ == "__main__":
    run()
