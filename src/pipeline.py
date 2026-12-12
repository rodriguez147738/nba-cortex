"""Pipeline Medallion: Bronze -> Silver -> Gold.

Uso:
  python -m src.pipeline                      # Silver + Gold
  python -m src.pipeline --layer silver       # solo Silver
  python -m src.pipeline --layer gold         # solo Gold (necesita Silver)
  python -m src.pipeline --layer silver --tables games team_games
"""
from __future__ import annotations

import argparse
import time


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline Silver/Gold de NBA Cortex")
    parser.add_argument("--layer", choices=["silver", "gold", "all"], default="all")
    parser.add_argument("--tables", nargs="*", help="Solo estas tablas Silver (las demás se reutilizan)")
    args = parser.parse_args()
    start = time.time()
    if args.layer in ("silver", "all"):
        from src.silver.build import build_silver

        print("== SILVER ==")
        build_silver(args.tables)
    if args.layer in ("gold", "all"):
        from src.gold.build import build_gold

        print("== GOLD ==")
        build_gold()
        # la documentación del contrato y la cobertura se regeneran siempre desde el Gold real
        from src.gold.document import main as document_gold
        from src.quality.coverage_report import main as coverage_report

        document_gold()
        coverage_report()
    print(f"Pipeline terminado en {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
