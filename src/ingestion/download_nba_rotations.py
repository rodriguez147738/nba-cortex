"""
Capa Bronze - Rotación oficial y posesiones oficiales de cada partido de playoffs y play-in vía nba_api (stats.nba.com).

Por partido, dos consultas:
  - GameRotation: cada entrada y salida de cada jugador (en décimas de segundo desde el inicio del partido), con sus
    puntos y su +/- en ese rato. Es la rotación de la NBA, independiente del jugada a jugada.
  - BoxScoreAdvancedV3: las posesiones oficiales de cada equipo (la V2 ya no devuelve datos).

Los partidos salen de `Games.csv` de Eoin (Bronze). Cada respuesta se guarda tal cual en `_cache/` (JSON por partido;
la descarga se puede cortar y retomar; una respuesta vacía no se guarda, para volver a pedirla) y al final se combinan,
con todo lo que hay en la caché (también lo de descargas anteriores de otras temporadas), en dos parquet:
  - game_rotation.parquet: una fila por entrada de un jugador (game_id, team_id, person_id, entrada y salida en
    décimas, puntos, pt_diff)
  - team_possessions.parquet: una fila por equipo y partido (game_id, team_id, possessions, pace, minutes)
y un `download_status.parquet` con el estado de cada consulta (descargada, de la caché, vacía o error). Se para tras
`MAX_FAILED_GAMES` partidos seguidos con error.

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
import requests

from src.common import paths

GAMES_CSV = paths.EOIN / "Games.csv"
OUT_DIR = paths.NBA_API_GAMES
GAME_TYPES = ("Playoffs", "Play-in Tournament")
PAUSE = 1.0  # segundos entre consultas: stats.nba.com corta si se le pide demasiado rápido
MAX_FAILED_GAMES = 10  # partidos seguidos con error tras los que se para la descarga
# fallos que se reintentan: de red o HTTP (requests, que usa nba_api) y respuestas que no se pueden leer (JSON roto o
# sin las claves esperadas). Un error de programación o de entorno (ImportError, TypeError...) sale enseguida.
RETRY_ERRORS = (requests.RequestException, ValueError, KeyError, TimeoutError, ConnectionError)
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
        rows.append({"game_id": box.get("gameId"), "team_id": int(team["teamId"]),
                     "team_tricode": team.get("teamTricode"), "is_home": side == "homeTeam", "minutes": stats.get("minutes"),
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
    se pueda leer se vuelve a descargar. Solo se reintentan los fallos de red, HTTP o de una respuesta que no se
    puede leer (`RETRY_ERRORS`), con esperas crecientes entre intentos; cualquier otro error sale enseguida."""
    path = cache / kind / f"{game_id}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8")), "cache"
        except ValueError:
            path.unlink()
    error = ""
    for attempt in range(retries):
        time.sleep(pause * (1 if attempt == 0 else 5 * attempt))
        try:
            data = fetch(kind, game_id)
        except RETRY_ERRORS as exc:
            error = f"{type(exc).__name__}: {str(exc)[:200]}"
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
        return data, "descargado"
    return None, f"error: {error}"


KINDS = (("rotation", parse_rotation), ("advanced", parse_possessions))


def download(ids: list[str], out: Path, cache: Path, fetch: Callable[[str, str], dict] = _fetch,
             pause: float = PAUSE, max_failed: int = MAX_FAILED_GAMES) -> dict[str, pd.DataFrame]:
    """Descarga (o lee de la caché) las dos consultas de cada partido de `ids` y escribe en `out` los tres parquet con
    TODO lo que hay en la caché, no solo con `ids`: una descarga parcial (`--first`/`--last`) no borra las demás
    temporadas. Una respuesta vacía no se queda en la caché, para volver a pedirla la próxima vez. Para (la caché se
    conserva) tras `max_failed` partidos seguidos con error: stats.nba.com no responde o bloquea las consultas."""
    status: dict[tuple[str, str], str] = {}
    failed = 0
    for n, gid in enumerate(ids, 1):
        errors = 0
        for kind, parse in KINDS:
            data, how = cached(cache, kind, gid, fetch, pause=pause)
            if data is not None and parse(data).empty:
                (cache / kind / f"{gid}.json").unlink(missing_ok=True)
                how = "vacía"
            errors += how.startswith("error")
            status[(gid, kind)] = how
        failed = failed + 1 if errors else 0
        if failed >= max_failed:
            raise RuntimeError(f"{failed} partidos seguidos con error (el último, {gid}: {how}): stats.nba.com no "
                               "responde; vuelve a ejecutar la descarga más tarde (lo descargado sigue en la caché)")
        if n % 50 == 0 or n == len(ids):
            print(f"  {n}/{len(ids)} partidos", flush=True)
    tables: dict[str, list[pd.DataFrame]] = {kind: [] for kind, _ in KINDS}
    rows = []
    for kind, parse in KINDS:
        for path in sorted((cache / kind).glob("*.json")):
            try:
                df = parse(json.loads(path.read_text(encoding="utf-8")))
            except ValueError:
                df, how = pd.DataFrame(), "error: JSON ilegible en la caché"
            else:
                how = status.get((path.stem, kind), "cache")
            tables[kind] += [df] if not df.empty else []
            rows.append({"game_id": path.stem, "kind": kind, "status": how, "rows": len(df)})
    rows += [{"game_id": gid, "kind": kind, "status": how, "rows": 0} for (gid, kind), how in status.items()
             if how == "vacía" or how.startswith("error")]
    out.mkdir(parents=True, exist_ok=True)
    result = {
        "game_rotation": (pd.concat(tables["rotation"], ignore_index=True) if tables["rotation"]
                          else pd.DataFrame(columns=ROTATION_COLS)),
        "team_possessions": (pd.concat(tables["advanced"], ignore_index=True) if tables["advanced"]
                             else pd.DataFrame(columns=POSSESSION_COLS)),
        "download_status": pd.DataFrame(rows, columns=["game_id", "kind", "status", "rows"]),
    }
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
