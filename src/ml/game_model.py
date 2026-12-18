"""Probabilidad de victoria local. Regenerar con `python -m src.ml.game_model`.

La logística genera el Parquet. El notebook puede añadir XGBoost como referencia.
"""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import expit, logit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from src.common import paths
from src.ml.game_context import ABSENCES, rotation_snapshots, schedule_strength
from src.ml.schemas import GAME_PREDICTIONS, MODEL_VERSION, NO_HISTORY

OUTPUT = paths.DATA_DIR / "ml" / "game_model" / "predictions.parquet"
# Gold no distingue la sede neutral. Toda la reanudación de 2020 se jugó en la burbuja.
BUBBLE_START = pd.Timestamp("2020-07-30")
PREVIOUS_SEASON_WEIGHT = 0.25
SEED = 42
KEYS = ["game_id", "season", "season_type", "home_franchise_id", "away_franchise_id"]
MODELS = ["Logística", "XGBoost"]
BASELINE = "Tasa histórica"

# Solo diferencias local - visitante. Intercambiar los equipos equivale a negar el vector.
FEATURES = {
    "srs": "SRS regularizado",
    "balance": "Balance de victorias",
    "prior": "Margen de la campaña anterior",
    "po_margin": "Margen en playoffs",
    "rest": "Días de descanso",
    "back_to_back": "Jugó ayer",
    "absences": "Bajas conocidas",
    "rotation": "Rotación disponible",
    "recent_margin": "Margen últimos 10 de liga",
}

# RANGE excluye el día entero, incluso si hay dos partidos en la misma
# fecha. Las bajas y el descanso siguen el calendario entre fases. Las
# estadísticas de juego se acumulan por separado para regular y playoffs.
_TEAM_CONTEXT = """
WITH absent AS (
    SELECT game_id, franchise_id, count(*) AS missing
    FROM fact_player_game_absence
    WHERE category IN (SELECT unnest(?))
    GROUP BY game_id, franchise_id
), previous AS (
    SELECT season + 1 AS season, franchise_id, avg(pts - opp_pts) AS last_margin
    FROM fact_team_game JOIN dim_season USING (season)
    WHERE season_complete AND season_type = 'regular'
    GROUP BY season, franchise_id
)
"""

_HISTORY = _TEAM_CONTEXT + """, box AS (
    SELECT t.game_id, t.season, t.game_date::DATE AS game_date, t.franchise_id,
           t.is_home, d.era, d.season_complete, p.last_margin,
           CASE WHEN d.era >= 3 THEN coalesce(a.missing, 0) ELSE 0 END AS missing,
           CASE WHEN t.season_type = 'playoffs' THEN pts - opp_pts END AS po_diff,
           CASE WHEN t.season_type = 'regular' THEN t.win::int - 0.5 END AS won
    FROM fact_team_game t JOIN dim_season d USING (season)
    LEFT JOIN absent a USING (game_id, franchise_id)
    LEFT JOIN previous p USING (season, franchise_id)
)
SELECT game_id, franchise_id, is_home, era, season_complete,
       last_value(game_id ORDER BY game_date, game_id) OVER w AS previous_game_id,
       sum(won) OVER w / (count(won) OVER w + 10) AS balance,
       last_margin * 10 / (count(won) OVER w + 10) AS prior,
       sum(po_diff) OVER w / (count(po_diff) OVER w + 10) AS po_margin,
       date_diff('day', max(game_date) OVER w, game_date) AS days,
       last_value(missing ORDER BY game_date, game_id) OVER w AS absences
FROM box
WINDOW w AS (PARTITION BY season, franchise_id ORDER BY game_date
             RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 1 DAY PRECEDING)
"""


def _home_rate(games: pd.DataFrame) -> pd.Series:
    """Tasa local de liga antes de cada fecha, sin partidos en sede neutral.

    La regular anterior aporta un cuarto de su muestra. Tras un cuarto de
    temporada, la campaña actual ya pesa aproximadamente igual que la previa.
    Una victoria y una derrota de partida evitan log-odds infinitos.
    """
    regular = games.season_type.eq("regular") & ~games.neutral
    wins = games.home_win.astype(float).where(regular)
    daily = wins.groupby([games.season, games.game_date]).agg(["sum", "count"])
    before = daily.groupby(level="season").cumsum() - daily
    # Las temporadas incompletas nunca aportan observaciones a campañas posteriores.
    totals = daily.groupby(level="season").sum()
    complete = games.groupby("season").season_complete.all()
    previous = totals.loc[complete].reindex(totals.index).ffill().shift().fillna(0)
    history = before.add(previous * PREVIOUS_SEASON_WEIGHT, level="season")
    rates = (history["sum"] + 1) / (history["count"] + 2)
    dates = pd.MultiIndex.from_frame(games[["season", "game_date"]])
    return pd.Series(rates.reindex(dates).to_numpy(dtype=float), index=games.index).mask(games.neutral, 0.5)


