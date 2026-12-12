"""
Data Quality I (Capa Bronze) - Auditoría y Manifiesto de Ingesta.
Recorre data/bronze/ y registra tamaño (MB), formato, columnas/tablas y filas
sin modificar los archivos originales (conservando la verdad histórica).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRONZE_DIR = PROJECT_ROOT / "data" / "bronze"
MANIFEST_PATH = BRONZE_DIR / "_bronze_manifest.json"


def audit_bronze() -> None:
    records = []
    total_mb = 0.0

    for path in sorted(BRONZE_DIR.rglob("*")):
        if not path.is_file() or path.name.startswith("_"):
            continue
        size_mb = round(path.stat().st_size / (1024 * 1024), 3)
        total_mb += size_mb
        rel = str(path.relative_to(BRONZE_DIR)).replace("\\", "/")
        ext = path.suffix.lower()

        entry = {
            "relative_path": rel,
            "extension": ext,
            "size_mb": size_mb,
            "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        }

        try:
            if ext == ".csv":
                df_head = pd.read_csv(path, nrows=5, low_memory=False)
                # Conteo rápido con DuckDB sin cargar todo en RAM. Sin ignore_errors: contar filas no
                # debe descartar en silencio las que no se pueden tipar.
                n_rows = duckdb.execute(
                    f"SELECT COUNT(*) FROM read_csv('{path.as_posix()}', all_varchar=true)"
                ).fetchone()[0]
                entry["rows"] = int(n_rows)
                entry["columns_count"] = len(df_head.columns)
                entry["columns_sample"] = list(df_head.columns[:12])
            elif ext == ".parquet":
                n_rows = duckdb.execute(
                    f"SELECT COUNT(*) FROM read_parquet('{path.as_posix()}')"
                ).fetchone()[0]
                cols = [
                    r[0]
                    for r in duckdb.execute(
                        f"DESCRIBE SELECT * FROM read_parquet('{path.as_posix()}')"
                    ).fetchall()
                ]
                entry["rows"] = int(n_rows)
                entry["columns_count"] = len(cols)
                entry["columns_sample"] = cols[:12]
            elif ext == ".sqlite":
                con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
                tables = [
                    r[0]
                    for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                    ).fetchall()
                ]
                table_counts = {}
                for t in tables:
                    table_counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                con.close()
                entry["sqlite_tables"] = table_counts
        except Exception as exc:
            entry["audit_warning"] = str(exc)

        records.append(entry)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_files": len(records),
        "total_size_mb": round(total_mb, 2),
        "files": records,
    }
    MANIFEST_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n" + "=" * 72)
    print(f"AUDITORÍA CAPA BRONZE: {len(records)} archivos | {round(total_mb, 2)} MB totales")
    print("=" * 72)

    by_folder: dict[str, list[dict]] = {}
    for r in records:
        top = r["relative_path"].split("/")[0]
        by_folder.setdefault(top, []).append(r)

    for folder, items in by_folder.items():
        mb = round(sum(x["size_mb"] for x in items), 2)
        print(f"  - {folder:<26} : {len(items):>3} archivos | {mb:>8.2f} MB")
        for x in items:
            if "sqlite_tables" in x:
                print(f"      SQLite ({x['relative_path']}): {len(x['sqlite_tables'])} tablas")
                for t, c in x["sqlite_tables"].items():
                    print(f"        * {t}: {c:,} filas")
    print(f"\nManifiesto guardado en: {MANIFEST_PATH}")


if __name__ == "__main__":
    audit_bronze()
