"""Copia las skills canónicas (.agents/skills, usadas por Codex y Antigravity) a .claude/skills (Claude Code)."""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / ".agents" / "skills"
DST = ROOT / ".claude" / "skills"


def sync() -> list[str]:
    if DST.exists():
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST)
    return sorted(p.name for p in DST.iterdir() if p.is_dir())


if __name__ == "__main__":
    print("Skills sincronizadas:", ", ".join(sync()))
