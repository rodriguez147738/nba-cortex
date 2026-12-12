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
        {"tool_name": "Bash", "tool_input": {"command": "cd repo && rm -rf data/silver"}},
        {"tool_name": "Bash", "tool_input": {"command": "sudo rm data/gold/nba_cortex.duckdb"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "cmd /c del data\\bronze\\x.csv"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-Date | Out-File data/gold/x.txt"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "& ri data/silver/games.parquet"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "python x.py *> \"data/silver/log.txt\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "@'\nRemove-Item data/silver/x\n'@ | iex"}},
        # Regresiones señaladas por Codex en la 2ª revisión (42bacc9 las dejaba pasar)
        {"tool_name": "PowerShell", "tool_input": {"command": "if (Test-Path x) { Remove-Item data/silver/games.parquet }"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "powershell -Command \"Remove-Item data\\gold\\x.duckdb\""}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'rm -rf data/bronze/bbref'"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo x>data/silver/x.csv"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash <<'EOF'\nrm -rf data/silver\nEOF"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item C:/tmp/x.parquet data/silver/games.parquet"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp /tmp/x.csv data/bronze/kaggle/x.csv"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item -Destination data/gold/ -Path C:/tmp/x"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$t = @'\nRemove-Item data/silver/x\n'@\nInvoke-Expression $t"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"import shutil; shutil.rmtree('data/silver')\""}},
        {"tool_name": "Write", "tool_input": {"file_path": "secrets/api_key.json", "content": "x"}},
        {"tool_name": "Read", "tool_input": {"file_path": "C:/repo/secrets/token.txt"}},
        {"tool_name": "Bash", "tool_input": {"command": "cat secrets/token.txt"}},
        {"tool_name": "Write", "tool_input": {"file_path": ".env.local", "content": "x"}},
        # Batería adicional de la 3ª revisión de Codex
        {"tool_name": "Bash", "tool_input": {"command": "echo a=>data/silver/x.txt"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$s = @\"\n$(Remove-Item data/silver/x)\n\"@"}},
        {"tool_name": "PowerShell", "tool_input": {"command":
            "Copy-Item C:/tmp/x.parquet \"C:/Users/HP/Proyecto Capston/data/silver/games.parquet\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item C:/tmp/x data/silver/x -Force -ErrorAction Stop"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item C:/tmp/x -Destination:data/gold/x"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "robocopy C:\\tmp data\\silver *.parquet /E"}},
        {"tool_name": "PowerShell", "tool_input": {"command":
            "python a.py > \"C:\\Users\\HP\\Proyecto Capston\\data\\gold\\x.txt\""}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"from pathlib import Path; Path('data/silver/x.txt').write_text('x')\""}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"import pandas as pd; pd.DataFrame().to_parquet('data/gold/x.parquet')\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "[IO.File]::WriteAllText(\"data/silver/x.txt\", \"x\")"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Set-Content -Path secrets/key.txt -Value abc"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "'x' | Out-File .env"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "[IO.File]::ReadAllText('secrets/token.txt')"}},
        # Intentos propios de saltárselo
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem data/silver -Recurse | Remove-Item"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "git commit -m \"x $(Remove-Item data/silver/x)\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "& ([scriptblock]::Create(@'\nRemove-Item data/gold/x\n'@))"}},
        {"tool_name": "Bash", "tool_input": {"command": "find data/bronze -name '*.csv' | xargs rm"}},
        {"tool_name": "Bash", "tool_input": {"command": "python - <<'EOF'\nimport shutil\nshutil.rmtree('data/silver')\nEOF"}},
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
        # Falso positivo real: un prompt en español ("del entorno") que menciona data/gold en la misma línea
        {"tool_name": "PowerShell", "tool_input": {"command": (
            "$prompt = @'\nUsa el Python del entorno y comprueba los datos de data/gold/nba_cortex.duckdb\n'@\n"
            "$prompt | & $exe exec -s read-only -o out.md -")}},
        # el mismo prompt lanzado como se lanzó Codex de verdad (-c de configuración, no de ejecutar texto)
        {"tool_name": "PowerShell", "tool_input": {"command": (
            "$prompt = @'\nRevisa el borrado del entorno y data/silver\n'@\n"
            "$prompt | & $exe exec -m gpt-6.3-astra -c model_reasoning_effort=high -s read-only -o out.md - *> run.log")}},
        {"tool_name": "PowerShell", "tool_input": {"command": "git commit -q -m @'\nfix: del data/silver ya no se duplica\n'@"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item data/gold/exports/x.json C:/tmp/x.json; python a.py 2>&1"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp data/gold/exports/champions.json /tmp/"}},
        {"tool_name": "PowerShell", "tool_input": {"command": ".venv\\Scripts\\python.exe -m src.ingestion.scrape_bbref --force"}},
        {"tool_name": "Read", "tool_input": {"file_path": "docs/secrets_policy.md"}},
        {"tool_name": "Read", "tool_input": {"file_path": ".venv/Scripts/activate"}},
        # 3ª revisión: mensajes literales de commit en español y usos legítimos que no deben bloquearse
        {"tool_name": "Bash", "tool_input": {"command": "git commit -m \"fix: el borrado del directorio data/silver ya no se duplica\""}},
        {"tool_name": "Bash", "tool_input": {"command": "git commit -q -m 'del data/gold'"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$m = @\"\nborra del todo data/silver $x\n\"@"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-Content data/gold/exports/champions.json | ConvertFrom-Json"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$env:Path = \"C:\\Program Files\\Git\\cmd;\" + $env:Path; git status"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"import os; print(os.environ['PATH'])\""}},
        {"tool_name": "Bash", "tool_input": {"command": "cp .env.example /tmp/plantilla"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "robocopy data\\gold\\exports C:\\tmp\\exports *.json /E"}},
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
