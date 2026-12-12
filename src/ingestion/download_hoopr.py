"""
Capa Bronze - Descarga de archivos Parquet precompilados de SportsDataverse (hoopR-data).
Consulta los releases oficiales de GitHub 'sportsdataverse/sportsdataverse-data':
  - espn_nba_team_boxscores (todos los años disponibles)
  - espn_nba_player_boxscores (todos los años disponibles)
  - espn_nba_pbp (últimas temporadas para mantener un tamaño manejable en local)
"""
from __future__ import annotations

import argparse
from pathlib import Path
import requests
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HOOPR_DIR = PROJECT_ROOT / "data" / "bronze" / "hoopr_parquet"
GITHUB_API_RELEASE = "https://api.github.com/repos/sportsdataverse/sportsdataverse-data/releases/tags/{tag}"


def download_file(url: str, dst: Path) -> None:
    if dst.exists() and dst.stat().st_size > 0:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length", 0))
        with open(dst, "wb") as f, tqdm(
            total=total, unit="B", unit_scale=True, desc=dst.name, leave=False
        ) as bar:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
                    bar.update(len(chunk))


def download_release_parquets(tag: str, subdir: str, min_year: int | None = None) -> int:
    print(f"\n>>> Consultando release GitHub: {tag} ...")
    resp = requests.get(
        GITHUB_API_RELEASE.format(tag=tag),
        headers={"Accept": "application/vnd.github+json", "User-Agent": "nba-cortex-capstone"},
        timeout=30,
    )
    if resp.status_code != 200:
        print(f"    AVISO: Release '{tag}' devolvió HTTP {resp.status_code}")
        return 0

    assets = resp.json().get("assets", [])
    parquet_assets = [a for a in assets if a["name"].endswith(".parquet")]
    selected = []
    for asset in parquet_assets:
        name = asset["name"]
        if min_year is not None:
            digits = "".join(ch for ch in name if ch.isdigit())
            if len(digits) == 4 and int(digits) < min_year:
                continue
        selected.append(asset)

    print(f"    Encontrados {len(selected)} archivos .parquet (de {len(parquet_assets)} totales)")
    downloaded = 0
    for asset in selected:
        dst = HOOPR_DIR / subdir / asset["name"]
        try:
            download_file(asset["browser_download_url"], dst)
            downloaded += 1
        except Exception as exc:
            print(f"    Error descargando {asset['name']}: {exc}")
    print(f"    OK: {downloaded} archivos listos en {HOOPR_DIR / subdir}")
    return downloaded


def main() -> None:
    parser = argparse.ArgumentParser(description="Descarga Parquet de SportsDataverse hoopR")
    parser.add_argument("--pbp-min-year", type=int, default=2020, help="Año mínimo para play-by-play")
    args = parser.parse_args()

    download_release_parquets("espn_nba_team_boxscores", "team_box")
    download_release_parquets("espn_nba_player_boxscores", "player_box")
    download_release_parquets("espn_nba_pbp", "play_by_play", min_year=args.pbp_min_year)


if __name__ == "__main__":
    main()
