"""T-57/T-58. python -m src.ml.rapm_defense publica ataque y defensas y valida solo con el pasado."""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy import sparse
from threadpoolctl import threadpool_limits

from src.common import paths
from src.ml import rapm
from src.ml import rapm_combined as v1
from src.ml import rapm_defense_signals as signals
from src.ml import rapm_informed as informed
from src.ml import rapm_shots as shots
from src.ml.schemas import COMBINED_ALPHA, DEFENSE, DEFENSE_VERSION

OUTPUT = paths.DATA_DIR / "ml" / "rapm_defense" / "players.parquet"
BOX = ["blk_pct", "stl_pct", "drb_pct", "pf_per100"]
OFF_BOX = ["usg_pct", "ast_pct", "orb_pct", "tov_pct", "ts_pct"]
OFF = ["off_rapm", "history_off_change", *OFF_BOX]
A = ["def_rapm", *BOX, "history_change", "rim", "luck"]
B = [*A, "memory"]
DEFENSE_FEATURES = {"A": A, "B": B}
ALPHA = 50_000
FIRST_VALIDATION = 2002


@dataclass
class Closing:
    year: int
    players: pd.DataFrame
    base: np.ndarray


@dataclass
class Study:
    closings: dict[int, Closing]
    temporal: dict[int, dict[str, pd.Series]]
    scores: pd.DataFrame

    @property
    def published(self):
        """El último cierre incluye todas las transiciones de regular, una vez cada una."""
        return self.temporal[max(self.closings)]


def standardize(raw, columns, weight):
    """Atenúa por minutos y estandariza por las posesiones del lado correspondiente."""
    result = pd.DataFrame(index=raw.index)
    for col in columns:
        x = raw[col]
        avg = np.average(x[x.notna()], weights=weight[x.notna()])
        x = (x.fillna(avg) - avg) * raw.mp.fillna(0) / (raw.mp.fillna(0) + 200)
        x -= np.average(x, weights=weight)
        result[col] = x / max(np.sqrt(np.average(x**2, weights=weight)), 1e-8)
    return result


def box_features(con, year, ids, off, defense):
    raw = (
        con.execute(
            """SELECT player_id, mp, blk_pct, stl_pct, drb_pct, pf_per100,
                      usg_pct, ast_pct, orb_pct, tov_pct, ts_pct
           FROM obt_player_season WHERE season = ? AND season_complete""",
            [year],
        )
        .df()
        .set_index("player_id")
        .reindex(ids)
    )
    return standardize(raw, BOX, defense).join(standardize(raw, OFF_BOX, off))


def seasons(con):
    """Construye las variables de cada cierre sin leer resultados experimentales ni modificar v1."""
    shots.prepare(con, paths.EOIN / "PlayByPlay.parquet", paths.NBA_API_GAMES / "play_by_play.parquet")
    previous_bpm = informed.box(con, 1996)
    pure = pd.DataFrame(columns=informed.ROLES, dtype=float)
    history = None
    losses = {}
    for year in rapm.YEARS:
        stints = rapm.read_season(con, year)
        data = rapm.Season.build(stints)
        ids = data.players
        bpm = informed.box(con, year)
        stats = rapm._cross_products(data.x, data.y, data.weight)
        prior = v1.combined_prior(ids, bpm, previous_bpm, pure)
        players = v1._parts(data, stats, COMBINED_ALPHA, prior)
        pure = v1._parts(data, stats, informed.PURE, np.zeros_like(prior))
        # Para history_change la temporada previa hereda su propio ajuste histórico.
        if history is None:
            past = 2 * informed.prior(ids, previous_bpm, pd.DataFrame(columns=informed.ROLES, dtype=float))
        else:
            past = v1._aligned(history, ids, (-1.0, -0.5)).to_numpy().T
        history = v1._parts(data, stats, COMBINED_ALPHA, informed.prior(ids, bpm) + 0.5 * past)
        previous_bpm = bpm
        off, defense = rapm._exposure(data.x, data.weight)
        team_poss = rapm._mean_team_possessions(data)
        players = players.assign(
            off_poss=off.astype(int),
            def_poss=defense.astype(int),
            team_poss=team_poss,
            ranking_eligible=v1.ranking_eligible(off, defense, team_poss),
            history_change=history.def_rapm - players.def_rapm,
            history_off_change=history.off_rapm - players.off_rapm,
        ).join(box_features(con, year, ids, off, defense))
        matched = shots.match(con, year)
        attempts = matched[matched.game_id.isin(stints.game_id) & matched.stint_number.notna()]
        alpha = signals.prior_alpha(losses, year)
        rim, losses[year], _ = signals.fit_rim(stints, attempts, year, alpha)
        luck = signals.triple_correction(stints, attempts, year)
        players["rim"] = rim.set_index("player_id").rim.reindex(ids).fillna(0)
        players["luck"] = luck.set_index("player_id").luck
        base = np.linalg.solve(stats[0][:2, :2], stats[1][:2])
        yield Closing(year, players, base), data


