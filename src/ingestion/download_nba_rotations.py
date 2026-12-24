"""
Capa Bronze - Rotación oficial y posesiones oficiales de cada partido de playoffs y play-in vía nba_api (stats.nba.com).

Por partido, dos consultas:
  - GameRotation: cada entrada y salida de cada jugador (en décimas de segundo desde el inicio del partido), con sus
    puntos y su +/- en ese rato. Es la rotación de la NBA, independiente del jugada a jugada.
  - BoxScoreAdvancedV3: las posesiones oficiales de cada equipo (la V2 ya no devuelve datos).

Los partidos salen de `Games.csv` de Eoin (Bronze). Cada respuesta se guarda tal cual en `_cache/` (JSON por partido;
la descarga se puede cortar y retomar) y al final se combinan en dos parquet:
  - game_rotation.parquet: una fila por entrada de un jugador (game_id, team_id, person_id, in/out en décimas, pts, pt_diff)
  - team_possessions.parquet: una fila por equipo y partido (game_id, team_id, possessions, pace, minutes)
y un `download_status.parquet` con lo que devolvió cada consulta (ok, vacía o error).

Uso:  python -m src.ingestion.download_nba_rotations [--out DIR] [--cache-dir DIR] [--first 1997] [--last 2026]
"""
from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from pathlib import Path

import duckdb
import pandas as pd

from src.common import paths

GAMES_CSV = paths.EOIN / "Games.csv"
OUT_DIR = paths.NBA_API_GAMES
GAME_TYPES = ("Playoffs", "Play-in Tournament")
PAUSE = 1.0  # segundos entre consultas: stats.nba.com corta si se le pide demasiado rápido
ROTATION_COLS = ["game_id", "team_id", "person_id", "player_first", "player_last", "in_time_real", "out_time_real",
                 "player_pts", "pt_diff", "usg_pct"]
POSSESSION_COLS = ["game_id", "team_id", "team_tricode", "is_home", "minutes", "possessions", "pace"]


def season_of(game_id: str) -> int:
    """Temporada (año de cierre) de un ID de partido de la NBA: "0049600044" → 1997, "0042200103" → 2023."""
    start = int(game_id[3:5])
    return (1900 if start >= 46 else 2000) + start + 1


def game_ids(games_csv: Path = GAMES_CSV, first: int = 1997, last: int = 2026) -> list[str]:
    """IDs de los partidos de playoffs y play-in de las temporadas [first, last], de Games.csv de Eoin."""
    rows = duckdb.connect().execute("""SELECT DISTINCT lpad(CAST(gameId AS VARCHAR), 10, '0') AS game_id
                                       FROM read_csv_auto(?) WHERE list_contains(?, gameType) ORDER BY 1""",
                                    [games_csv.as_posix(), list(GAME_TYPES)]).fetchall()
    return [g for (g,) in rows if first <= season_of(g) <= last]


def parse_rotation(data: dict) -> pd.DataFrame:
    """Respuesta de GameRotation → una fila por entrada de un jugador (los dos equipos)."""
    frames = [pd.DataFrame(rs["rowSet"], columns=[h.lower() for h in rs["headers"]])
              for rs in data.get("resultSets", []) if rs.get("name") in ("AwayTeam", "HomeTeam")]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=ROTATION_COLS)
    out = pd.concat(frames, ignore_index=True)[ROTATION_COLS]
    return out.astype({"team_id": "int64", "person_id": "int64", "in_time_real": "float64", "out_time_real": "float64",
                       "pt_diff": "float64"})


def parse_possessions(data: dict) -> pd.DataFrame:
    """Respuesta de BoxScoreAdvancedV3 → una fila por equipo con sus posesiones oficiales."""
    box = data.get("boxScoreAdvanced") or {}
    rows = []
    for side in ("homeTeam", "awayTeam"):
        team = box.get(side) or {}
        stats = team.get("statistics") or {}
        if not team.get("teamId") or stats.get("possessions") is None:
            continue
        rows.append({"game_id": box.get("gameId"), "team_id": int(team["teamId"]), "team_tricode": team.get("teamTricode"),
                     "is_home": side == "homeTeam", "minutes": stats.get("minutes"),
                     "possessions": float(stats["possessions"]), "pace": stats.get("pace")})
    return pd.DataFrame(rows, columns=POSSESSION_COLS)


