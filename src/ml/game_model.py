"""Probabilidad de victoria local. Regenerar con `python -m src.ml.game_model`.

La logística es la referencia fijada de antemano para el Parquet. XGBoost se
evalúa en los mismos cortes, sin seleccionar el modelo con resultados futuros.
"""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from scipy.special import expit, logit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from xgboost import XGBClassifier

from src.common import paths
from src.ml.game_context import ABSENCES, TEAM_GAMES_AS_OF, rotation_snapshots, schedule_strength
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
V2_FEATURES = {
    "margin": "Margen en liga regular",
    "balance": "Balance de victorias",
    "prior": "Margen de la campaña anterior",
    "po_margin": "Margen en playoffs",
    "rest": "Días de descanso",
    "back_to_back": "Jugó ayer",
    "absences": "Bajas conocidas",
    "shooting": "Acierto de campo",
    "rebounds": "Rebotes",
    "assists": "Asistencias",
    "stops": "Robos y tapones",
    "turnovers": "Pérdidas",
    "threes": "Triples anotados",
}
BLOCKS = {
    "Bajas ponderadas": {"missing_impact": "Impacto de las bajas"},
    "Rotación disponible": {"rotation": "Rotación disponible"},
    "SRS": {"srs": "SRS regularizado"},
    "Ratings": {"off_rtg": "Ataque por 100 posesiones", "def_rtg": "Defensa por 100 posesiones"},
    "Forma reciente": {"recent_margin": "Margen últimos 10 de liga"},
}
FEATURES = {**V2_FEATURES, **{key: label for block in BLOCKS.values() for key, label in block.items()}}

# RANGE excluye el día entero, incluso si hay dos partidos en la misma
# fecha. Las bajas y el descanso siguen el calendario entre fases. Las
# estadísticas de juego se acumulan por separado para regular y playoffs.
_HISTORY = f"""
WITH prior_boxes AS ({TEAM_GAMES_AS_OF}), absent AS (
    SELECT game_id, franchise_id, count(*) AS missing
    FROM fact_player_game_absence
    WHERE category IN (SELECT unnest(?))
    GROUP BY game_id, franchise_id
), previous AS (
    SELECT season + 1 AS season, franchise_id, avg(pts - opp_pts) AS last_margin
    FROM fact_team_game JOIN dim_season USING (season)
    WHERE season_complete AND season_type = 'regular'
    GROUP BY season, franchise_id
), possessions AS (
    SELECT game_id, avg(fga + 0.44 * fta - orb + tov) AS poss
    FROM prior_boxes WHERE season_type = 'regular'
    GROUP BY game_id HAVING count(fga + 0.44 * fta - orb + tov) = 2 AND poss > 0
), box AS (
    SELECT t.game_id, t.season, t.season_type, t.game_date, t.franchise_id,
           t.is_home, d.era, d.season_complete, p.last_margin, poss, pts, opp_pts,
           CASE WHEN d.era >= 3 THEN coalesce(a.missing, 0) ELSE 0 END AS missing,
           CASE WHEN t.season_type = 'playoffs' THEN pts - opp_pts END AS po_diff,
           CASE WHEN t.season_type = 'regular' THEN pts - opp_pts END AS diff,
           CASE WHEN t.season_type = 'regular' THEN t.win::int - 0.5 END AS won,
           fg / nullif(fga, 0) AS shooting, trb, ast,
           CASE WHEN d.era >= 1 THEN stl + blk END AS stops,
           CASE WHEN d.era >= 1 AND t.season >= 1978 THEN tov END AS turnovers,
           CASE WHEN d.era >= 2 THEN fg3 END AS threes
    FROM prior_boxes t JOIN dim_season d USING (season)
    LEFT JOIN absent a USING (game_id, franchise_id)
    LEFT JOIN previous p USING (season, franchise_id)
    LEFT JOIN possessions USING (game_id)
)
SELECT game_id, franchise_id, is_home, era, season_complete,
       last_value(game_id) OVER w AS previous_game_id,
       100 * sum(pts) FILTER (WHERE poss IS NOT NULL) OVER w / sum(poss) OVER w AS off_rtg,
       100 * sum(opp_pts) FILTER (WHERE poss IS NOT NULL) OVER w / sum(poss) OVER w AS def_rtg,
       sum(diff) OVER w / (count(diff) OVER w + 10) AS margin,
       sum(won) OVER w / (count(won) OVER w + 10) AS balance,
       last_margin * 10 / (count(diff) OVER w + 10) AS prior,
       sum(po_diff) OVER w / (count(po_diff) OVER w + 10) AS po_margin,
       date_diff('day', max(game_date) OVER w, game_date) AS days,
       last_value(missing) OVER w AS absences,
       avg(shooting) FILTER (season_type = 'regular') OVER w AS shooting,
       avg(trb) FILTER (season_type = 'regular') OVER w AS rebounds,
       avg(ast) FILTER (season_type = 'regular') OVER w AS assists,
       avg(stops) FILTER (season_type = 'regular') OVER w AS stops,
       avg(turnovers) FILTER (season_type = 'regular') OVER w AS turnovers,
       avg(threes) FILTER (season_type = 'regular') OVER w AS threes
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


def game_features(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Construye una fila prepartido con información anterior al día del encuentro.

    Diez partidos de referencia suavizan el margen y el balance al inicio
    de cada fase. Sin cobertura del box score se anula la diferencia.
    """
    games = con.execute("""
        SELECT game_id, season, season_type, game_date, home_franchise_id, away_franchise_id,
               home_team_abbr, away_team_abbr, home_pts, away_pts, home_win
        FROM fact_game ORDER BY season, game_date, game_id
    """).df().set_index("game_id")
    history = con.execute(_HISTORY, [ABSENCES]).df()
    snapshots = rotation_snapshots(con).rename(columns={"game_id": "previous_game_id"})
    history = history.merge(
        snapshots, on=["previous_game_id", "franchise_id"], how="left", validate="many_to_one"
    ).set_index("game_id")
    history["rest"] = history.days.fillna(4).clip(1, 4) - 1
    history["back_to_back"] = history.rest.eq(0).astype(int)
    neutral = ["margin", "balance", "prior", "po_margin", "absences", "missing_impact"]
    history[neutral] = history[neutral].fillna(0)
    home = history.loc[history.is_home].loc[games.index]
    away = history.loc[~history.is_home].loc[games.index]
    schedule = schedule_strength(games)
    columns = [key for key in FEATURES if key not in schedule]
    delta = (home[columns] - away[columns]).fillna(0).join(schedule)
    games = pd.concat([games, home[["era", "season_complete"]], delta], axis=1).reset_index()
    games["neutral"] = games.season.eq(2020) & games.game_date.ge(BUBBLE_START)
    games["home_rate"] = _home_rate(games)
    return games