def within(data, values):
    key = 2 * data.game + (data.side < 0)
    weights = np.bincount(key, weights=data.weight)
    means = np.bincount(key, weights=data.weight * values)[key] / weights[key]
    return values - means


def memory_terms(data, residual):
    """Aportación de una transición. El residual de v1 ya está centrado por ataque y partido."""
    defense = -data.x[:, 2 + len(data.players) :]
    w = data.weight
    key = 2 * data.game + (data.side < 0)
    group = sparse.csr_matrix((w, (key, np.arange(len(w)))), shape=(key.max() + 1, len(w)))
    sum_w = np.bincount(key, weights=w)
    group_exposure = (group @ defense).toarray()
    use = sum_w > 0
    # Para un indicador binario, Σ w g² centrado es la exposición menos Σ W media².
    denominator = np.asarray(defense.T @ w).ravel() - (group_exposure[use] ** 2 / sum_w[use, None]).sum(0)
    numerator = -np.asarray(defense.T @ (w * residual)).ravel()
    return pd.DataFrame({"numerator": numerator, "denominator": denominator}, index=data.players)


def memory_value(totals, ids):
    aligned = totals.reindex(ids).fillna(0)
    return aligned.numerator / (aligned.denominator + 5000)


class Calibration:
    """Acumula las transiciones de un lado. Cada ridge se resuelve desde sus propias columnas."""

    def __init__(self, columns):
        self.columns = columns
        self.gram = np.zeros((len(columns), len(columns)))
        self.rhs = np.zeros(len(columns))

    def update(self, data, design, residual):
        x = np.column_stack([within(data, col) for col in design.T])
        self.gram += x.T @ (data.weight[:, None] * x)
        self.rhs += x.T @ (data.weight * residual)

    def fit(self, columns):
        # A usa el bloque de B anterior a la memoria, con su propia resolución.
        k = len(columns)
        if self.columns[:k] != columns:
            raise ValueError("Las variables no coinciden con el diseño acumulado")
        beta = np.linalg.solve(self.gram[:k, :k] + ALPHA * np.eye(k), self.rhs[:k])
        return pd.Series(beta, index=columns)


def evaluate(origin, data, coefficients, target, rows):
    """La corrección se aplica en la escala del ajuste. Un jugador nuevo recibe corrección cero."""
    ids = data.players
    impact = v1._aligned(origin.players, ids, (-1.0, -0.5)).to_numpy().T.ravel()
    prediction = data.x[:, :2] @ origin.base + data.x[:, 2:] @ impact
    residual = within(data, data.y - prediction)
    # El diseño de RAPM ya codifica +1 para el atacante y −1 para el defensor.
    offense = data.x[:, 2 : 2 + len(ids)] @ origin.players[OFF].reindex(ids).fillna(0).to_numpy()
    defense = data.x[:, 2 + len(ids) :] @ origin.players[B].reindex(ids).fillna(0).to_numpy()
    if coefficients is not None:
        correction = offense @ coefficients["off"].to_numpy()
        estimates = {"v1": prediction, "off": prediction + correction}
        for model, columns in DEFENSE_FEATURES.items():
            estimates[model] = prediction + defense[:, : len(columns)] @ coefficients[model].to_numpy()
            estimates[f"off_{model}"] = estimates[model] + correction
        for model, values in estimates.items():
            _, margin = informed.errors(data, slice(None), values)
            rows.append(
                {
                    "season": origin.year,
                    "target": target,
                    "model": model,
                    "games": len(data.margin),
                    "within_sse": v1.within_error(data, values),
                    "margin_sse": margin,
                }
            )
    return residual, offense, defense


