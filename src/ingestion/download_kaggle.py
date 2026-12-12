"""
Capa Bronze - Descarga automatizada de datasets históricos NBA desde Kaggle (via kagglehub).
Incluye:
  1. Sumitro Datta: NBA/ABA/BAA Stats (1947-presente, formato Basketball-Reference)
  2. Wyatt Walsh: NBA Database (nba.sqlite + tablas de partidos, box scores y play-by-play)
  3. Salarios históricos NBA y Salary Cap
"""
from __future__ import annotations

import shutil
from pathlib import Path
import kagglehub

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRONZE_DIR = PROJECT_ROOT / "data" / "bronze"


def copy_tree_contents(src: Path, dst: Path) -> int:
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in src.rglob("*"):
        if item.is_file():
            rel = item.relative_to(src)
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            count += 1
    return count


def download_dataset(slug: str, target_subdir: str) -> bool:
    print(f"\n>>> Descargando Kaggle: {slug} ...")
    try:
        cached_path = Path(kagglehub.dataset_download(slug))
        dst = BRONZE_DIR / target_subdir
        n_files = copy_tree_contents(cached_path, dst)
        print(f"    OK: {n_files} archivos copiados en {dst}")
        return True
    except Exception as exc:
        print(f"    AVISO: No se pudo descargar '{slug}': {exc}")
        return False


def main() -> None:
    # 1. Sumitro Datta - NBA/ABA/BAA Stats (1947-presente)
    download_dataset("sumitrodatta/nba-aba-baa-stats", "kaggle_sumitro_stats")

    # 2. Wyatt Walsh - NBA Database (nba.sqlite + CSVs)
    download_dataset("wyattowalsh/basketball", "kaggle_wyatt_nbadb")

    # 3. Salarios históricos NBA y Salary Cap (probamos los datasets públicos más completos)
    salary_candidates = [
        ("whitefero/nba-player-salary-1985-2018", "nba_salaries/historical_1985_2018"),
        ("loganlauton/nba-players-and-team-data", "nba_salaries/salaries_and_caps"),
        ("jamiewelsh2/nba-player-salaries-2024-25", "nba_salaries/salaries_2024_25"),
        ("azawa73/nba-player-stats-and-salaries-2010-2025", "nba_salaries/salaries_2010_2025"),
    ]
    for slug, subdir in salary_candidates:
        download_dataset(slug, subdir)


if __name__ == "__main__":
    main()