def _predict(model, differences: np.ndarray, home_rate: np.ndarray) -> np.ndarray:
    """Separa la fuerza del cruce de la ventaja histórica aprendida por el modelo.

    La semidiferencia de los logits en ambos sentidos elimina el término
    común. En sede neutral queda solo la fuerza relativa, incluso en XGBoost.
    """
    def margin(x):
        if isinstance(model, XGBClassifier):
            return model.predict(x, output_margin=True).astype(float)
        return model.decision_function(x)

    strength = (margin(differences) - margin(-differences)) / 2
    return expit(strength + logit(home_rate))


@dataclass
class Evaluation:
    games: pd.DataFrame
    importance: pd.DataFrame
    importance_season: int

    @property
    def scored(self) -> pd.DataFrame:
        return self.games.loc[self.games.season_complete & self.games[MODELS[0]].notna()]

    def predictions(self) -> pd.DataFrame:
        # La primera temporada carece de historia para entrenar.
        probability = self.games[MODELS[0]]
        output = self.games[KEYS].assign(
            p_home_win=probability.fillna(0.5), model_version=np.where(probability.isna(), NO_HISTORY, MODEL_VERSION)
        )
        return GAME_PREDICTIONS.validate(output)

    def metrics(self) -> pd.DataFrame:
        rows = []
        for era, group in self.scored.groupby("era"):
            for name in [BASELINE, *MODELS]:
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


def block_predictions(result: Evaluation) -> pd.DataFrame:
    """Reentrena v2 y cada ampliación por separado para comparar la logística en las mismas fechas."""
    games = result.games
    variants = {"v2": {}, **BLOCKS}
    predictions = pd.DataFrame(index=games.index, columns=list(variants), dtype=float)
    with threadpool_limits(limits=1, user_api="blas"):
        for name, block in variants.items():
            x = games[[*V2_FEATURES, *block]].to_numpy(dtype=float)
            for _, train, test in _folds(games):
                if not games.loc[test, "season_complete"].all():
                    continue
                model = _logistic().fit(x[train], games.loc[train, "home_win"].astype(int))
                predictions.loc[test, name] = _predict(model, x[test], games.loc[test, "home_rate"].to_numpy())
    predictions["v3.1 completa"] = games[MODELS[0]]
    return predictions.loc[result.scored.index]


def evaluate(games: pd.DataFrame) -> Evaluation:
    """Reajusta ambos modelos y el escalador antes de cada temporada."""
    results = games.copy()
    results[[BASELINE, *MODELS]] = np.nan
    x = games[list(FEATURES)].to_numpy(dtype=float)
    importance = pd.DataFrame()
    importance_season = None
    with threadpool_limits(limits=1, user_api="blas"):
        for season, train, test in _folds(games):
            y = games.loc[train, "home_win"].astype(int)
            results.loc[test, BASELINE] = y.mean()
            home_rate = games.loc[test, "home_rate"].to_numpy(dtype=float)
            logistic = _logistic()
            boosted = XGBClassifier(
                random_state=SEED, n_jobs=2, tree_method="hist", n_estimators=80,
                learning_rate=0.07, max_depth=3, min_child_weight=20,
            )
            for name, model in zip(MODELS, (logistic, boosted), strict=True):
                model.fit(x[train], y)
                results.loc[test, name] = _predict(model, x[test], home_rate)
            if games.loc[test, "season_complete"].all():
                importance_season = season
                importance = pd.DataFrame({
                    "Logística": np.abs(logistic[-1].coef_[0]),
                    "XGBoost": boosted.feature_importances_,
                }, index=list(FEATURES.values()))
    if importance_season is None:
        raise ValueError("Se necesitan dos temporadas completas para la validación temporal.")
    return Evaluation(results, importance, importance_season)


def run() -> Evaluation:
    """Lee Gold en modo de solo lectura y guarda el contrato F1."""
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as con:
        games = game_features(con)
    result = evaluate(games)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    result.predictions().to_parquet(OUTPUT, index=False)
    return result


if __name__ == "__main__":
    print(run().metrics().to_string())
