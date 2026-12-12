"""Tests del harness multi-IA: hook guard y sincronización de skills."""
from __future__ import annotations

import filecmp
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("guard", ROOT / "scripts" / "hooks" / "guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


@pytest.mark.parametrize(
    "event",
    [
        {"tool_name": "Write", "tool_input": {"file_path": "C:/x/Proyecto Capston/data/bronze/a.csv", "content": "x"}},
        {"tool_name": "Edit", "tool_input": {"file_path": "data\\gold\\nba_cortex.duckdb"}},
        {"tool_name": "apply_patch", "tool_input": {"input": "*** Begin Patch\n*** Update File: data/silver/games.parquet\n"}},
        {"tool_name": "Read", "tool_input": {"file_path": "C:/repo/.env"}},
        {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "git push --force origin claude/x"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Remove-Item -Recurse data/bronze/hoopr_parquet"}},
        {"tool_name": "run_command", "tool_input": {"CommandLine": "echo x > data/bronze/x.csv"}},
    ],
)
def test_guard_blocks(event):
    assert guard.decide(event) is not None


@pytest.mark.parametrize(
    "event",
    [
        {"tool_name": "Write", "tool_input": {"file_path": "docs/x.md", "content": "Bronze vive en data/bronze/ y es inmutable"}},
        {"tool_name": "Write", "tool_input": {"file_path": "data/reference/nba_champions_reference.csv", "content": "x"}},
        {"tool_name": "Read", "tool_input": {"file_path": "data/bronze/kaggle_sumitro_stats/Advanced.csv"}},
        {"tool_name": "Bash", "tool_input": {"command": "git push -u origin claude/T-02-silver-gold"}},
        {"tool_name": "PowerShell", "tool_input": {"command": ".venv\\Scripts\\python.exe -m src.pipeline"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem data/bronze -Recurse"}},
        {},
    ],
)
def test_guard_allows(event):
    assert guard.decide(event) is None


def test_skills_in_sync():
    """Las skills de Claude (.claude/skills) son copia exacta de las canónicas (.agents/skills)."""
    src, dst = ROOT / ".agents" / "skills", ROOT / ".claude" / "skills"
    names = sorted(p.name for p in src.iterdir() if p.is_dir())
    assert names, "no hay skills canónicas"
    for name in names:
        cmp = filecmp.dircmp(src / name, dst / name)
        assert not (cmp.left_only or cmp.right_only or cmp.diff_files), f"skill desincronizada: {name} (python scripts/sync_skills.py)"