def _fetch(kind: str, game_id: str) -> dict:
    from nba_api.stats.endpoints import boxscoreadvancedv3, gamerotation  # import tardío: los tests no lo necesitan
    if kind == "rotation":
        return gamerotation.GameRotation(game_id=game_id, league_id="00", timeout=60).get_dict()
    return boxscoreadvancedv3.BoxScoreAdvancedV3(game_id=game_id, timeout=60).get_dict()


def cached(cache: Path, kind: str, game_id: str, fetch: Callable[[str, str], dict] = _fetch,
           retries: int = 3, pause: float = PAUSE) -> tuple[dict | None, str]:
    """La respuesta de una consulta, de la caché o descargada (y guardada). Devuelve (respuesta, estado). Se escribe
    en un fichero temporal que luego se renombra, para que un corte no deje en la caché un JSON a medias; uno que no
    se pueda leer se vuelve a descargar."""
    path = cache / kind / f"{game_id}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8")), "cache"
        except ValueError:
            path.unlink()
    error = ""
    for attempt in range(1, retries + 1):
        try:
            time.sleep(pause)
            data = fetch(kind, game_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(path)
            return data, "descargado"
        except Exception as exc:  # noqa: BLE001 - la API falla de muchas formas (timeout, JSON vacío, 429...)
            error = f"{type(exc).__name__}: {str(exc)[:200]}"
            time.sleep(pause * 5 * attempt)
    return None, f"error: {error}"


def download(ids: list[str], out: Path, cache: Path, fetch: Callable[[str, str], dict] = _fetch,
             pause: float = PAUSE) -> dict[str, pd.DataFrame]:
    """Descarga (o lee de la caché) las dos consultas de cada partido y escribe los tres parquet en `out`."""
    rotations, possessions, status = [], [], []
    for n, gid in enumerate(ids, 1):
        for kind, parse, store in (("rotation", parse_rotation, rotations), ("advanced", parse_possessions, possessions)):
            data, how = cached(cache, kind, gid, fetch, pause=pause)
            df = parse(data) if data is not None else pd.DataFrame()
            if not df.empty:
                store.append(df)
            status.append({"game_id": gid, "kind": kind, "status": how if data is None or not df.empty else "vacía",
                           "rows": len(df)})
        if n % 50 == 0 or n == len(ids):
            print(f"  {n}/{len(ids)} partidos", flush=True)
    out.mkdir(parents=True, exist_ok=True)
    result = {"game_rotation": pd.concat(rotations, ignore_index=True) if rotations else pd.DataFrame(columns=ROTATION_COLS),
              "team_possessions": (pd.concat(possessions, ignore_index=True) if possessions
                                   else pd.DataFrame(columns=POSSESSION_COLS)),
              "download_status": pd.DataFrame(status)}
    for name, df in result.items():
        df.to_parquet(out / f"{name}.parquet", index=False)
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="carpeta de los parquet (por defecto, Bronze)")
    parser.add_argument("--cache-dir", type=Path, default=None, help="caché de respuestas (por defecto, OUT/_cache)")
    parser.add_argument("--first", type=int, default=1997, help="primera temporada (año de cierre)")
    parser.add_argument("--last", type=int, default=2026, help="última temporada (año de cierre)")
    args = parser.parse_args(argv)
    ids = game_ids(GAMES_CSV, args.first, args.last)
    cache = args.cache_dir or args.out / "_cache"
    print(f"{len(ids)} partidos de playoffs y play-in ({args.first}-{args.last}) -> {args.out}", flush=True)
    result = download(ids, args.out, cache)
    print(result["download_status"].groupby(["kind", "status"]).size().to_string())


if __name__ == "__main__":
    main()