def game_features(con: duckdb.DuckDBPyConnection, *, rotations: pd.DataFrame | None = None) -> pd.DataFrame:
    """Construye una fila prepartido con información anterior al día del encuentro.

    Diez partidos de referencia suavizan el margen y el balance al inicio
    de cada fase. Para la rotación se usa la última lista observada.
    """
    games = con.execute("""
        SELECT game_id, season, season_type, game_date::DATE AS game_date,
               home_franchise_id, away_franchise_id,
               home_team_abbr, away_team_abbr, home_pts, away_pts, home_win
        FROM fact_game ORDER BY season, game_date, game_id
    """).df().set_index("game_id")
    history = con.execute(_HISTORY, [ABSENCES]).df()
    if rotations is None:
        rotations = rotation_snapshots(con)
    snapshots = rotations.rename(columns={"game_id": "previous_game_id"})
    history = history.merge(
        snapshots, on=["previous_game_id", "franchise_id"], how="left", validate="many_to_one"
    ).set_index("game_id")
    history["rest"] = history.days.fillna(4).clip(1, 4) - 1
    history["back_to_back"] = history.rest.eq(0).astype(int)
    zero_defaults = ["balance", "prior", "po_margin", "absences"]
    history[zero_defaults] = history[zero_defaults].fillna(0)
    home = history.loc[history.is_home].loc[games.index]
    away = history.loc[~history.is_home].loc[games.index]
    schedule = schedule_strength(games)
    columns = [key for key in FEATURES if key not in schedule]
    delta = (home[columns] - away[columns]).fillna(0).join(schedule)
    games = pd.concat([games, home[["era", "season_complete"]], delta], axis=1).reset_index()
    games["neutral"] = games.season.eq(2020) & games.game_date.ge(BUBBLE_START)
    games["home_rate"] = _home_rate(games)
    return games


def _fit_delta(logits: np.ndarray, wins: np.ndarray) -> float:
    """Intercepto de máxima verosimilitud para logits fijos fuera de muestra."""
    if not len(wins) or wins.min() == wins.max():
        # Sin las dos clases no existe un máximo finito.
        return 0.0
    target = wins.sum()
    return brentq(lambda delta: expit(logits + delta).sum() - target, -50, 50)


def _predict(model, differences: np.ndarray, home_rate: np.ndarray) -> np.ndarray:
    """Logit base sin calibrar. La semidiferencia aísla la fuerza simétrica."""
    def margin(x):
        if hasattr(model, "decision_function"):
            return model.decision_function(x)
        return model.predict(x, output_margin=True).astype(float)

    return (margin(differences) - margin(-differences)) / 2 + logit(home_rate)


@dataclass(frozen=True)
class SeasonFit:
    """Ajuste de v4 disponible antes del primer partido de la temporada."""

    model: Pipeline
    regular_delta: float
    playoff_delta: float


@dataclass
class Evaluation:
    games: pd.DataFrame
    importance: pd.DataFrame
    importance_season: int
    fits: dict[int, SeasonFit]

    @property
    def scored(self) -> pd.DataFrame:
        return self.games.loc[self.games.season_complete & self.games[MODELS[0]].notna()]

    def predictions(self) -> pd.DataFrame:
        # La primera temporada carece de historia para entrenar.
        first = self.games.season.eq(1947)
        probability = self.games[MODELS[0]]
        output = self.games[KEYS].assign(
            p_home_win=probability.mask(first, 0.5), model_version=np.where(first, NO_HISTORY, MODEL_VERSION)
        )
        return GAME_PREDICTIONS.validate(output)

    def metrics(self) -> pd.DataFrame:
        rows = []
        for era, group in self.scored.groupby("era"):
            for name in [BASELINE, *MODELS]:
                if name not in group:
                    continue
                rows.append({
                    "Época": f"E{era}", "Modelo": name, "Partidos": len(group),
                    "Brier": brier_score_loss(group.home_win, group[name]),
                    "Log-loss": log_loss(group.home_win, group[name], labels=[False, True]),
                })
        return pd.DataFrame(rows).set_index(["Época", "Modelo"])


