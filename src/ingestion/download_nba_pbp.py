"""
Capa Bronze - Jugada a jugada oficial de los partidos incompletos en Eoin, vía nba_api (stats.nba.com).

Los quintetos en pista (`silver.lineup_stints`) salen del `PlayByPlay.parquet` de Eoin. En 2019-20 trae cortados a
medias nueve partidos (ocho de temporada regular y el quinto de la final del Este, Boston-Miami, `0041900305`), con los
cambios mal anotados otro de temporada regular (`0021900094`) y no trae el play-in entre Portland y Memphis
(`0051900111`). stats.nba.com los tiene bien: aquí se descargan esos once (`GAMES`) con PlayByPlayV3, y Silver los usa
en lugar de los de Eoin (`pbp_source` en `src/silver/lineups.py`).

Cada respuesta completa (del partido pedido, con jugadas de los dos equipos y hasta el final del partido) se guarda tal
cual en `_cache/playbyplay/` (JSON por partido, como en `download_nba_rotations.py`) y al final se combinan en
play_by_play.parquet: una fila por jugada, con los campos de la NBA (los nombres de columna son los de Eoin, que vienen
de la misma fuente). Si falta alguno de los partidos pedidos no se escribe nada: es un fichero pequeño (menos de un
minuto de descarga) y a medias dejaría en Silver partidos sin quintetos sin que se notara.

Uso:  python -m src.ingestion.download_nba_pbp [--out DIR] [--cache-dir DIR]
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd

from src.common import paths
from src.ingestion.download_nba_rotations import PAUSE, cached, raw_response

OUT_DIR = paths.NBA_API_GAMES
KIND = "playbyplay"
# Partidos de temporadas acabadas que Eoin no trae bien y stats.nba.com sí
GAMES = (
    "0021900094",  # MIN 106 - MIL 134: en Eoin está entero, pero con 73 cambios en lugar de 60
    "0021900821",  # ATL 129 - MIA 124
    "0021900877",  # ORL 136 - MIN 125
    "0021900878",  # ATL 141 - BRK 118
    "0021900879",  # TOR 96 - CHO 99
    "0021900880",  # MIA 126 - DAL 118
    "0021900881",  # MEM 101 - SAC 104
    "0021900882",  # MIL 133 - OKC 86
    "0021900883",  # NOP 116 - CLE 104
    "0041900305",  # BOS 121 - MIA 108, quinto partido de la final del Este
    "0051900111",  # POR 126 - MEM 122, play-in: no está en Eoin
)
PBP_COLS = ["gameId", "actionNumber", "actionId", "period", "clock", "teamId", "teamTricode", "personId", "playerName",
            "playerNameI", "description", "actionType", "subType", "shotResult", "shotValue", "isFieldGoal",
            "shotDistance", "xLegacy", "yLegacy", "scoreHome", "scoreAway", "pointsTotal", "location"]


def parse_pbp(data: dict) -> pd.DataFrame:
    """Respuesta de PlayByPlayV3 → una fila por jugada. El marcador viene como texto, vacío en las jugadas que no lo
    cambian: nulo."""
    game = data["game"]
    out = pd.DataFrame(game["actions"]).assign(gameId=str(game["gameId"]).zfill(10))[PBP_COLS]
    for c in ("scoreHome", "scoreAway"):
        out[c] = pd.to_numeric(out[c].replace("", None)).astype("Int64")
    return out


def complete(kind: str, game_id: str, data: dict) -> pd.DataFrame:
    """Las jugadas de una respuesta si es del partido pedido, tiene jugadas de los dos equipos y llega al final del
    cuarto periodo o de una prórroga. Si no, ValueError (o KeyError/TypeError si no tiene la forma esperada): `cached`
    la vuelve a pedir y no la guarda. Que el marcador final cuadre con el del partido lo comprueba Silver."""
    df = parse_pbp(data)
    if df.empty or df["gameId"].iloc[0] != game_id:
        raise ValueError(f"respuesta vacía o de otro partido en lugar de {game_id}")
    teams = df.loc[df["teamId"].gt(0), "teamId"].nunique()
    if teams != 2:
        raise ValueError(f"jugadas de {teams} equipo(s) en lugar de 2")
    last = df.sort_values(["period", "actionId"]).iloc[-1]
    if last["period"] < 4 or (last["actionType"], last["subType"]) != ("period", "end"):
        raise ValueError(f"partido cortado en el periodo {last['period']}, {last['clock']}")
    return df


def _fetch(kind: str, game_id: str) -> dict:
    from nba_api.stats.endpoints import playbyplayv3  # import tardío: los tests no lo necesitan
    return raw_response(playbyplayv3.PlayByPlayV3(game_id=game_id, timeout=60, get_request=False))


def download(out: Path, cache: Path, ids: Sequence[str] = GAMES, fetch: Callable[[str, str], dict] = _fetch,
             pause: float = PAUSE) -> pd.DataFrame:
    """Descarga (o lee de la caché) las jugadas de los partidos `ids` y escribe `play_by_play.parquet` en `out`. Si no
    se consigue alguno, RuntimeError sin tocar el parquet que hubiera."""
    frames, failed = [], []
    for gid in ids:
        data, how = cached(cache, KIND, gid, fetch, pause=pause, check=complete)
        print(f"  {gid}: {how}", flush=True)
        if data is None:
            failed.append(gid)
        else:
            frames.append(parse_pbp(data))
    if failed:
        raise RuntimeError(f"faltan {len(failed)} de {len(ids)} partidos ({', '.join(failed)}): vuelve a ejecutar la "
                           "descarga más tarde (lo descargado sigue en la caché)")
    df = pd.concat(frames, ignore_index=True)
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / "play_by_play.parquet", index=False)
    return df


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="carpeta del parquet (por defecto, Bronze)")
    parser.add_argument("--cache-dir", type=Path, default=None, help="caché de respuestas (por defecto, OUT/_cache)")
    args = parser.parse_args(argv)
    df = download(args.out, args.cache_dir or args.out / "_cache")
    print(f"{df['gameId'].nunique()} partidos, {len(df):,} jugadas -> {args.out / 'play_by_play.parquet'}")


if __name__ == "__main__":
    main()