def measure(inputs, playoffs):
    """Evalúa cada destino con su origen congelado antes de incorporar la regular recién terminada."""
    closings, temporal, rows = {}, {}, []
    memory = pd.DataFrame(columns=["numerator", "denominator"], dtype=float)
    attack_fit = Calibration(OFF)
    defense_fit = Calibration(B)
    for closing, data in inputs:
        year = closing.year
        if year != 1997 + len(closings):
            raise ValueError("Se necesita una regular consecutiva por año desde 1997")
        if closings:
            residual, offense, defense = evaluate(
                closings[year - 1], data, temporal.get(year - 1), "next_regular", rows
            )
            # Ambos lados explican el mismo error de v1, sin corregir primero el otro lado.
            attack_fit.update(data, offense, residual)
            defense_fit.update(data, defense, residual)
            memory = memory.add(memory_terms(data, residual), fill_value=0)
        players = closing.players.assign(memory=memory_value(memory, closing.players.index))
        closings[year] = Closing(year, players, closing.base)
        if year >= FIRST_VALIDATION:
            temporal[year] = {"A": defense_fit.fit(A), "B": defense_fit.fit(B), "off": attack_fit.fit(OFF)}
            evaluate(closings[year], playoffs(year), temporal[year], "playoffs", rows)
    return Study(closings, temporal, pd.DataFrame(rows))


def publication(result):
    """Revalora todos los cierres con el ajuste final y centra sobre la liga completa de cada año."""
    frames = []
    for year, closing in result.closings.items():
        players = closing.players
        frame = players.assign(
            season=year, season_type="regular", player_id=players.index, model_version=DEFENSE_VERSION
        )
        offense = players.off_rapm + players[OFF] @ result.published["off"]
        frame["off_corrected"] = offense - np.average(offense, weights=players.off_poss)
        for model, columns in DEFENSE_FEATURES.items():
            defense = players.def_rapm + players[columns] @ result.published[model]
            frame[f"def_{model.lower()}"] = defense - np.average(defense, weights=players.def_poss)
        frames.append(frame[list(DEFENSE.columns)])
    return DEFENSE.validate(pd.concat(frames, ignore_index=True))


def compare(scores):
    """Cambios frente a v1 e intervalos pareados por temporada, sin usar el ajuste retrospectivo."""
    rows = []
    for target, group in scores.groupby("target"):
        pivot = group.pivot(index="season", columns="model", values=["within_sse", "margin_sse", "games"])
        if pivot.isna().any().any() or not pivot["games"].nunique(axis=1).eq(1).all():
            raise ValueError(f"Faltan resultados emparejados de {target}")
        ix = np.random.default_rng(42).integers(len(pivot), size=(2000, len(pivot)))
        games = pivot["games"]["v1"].to_numpy()
        n = games[ix].sum(1)
        within_sse = pivot["within_sse"]
        margin_sse = pivot["margin_sse"]
        base = within_sse["v1"].to_numpy()
        margin = margin_sse["v1"].to_numpy()
        for model in within_sse.columns.drop("v1"):
            new = within_sse[model].to_numpy()
            delta = 100 * (new[ix].sum(1) / base[ix].sum(1) - 1)
            other = margin_sse[model].to_numpy()
            rmse = np.sqrt(other[ix].sum(1) / n) - np.sqrt(margin[ix].sum(1) / n)
            rows.append(
                {
                    "target": target,
                    "model": model,
                    "within_pct": 100 * (new.sum() / base.sum() - 1),
                    "within_low": np.quantile(delta, 0.025),
                    "within_high": np.quantile(delta, 0.975),
                    "rmse_delta": np.sqrt(other.sum() / games.sum()) - np.sqrt(margin.sum() / games.sum()),
                    "rmse_low": np.quantile(rmse, 0.025),
                    "rmse_high": np.quantile(rmse, 0.975),
                }
            )
    return pd.DataFrame(rows)


def run():
    with (
        duckdb.connect(str(paths.GOLD_DB), read_only=True, config={"threads": 4}) as con,
        threadpool_limits(1, user_api="blas"),
    ):
        result = measure(seasons(con), lambda year: informed.playoffs(con, year))
        table = publication(result)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(OUTPUT, index=False)
    print(f"{len(table):,} valoraciones en {OUTPUT}")
    print(pd.DataFrame(result.published).to_string())
    print(compare(result.scores).to_string(index=False))


if __name__ == "__main__":
    run()