def _folds(games: pd.DataFrame):
    for season in sorted(games.season.unique()):
        train = games.season.lt(season) & games.season_complete
        if train.any():
            yield season, train, games.season.eq(season)


def _logistic():
    return make_pipeline(StandardScaler(), LogisticRegression(random_state=SEED, max_iter=500))


def _boosted():
    from xgboost import XGBClassifier

    return XGBClassifier(
        random_state=SEED, n_jobs=2, tree_method="hist", n_estimators=80,
        learning_rate=0.07, max_depth=3, min_child_weight=20,
    )


def _walk_forward(games: pd.DataFrame, features: list[str], compare: bool) -> Evaluation:
    results = games.copy()
    models = {MODELS[0]: _logistic}
    if compare:
        models[MODELS[1]] = _boosted
    results[[BASELINE, *models, "delta", "base_logit"]] = np.nan
    x = games[features].to_numpy(dtype=float)
    wins = games.home_win.to_numpy(dtype=float)
    regular = games.season_type.eq("regular").to_numpy()
    playoffs = games.season_type.eq("playoffs").to_numpy()
    neutral = games.neutral.to_numpy()
    # Guardar los logits originales evita volver a calibrar un pronóstico ya corregido.
    raw = {name: np.full(len(games), np.nan) for name in models}
    fits = {}
    importance_season = None
    with threadpool_limits(limits=1, user_api="blas"):
        for season, train, test in _folds(games):
            results.loc[test, BASELINE] = wins[train].mean()
            previous = np.sort(games.loc[train, "season"].unique())[-20:]
            history = games.season.isin(previous).to_numpy() & ~neutral
            home_rate = games.loc[test, "home_rate"].to_numpy(dtype=float)
            coefficients = {}
            for name, factory in models.items():
                logits = raw[name]
                valid = history & np.isfinite(logits)
                league = valid & regular
                postseason = valid & playoffs
                regular_delta = _fit_delta(logits[league], wins[league])
                playoff_delta = _fit_delta(logits[postseason], wins[postseason])
                # Play-in comparte el ajuste de regular, pero no participa en su estimación.
                delta = np.where(playoffs[test], playoff_delta, regular_delta)
                delta[neutral[test]] = 0
                model = factory().fit(x[train], wins[train])
                logits[test] = _predict(model, x[test], home_rate)
                results.loc[test, name] = expit(logits[test] + delta)
                if name == MODELS[0]:
                    results.loc[test, "base_logit"] = logits[test]
                    results.loc[test, "delta"] = delta
                    fits[season] = SeasonFit(model, regular_delta, playoff_delta)
                    coefficients[name] = model[-1].coef_[0]
                else:
                    coefficients[name] = model.feature_importances_
            if games.loc[test, "season_complete"].all():
                importance_season = season
                importance = pd.DataFrame(coefficients, index=[FEATURES[key] for key in features])
    if importance_season is None:
        raise ValueError("Se necesitan dos temporadas completas para la validación temporal.")
    return Evaluation(results, importance, importance_season, fits)


def evaluate(games: pd.DataFrame, *, compare: bool = False) -> Evaluation:
    """Reajusta modelos, escalador y correcciones por fase antes de cada temporada."""
    return _walk_forward(games, list(FEATURES), compare)


def block_predictions(result: Evaluation) -> pd.DataFrame:
    """Retira un bloque cada vez y reajusta la logística en los mismos cortes."""
    games = result.games
    predictions = pd.DataFrame({"Sin ajuste δ": expit(games.base_logit)})
    for feature in ("srs", "rotation", "recent_margin", "po_margin"):
        remaining = [key for key in FEATURES if key != feature]
        reduced = _walk_forward(games, remaining, compare=False)
        predictions[f"Sin {feature}"] = reduced.games[MODELS[0]]
    predictions["v4"] = games[MODELS[0]]
    return predictions.loc[result.scored.index]


def run(*, compare: bool = False) -> Evaluation:
    """Lee Gold en modo de solo lectura y guarda el contrato F1."""
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        games = game_features(con)
    result = evaluate(games, compare=compare)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    result.predictions().to_parquet(OUTPUT, index=False)
    return result


if __name__ == "__main__":
    print(run().metrics().to_string())
