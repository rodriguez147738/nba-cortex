"""Silver · series de playoffs y campeones (1947-2026) a partir de silver.games.

Una serie = (temporada, pareja de franquicias). La ronda se deduce del cuadro hacia atrás:
la profundidad de una serie es 1 + la de la siguiente serie que juega su ganador; las Finales
(profundidad 0) son la serie cuyo ganador ya no vuelve a jugar. Así funciona en todas las eras
(rondas con bye, 1ª ronda al mejor de 3/5, desempates de 1950-1956...).
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.common import paths

ROUND_NAMES = {0: "Finals", 1: "Conference Finals", 2: "Conference Semifinals", 3: "First Round"}


def series_from_games(games: pd.DataFrame) -> pd.DataFrame:
    """games: season, game_date, home_franchise_id, away_franchise_id, home_team_abbr, away_team_abbr, home_win."""
    g = games.copy()
    g["winner_fid"] = g["home_franchise_id"].where(g["home_win"], g["away_franchise_id"])
    g["pair"] = [tuple(sorted(p)) for p in zip(g["home_franchise_id"], g["away_franchise_id"])]
    abbr = pd.concat([
        g[["season", "home_franchise_id", "home_team_abbr"]].set_axis(["season", "fid", "abbr"], axis=1),
        g[["season", "away_franchise_id", "away_team_abbr"]].set_axis(["season", "fid", "abbr"], axis=1),
    ]).drop_duplicates(["season", "fid"]).set_index(["season", "fid"])["abbr"]

    rows = []
    for (season, pair), grp in g.groupby(["season", "pair"]):
        a, b = pair
        wins_a, wins_b = int((grp["winner_fid"] == a).sum()), int((grp["winner_fid"] == b).sum())
        if wins_a == wins_b:  # imposible en una serie; en un empate el ganador es el del último partido
            last = grp.sort_values("game_date").iloc[-1]["winner_fid"]
            wins_a, wins_b = (wins_a + 0.5, wins_b) if last == a else (wins_a, wins_b + 0.5)
        (w, wn), (lo, ln) = sorted([(a, wins_a), (b, wins_b)], key=lambda x: -x[1])
        rows.append({
            "season": int(season), "winner_franchise_id": int(w), "loser_franchise_id": int(lo),
            "winner_abbr": abbr.get((season, w)), "loser_abbr": abbr.get((season, lo)),
            "winner_wins": int(wn), "loser_wins": int(ln), "games": len(grp),
            "start_date": grp["game_date"].min(), "end_date": grp["game_date"].max(),
        })
    series = pd.DataFrame(rows)
    return pd.concat([_assign_rounds(s) for _, s in series.groupby("season")], ignore_index=True)


def _assign_rounds(s: pd.DataFrame) -> pd.DataFrame:
    s = s.sort_values("end_date").reset_index(drop=True)
    depth: dict[int, int] = {}
    for i in reversed(range(len(s))):
        winner, end = s.at[i, "winner_franchise_id"], s.at[i, "end_date"]
        nxt = s[(s.index > i) & (s["start_date"] >= end)
                & ((s["winner_franchise_id"] == winner) | (s["loser_franchise_id"] == winner))]
        depth[i] = depth[nxt.index[0]] + 1 if len(nxt) else 0
    s["depth_from_finals"] = s.index.map(depth)
    n_rounds = s["depth_from_finals"].max() + 1
    # La Final es la última serie en terminar. Otra serie cuyo ganador no vuelve a jugar solo es posible en
    # formatos de liguilla (playoffs de 1954): se etiqueta como Round Robin de la primera ronda.
    finals_idx = s["end_date"].idxmax()
    round_robin = (s["depth_from_finals"] == 0) & (s.index != finals_idx)
    s.loc[round_robin, "depth_from_finals"] = n_rounds - 1
    s["round_num"] = n_rounds - s["depth_from_finals"]
    s["round_name"] = s["depth_from_finals"].map(lambda d: ROUND_NAMES.get(d, "Preliminary Round"))
    s.loc[round_robin, "round_name"] = "Round Robin"
    s["series_result"] = s["winner_wins"].astype(str) + "-" + s["loser_wins"].astype(str)
    s["series_id"] = s["season"].astype(str) + "-R" + s["round_num"].astype(str) + "-" + s["winner_abbr"] + "-" + s["loser_abbr"]
    return s


def build_playoff_series(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    games = con.execute(
        "SELECT season, game_date, home_franchise_id, away_franchise_id, home_team_abbr, away_team_abbr, home_win "
        "FROM silver_games WHERE season_type = 'playoffs'"
    ).df()
    s = series_from_games(games)
    cols = ["series_id", "season", "round_num", "round_name", "depth_from_finals", "winner_abbr", "loser_abbr",
            "winner_franchise_id", "loser_franchise_id", "winner_wins", "loser_wins", "series_result", "games",
            "start_date", "end_date"]
    return s[cols].sort_values(["season", "round_num", "end_date"]).reset_index(drop=True)


def build_champions(series: pd.DataFrame) -> pd.DataFrame:
    finals = series[series["depth_from_finals"] == 0].rename(columns={
        "winner_abbr": "champion_abbr", "loser_abbr": "runner_up_abbr",
        "winner_franchise_id": "champion_franchise_id", "loser_franchise_id": "runner_up_franchise_id",
        "series_result": "finals_result", "end_date": "finals_end_date",
    })
    ref = pd.read_csv(paths.REFERENCE_DIR / "nba_champions_reference.csv")
    finals = finals.merge(ref.rename(columns={"champion": "ref_champion", "runner_up": "ref_runner_up", "result": "ref_result"}),
                          on="season", how="left")
    finals["verified_vs_reference"] = (
        (finals["champion_abbr"] == finals["ref_champion"]) & (finals["runner_up_abbr"] == finals["ref_runner_up"])
        & (finals["finals_result"] == finals["ref_result"])
    ).astype("boolean")
    # Temporadas sin referencia (la más reciente): ni verificada ni fallida
    finals.loc[finals["ref_champion"].isna(), "verified_vs_reference"] = pd.NA
    return finals[["season", "champion_abbr", "runner_up_abbr", "champion_franchise_id", "runner_up_franchise_id",
                   "finals_result", "finals_end_date", "verified_vs_reference"]].reset_index(drop=True)
