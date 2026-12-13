"""Probabilidad de victoria local. Regenerar con `python -m src.ml.game_model`.

La logística es la referencia fijada de antemano para el Parquet. XGBoost se
evalúa en los mismos cortes, sin seleccionar el modelo con resultados futuros.
"""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from xgboost import XGBClassifier

from src.common import paths
from src.ml.schemas import GAME_PREDICTIONS

OUTPUT = paths.DATA_DIR / "ml" / "game_model" / "predictions.parquet"
MODEL_VERSION = "game-logit-v1"
SEED = 42
KEYS = ["game_id", "season", "season_type", "home_franchise_id", "away_franchise_id"]
ABSENCES = ["injury_illness", "suspension", "personal", "not_with_team"]
MODELS = ["Logística", "XGBoost"]

# Diferencias local - visitante. La constante de la logística y el nivel
# base de XGBoost recogen la ventaja de jugar en casa.
DIFFERENCES = {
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
FEATURES = {**DIFFERENCES, "playoffs": "Partido de playoffs", "era": "Época"}

# RANGE excluye el día entero, incluso si hay dos partidos en la misma
# fecha. Las bajas y el descanso siguen el calendario entre fases. Las
# estadísticas de juego se acumulan por separado para regular y playoffs.
_HISTORY = """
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
), box AS (
    SELECT t.game_id, t.season, t.season_type, t.game_date, t.franchise_id,
           t.is_home, d.era, d.season_complete, p.last_margin,
           CASE WHEN d.era >= 3 THEN coalesce(a.missing, 0) ELSE 0 END AS missing,
           CASE WHEN t.season_type = 'playoffs' THEN pts - opp_pts END AS po_diff,
           CASE WHEN t.season_type = 'regular' THEN pts - opp_pts END AS diff,
           CASE WHEN t.season_type = 'regular' THEN t.win::int - 0.5 END AS won,
           fg / nullif(fga, 0) AS shooting, trb, ast,
           CASE WHEN d.era >= 1 THEN stl + blk END AS stops,
           CASE WHEN d.era >= 1 AND t.season >= 1978 THEN tov END AS turnovers,
           CASE WHEN d.era >= 2 THEN fg3 END AS threes
    FROM fact_team_game t JOIN dim_season d USING (season)
    LEFT JOIN absent a USING (game_id, franchise_id)
    LEFT JOIN previous p USING (season, franchise_id)
)
SELECT game_id, is_home, era, season_complete,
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


def game_features(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Construye una fila prepartido. Solo home_win actúa como etiqueta.

    Diez partidos de referencia suavizan el margen y el balance al inicio
    de cada fase. Sin cobertura del box score se anula la diferencia.
    """
    games = con.execute("""
        SELECT game_id, season, season_type, game_date, home_franchise_id, away_franchise_id,
               home_team_abbr, away_team_abbr, home_pts, away_pts, home_win
        FROM fact_game ORDER BY season, game_date, game_id
    """).df().set_index("game_id")
    history = con.execute(_HISTORY, [ABSENCES]).df().set_index("game_id")
    history["rest"] = history.days.fillna(4).clip(1, 4) - 1
    history["back_to_back"] = history.rest.eq(0).astype(int)
    neutral = ["margin", "balance", "prior", "po_margin", "absences"]
    history[neutral] = history[neutral].fillna(0)
    home = history.loc[history.is_home].loc[games.index]
    away = history.loc[~history.is_home].loc[games.index]
    games["playoffs"] = games.season_type.eq("playoffs").astype(int)
    delta = (home[list(DIFFERENCES)] - away[list(DIFFERENCES)]).fillna(0)
    return pd.concat([games, home[["era", "season_complete"]], delta], axis=1).reset_index()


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
        output = self.games[KEYS].assign(
            p_home_win=self.games[MODELS[0]].fillna(0.5), model_version=MODEL_VERSION
        )
        return GAME_PREDICTIONS.validate(output)

    def metrics(self) -> pd.DataFrame:
        rows = []
        for era, group in self.scored.groupby("era"):
            row = {"Época": f"E{era}", "Partidos": len(group)}
            for name in MODELS:
                row[f"Brier · {name}"] = brier_score_loss(group.home_win, group[name])
                row[f"Log-loss · {name}"] = log_loss(group.home_win, group[name], labels=[False, True])
            rows.append(row)
        return pd.DataFrame(rows).set_index("Época")


def evaluate(games: pd.DataFrame) -> Evaluation:
    """Reajusta ambos modelos y el escalador antes de cada temporada."""
    results = games.copy()
    results[MODELS] = np.nan
    x = games[list(FEATURES)].to_numpy(dtype=float)
    importance = pd.DataFrame()
    importance_season = None
    with threadpool_limits(limits=1, user_api="blas"):
        for season in sorted(games.season.unique()):
            train = games.season.lt(season) & games.season_complete
            test = games.season.eq(season)
            if not train.any():
                continue
            y = games.loc[train, "home_win"].astype(int)
            logistic = make_pipeline(StandardScaler(), LogisticRegression(random_state=SEED, max_iter=500))
            boosted = XGBClassifier(
                random_state=SEED, n_jobs=2, tree_method="hist", n_estimators=80,
                learning_rate=0.07, max_depth=3, min_child_weight=20,
            )
            for name, model in zip(MODELS, (logistic, boosted), strict=True):
                model.fit(x[train], y)
                results.loc[test, name] = model.predict_proba(x[test])[:, 1]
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
