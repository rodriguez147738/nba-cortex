"""Hook común (SubagentStop/Stop y git pre-commit): ejecuta los tests rápidos.

Sale con 2 si fallan, para que el agente no pueda terminar con los tests en rojo.
Si el evento trae stop_hook_active=true (ya se le bloqueó una vez), avisa pero no vuelve a bloquear,
para evitar bucles infinitos.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENV_PY = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def main() -> int:
    raw = "" if sys.stdin.isatty() else sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        event = {}

    python = str(VENV_PY if VENV_PY.exists() else sys.executable)
    proc = subprocess.run(
        [python, "-m", "pytest", "-m", "not data and not network", "-q", "-x", "--no-header", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    # 5 = no se ha recogido ningún test: no es un fallo
    if proc.returncode in (0, 5):
        return 0
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-30:])
    print(f"[fast_tests] Tests rápidos en rojo:\n{tail}", file=sys.stderr)
    if event.get("stop_hook_active"):
        return 0
    return 2 if "--git" not in sys.argv else 1


if __name__ == "__main__":
    sys.exit(main())
