"""
Capa Bronze - Rotación oficial y posesiones oficiales de cada partido vía nba_api (stats.nba.com).

Por partido, dos consultas:
  - GameRotation: cada entrada y salida de cada jugador (en décimas de segundo desde el inicio del partido), con sus
    puntos y su +/- en ese rato. Es la rotación de la NBA, independiente del jugada a jugada.
  - BoxScoreAdvancedV3: las posesiones oficiales de cada equipo (la V2 ya no devuelve datos).

Los partidos salen de `Games.csv` de Eoin (Bronze), y su tipo, de su ID (`GAME_PREFIXES`) y no de `gameType`, que
etiqueta aparte los 66 partidos de la Copa NBA de 2023-24 que cuentan como temporada regular. Con `--games` se elige
cuáles:
  - postseason (por defecto): los de playoffs y play-in. Son obligatorios: sin ellos el pipeline falla. Unas 2 horas.
  - failing: los de temporada regular que en el Silver actual no pasan las dos validaciones de los quintetos o no se
    han podido reconstruir (`failing_games`): los únicos en los que la rotación cambia algo. Alrededor de una hora; se
    ejecuta después del pipeline, y luego hay que volver a ejecutar el pipeline.
  - regular o all: todos los de temporada regular (35.546, más de un día), o todos los partidos.

Cada respuesta completa (del partido pedido y con sus dos equipos) se guarda tal cual en `_cache/` (JSON por partido;
la descarga se puede cortar y retomar; una respuesta vacía no se guarda, para volver a pedirla) y al final se
combinan, con todo lo que hay en la caché (también lo de descargas anteriores de otras temporadas) y lo que ya tenían
los parquet de los partidos que no están en ella, en dos parquet:
  - game_rotation.parquet: una fila por entrada de un jugador (game_id, team_id, person_id, entrada y salida en
    décimas, puntos, pt_diff)
  - team_possessions.parquet: una fila por equipo y partido (game_id, team_id, possessions, pace, minutes)
y un `download_status.parquet` con el estado de cada consulta (descargada, de la caché, vacía o error; si esta vez
falla o sale vacía pero Bronze ya tenía sus datos, el estado que tenía). Una respuesta sin la estructura esperada (p.
ej., un mensaje de error) no es vacía: es un error y se reintenta. Vacía es la de un partido sin esos datos: unos pocos
de temporada regular no tienen posesiones oficiales (`0020300778`). Se para tras `MAX_FAILED_GAMES` partidos seguidos
con error.

Uso:  python -m src.ingestion.download_nba_rotations [--games postseason|failing|regular|all] [--out DIR]
                                                     [--cache-dir DIR] [--first 1997] [--last 2026]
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
# tipo de partido según el principio de su ID. La final de la Copa NBA (006) no cuenta como temporada regular
GAME_PREFIXES = {"postseason": ("004", "005"), "regular": ("002",), "all": ("002", "004", "005")}
PAUSE = 1.0  # segundos entre consultas: stats.nba.com corta si se le pide demasiado rápido
MAX_FAILED_GAMES = 10  # partidos seguidos con error tras los que se para la descarga
# fallos que se reintentan: de red o HTTP (requests, que usa nba_api) y respuestas que no se pueden leer (JSON roto o
# sin las claves esperadas). Un error de programación o de entorno (ImportError, TypeError...) sale enseguida.
RETRY_ERRORS = (requests.RequestException, ValueError, KeyError, TimeoutError, ConnectionError)
# una respuesta que no tiene la forma esperada, de otro partido o sin uno de los dos equipos (`complete`); los
# parsers comprueban la forma, y AttributeError queda por si algo se les escapa
BAD_RESPONSE = (ValueError, KeyError, TypeError, AttributeError)
ROTATION_COLS = ["game_id", "team_id", "person_id", "player_first", "player_last", "in_time_real", "out_time_real",
                 "player_pts", "pt_diff", "usg_pct"]
POSSESSION_COLS = ["game_id", "team_id", "team_tricode", "is_home", "minutes", "possessions", "pace"]


def season_of(game_id: str) -> int:
    """Temporada (año de cierre) de un ID de partido de la NBA: "0049600044" → 1997, "0042200103" → 2023."""
    start = int(game_id[3:5])
    return (1900 if start >= 46 else 2000) + start + 1


def game_ids(games_csv: Path = GAMES_CSV, first: int = 1997, last: int = 2026,
             games: str = "postseason") -> list[str]:
    """IDs de los partidos de las temporadas [first, last], de Games.csv de Eoin: los de playoffs y play-in
    (`postseason`), los de temporada regular (`regular`) o todos (`all`)."""
    rows = duckdb.connect().execute("""SELECT DISTINCT lpad(CAST(gameId AS VARCHAR), 10, '0') AS game_id
                                       FROM read_csv_auto(?) ORDER BY 1""", [games_csv.as_posix()]).fetchall()
    return [g for (g,) in rows if g.startswith(GAME_PREFIXES[games]) and first <= season_of(g) <= last]


def failing_games(silver: Path | None = None, first: int = 1997, last: int = 2026) -> list[str]:
    """IDs de los partidos de temporada regular de las temporadas [first, last] de `silver.games` que en
    `silver.lineup_stints` no pasan las dos validaciones o no están (no se han podido reconstruir)."""
    silver = silver or paths.SILVER_DIR
    games, stints = silver / "games.parquet", silver / "lineup_stints.parquet"
    for path in (games, stints):
        if not path.exists():
            raise FileNotFoundError(f"Falta {path}: ejecuta antes `python -m src.pipeline --layer silver`")
    rows = duckdb.connect().execute("""
        SELECT game_id FROM read_parquet(?) WHERE season_type = 'regular' AND season BETWEEN ? AND ?
        EXCEPT SELECT game_id FROM read_parquet(?) WHERE game_validated AND possessions_validated
        ORDER BY 1""", [games.as_posix(), first, last, stints.as_posix()]).fetchall()
    return [g for (g,) in rows]


def _require(value, kind: type, what: str):
    """`value` si es de tipo `kind`; si no, TypeError: la respuesta no tiene la forma esperada."""
    if not isinstance(value, kind):
        raise TypeError(f"{what}: {type(value).__name__} en lugar de {kind.__name__}")
    return value


def _object(parent: dict, key: str) -> dict:
    """El objeto `parent[key]`; vacío si falta o es nulo. Cualquier otro tipo, aunque esté vacío, es un TypeError."""
    value = parent.get(key)
    return {} if value is None else _require(value, dict, key)


def parse_rotation(data: dict) -> pd.DataFrame:
    """Respuesta de GameRotation → una fila por entrada de un jugador (los dos equipos). Sin `resultSets` (p. ej., un
    mensaje de error) no es una respuesta vacía sino una que no se puede leer: KeyError."""
    sets = [_require(rs, dict, "resultSets[]") for rs in _require(data["resultSets"], list, "resultSets")]
    frames = [pd.DataFrame(rs["rowSet"], columns=[h.lower() for h in rs["headers"]])
              for rs in sets if rs.get("name") in ("AwayTeam", "HomeTeam")]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=ROTATION_COLS)
    out = pd.concat(frames, ignore_index=True)[ROTATION_COLS]
    return out.astype({"team_id": "int64", "person_id": "int64", "in_time_real": "float64", "out_time_real": "float64",
                       "pt_diff": "float64"})


def parse_possessions(data: dict) -> pd.DataFrame:
    """Respuesta de BoxScoreAdvancedV3 → una fila por equipo con sus posesiones oficiales. Sin `boxScoreAdvanced`
    (p. ej., un mensaje de error) no es una respuesta vacía sino una que no se puede leer: KeyError. Con los
    `statistics` nulos (partido sin estadísticas avanzadas) sí es vacía."""
    if "boxScoreAdvanced" not in data:
        raise KeyError("boxScoreAdvanced")
    box = _object(data, "boxScoreAdvanced")
    rows = []
    for side in ("homeTeam", "awayTeam"):
        team = _object(box, side)
        stats = _object(team, "statistics")
        if not team.get("teamId") or stats.get("possessions") is None:
            continue
        rows.append({"game_id": box.get("gameId"), "team_id": int(team["teamId"]),
                     "team_tricode": team.get("teamTricode"), "is_home": side == "homeTeam",
                     "minutes": stats.get("minutes"), "possessions": float(stats["possessions"]),
                     "pace": stats.get("pace")})
    return pd.DataFrame(rows, columns=POSSESSION_COLS)


def raw_response(endpoint) -> dict:
    """El JSON de una consulta de nba_api (creada con `get_request=False`) tal cual. nba_api lo interpreta al recibirlo
    (`load_response`) y falla con un AttributeError si el partido no tiene estadísticas avanzadas (`0020300778`:
    `statistics` nulo): aquí no hace falta, porque lo leen `PARSERS`, así que se le quita ese paso."""
    endpoint.load_response = lambda: None
    endpoint.get_request()
    return endpoint.get_dict()


def _fetch(kind: str, game_id: str) -> dict:
    from nba_api.stats.endpoints import boxscoreadvancedv3, gamerotation  # import tardío: los tests no lo necesitan
    if kind == "rotation":
        return raw_response(gamerotation.GameRotation(game_id=game_id, league_id="00", timeout=60, get_request=False))
    return raw_response(boxscoreadvancedv3.BoxScoreAdvancedV3(game_id=game_id, timeout=60, get_request=False))


PARSERS: dict[str, Callable[[dict], pd.DataFrame]] = {"rotation": parse_rotation, "advanced": parse_possessions}


def complete(kind: str, game_id: str, data: dict) -> pd.DataFrame:
    """Lo que trae una respuesta (`PARSERS`): vacío si el partido no tiene datos; si no, tiene que ser del partido
    pedido y traer sus dos equipos. Si no, o si no tiene la forma esperada, `BAD_RESPONSE` (se reintenta)."""
    if not isinstance(data, dict):
        raise TypeError("la respuesta no es un objeto JSON")
    df = PARSERS[kind](data)
    if df.empty:
        return df
    ids = set(df["game_id"].astype(str).str.zfill(10))
    if ids != {game_id}:
        raise ValueError(f"respuesta de otro partido ({', '.join(sorted(ids))})")
    if df["team_id"].nunique() != 2:
        raise ValueError(f"respuesta con {df['team_id'].nunique()} equipo(s) en lugar de 2")
    return df


def cached(cache: Path, kind: str, game_id: str, fetch: Callable[[str, str], dict] = _fetch,
           retries: int = 3, pause: float = PAUSE,
           check: Callable[[str, str, dict], pd.DataFrame] = complete) -> tuple[dict | None, str]:
    """La respuesta de una consulta, de la caché o descargada (y guardada). Devuelve (respuesta, estado). Solo se
    guarda una respuesta completa (`check`), en un fichero temporal que luego se renombra, para que un corte no deje
    en la caché un JSON a medias; una de la caché que no se pueda leer o no esté completa se vuelve a descargar. Una
    vacía (el partido no tiene esos datos) no se guarda, para volver a pedirla la próxima vez. Solo se reintentan los
    fallos de red o HTTP (`RETRY_ERRORS`) y las respuestas incompletas o que no se pueden leer, con esperas
    crecientes entre intentos; cualquier otro error de la consulta sale enseguida."""
    path = cache / kind / f"{game_id}.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not check(kind, game_id, data).empty:
                return data, "cache"
        except BAD_RESPONSE:
            pass
        path.unlink()
    error = ""
    for attempt in range(retries):
        time.sleep(pause * (1 if attempt == 0 else 5 * attempt))
        try:
            data = fetch(kind, game_id)
        except RETRY_ERRORS as exc:
            error = f"{type(exc).__name__}: {str(exc)[:200]}"
            continue
        try:
            empty = check(kind, game_id, data).empty
        except BAD_RESPONSE as exc:
            error = f"respuesta incompleta ({type(exc).__name__}: {str(exc)[:200]})"
            continue
        if empty:
            return data, "vacía"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)
        return data, "descargado"
    return None, f"error: {error}"


def keep_previous(result: dict[str, pd.DataFrame], out: Path) -> dict[str, pd.DataFrame]:
    """Añade a cada tabla las filas de su parquet en `out` de los partidos (en el estado, de las consultas) que esta
    vez no salen: con otra caché (`--cache-dir`) o con una respuesta que esta vez falla, Bronze no pierde lo que ya
    tenía. En el estado, una consulta que esta vez falla o sale vacía (0 filas) conserva el que tenía con datos, que
    son los que siguen en Bronze."""
    merged = {}
    for name, df in result.items():
        path = out / f"{name}.parquet"
        if path.exists():
            old = pd.read_parquet(path)
            if name == "download_status":
                key = ["game_id", "kind"]
                had_rows = pd.MultiIndex.from_frame(old.loc[old["rows"].gt(0), key])
                df = df[~(df["rows"].eq(0) & pd.MultiIndex.from_frame(df[key]).isin(had_rows))]
                keep = ~pd.MultiIndex.from_frame(old[key]).isin(pd.MultiIndex.from_frame(df[key]))
            else:
                keep = ~old["game_id"].isin(set(df["game_id"]))
            if keep.any():
                df = old[keep].reset_index(drop=True) if df.empty else pd.concat([df, old[keep]], ignore_index=True)
        merged[name] = df
    return merged


def download(ids: list[str], out: Path, cache: Path, fetch: Callable[[str, str], dict] = _fetch,
             pause: float = PAUSE, max_failed: int = MAX_FAILED_GAMES) -> dict[str, pd.DataFrame]:
    """Descarga (o lee de la caché) las dos consultas de cada partido de `ids` y escribe en `out` los tres parquet con
    TODO lo que hay en la caché, no solo con `ids` (una descarga parcial, `--first`/`--last`, no borra las demás
    temporadas), y con lo que ya tenían de los partidos que no están en la caché (`keep_previous`). Para (la caché se
    conserva) tras `max_failed` partidos seguidos con error: stats.nba.com no responde o bloquea las consultas."""
    status: dict[tuple[str, str], str] = {}
    failed = 0
    for n, gid in enumerate(ids, 1):
        errors = 0
        for kind in PARSERS:
            _, how = cached(cache, kind, gid, fetch, pause=pause)
            errors += how.startswith("error")
            status[(gid, kind)] = how
        failed = failed + 1 if errors else 0
        if failed >= max_failed:
            raise RuntimeError(f"{failed} partidos seguidos con error (el último, {gid}: {how}): stats.nba.com no "
                               "responde; vuelve a ejecutar la descarga más tarde (lo descargado sigue en la caché)")
        if n % 50 == 0 or n == len(ids):
            print(f"  {n}/{len(ids)} partidos", flush=True)
    tables: dict[str, list[pd.DataFrame]] = {kind: [] for kind in PARSERS}
    rows = []
    for kind in PARSERS:
        for path in sorted((cache / kind).glob("*.json")):
            try:
                df = complete(kind, path.stem, json.loads(path.read_text(encoding="utf-8")))
            except BAD_RESPONSE:
                df, how = pd.DataFrame(), "error: JSON ilegible o incompleto en la caché"
            else:
                how = status.get((path.stem, kind), "cache")
            tables[kind] += [df] if not df.empty else []
            rows.append({"game_id": path.stem, "kind": kind, "status": how, "rows": len(df)})
    rows += [{"game_id": gid, "kind": kind, "status": how, "rows": 0} for (gid, kind), how in status.items()
             if how == "vacía" or how.startswith("error")]
    out.mkdir(parents=True, exist_ok=True)
    result = keep_previous({
        "game_rotation": (pd.concat(tables["rotation"], ignore_index=True) if tables["rotation"]
                          else pd.DataFrame(columns=ROTATION_COLS)),
        "team_possessions": (pd.concat(tables["advanced"], ignore_index=True) if tables["advanced"]
                             else pd.DataFrame(columns=POSSESSION_COLS)),
        "download_status": pd.DataFrame(rows, columns=["game_id", "kind", "status", "rows"]),
    }, out)
    for name, df in result.items():
        df.to_parquet(out / f"{name}.parquet", index=False)
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--games", choices=["postseason", "failing", "regular", "all"], default="postseason",
                        help="postseason: playoffs y play-in (por defecto); failing: los de temporada regular que no "
                             "validan en Silver; regular: temporada regular; all: todos")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="carpeta de los parquet (por defecto, Bronze)")
    parser.add_argument("--cache-dir", type=Path, default=None, help="caché de respuestas (por defecto, OUT/_cache)")
    parser.add_argument("--first", type=int, default=1997, help="primera temporada (año de cierre)")
    parser.add_argument("--last", type=int, default=2026, help="última temporada (año de cierre)")
    args = parser.parse_args(argv)
    ids = (failing_games(None, args.first, args.last) if args.games == "failing"
           else game_ids(GAMES_CSV, args.first, args.last, args.games))
    cache = args.cache_dir or args.out / "_cache"
    print(f"{len(ids)} partidos ({args.games}, {args.first}-{args.last}) -> {args.out}", flush=True)
    result = download(ids, args.out, cache)
    print(result["download_status"].groupby(["kind", "status"]).size().to_string())


if __name__ == "__main__":
    main()
