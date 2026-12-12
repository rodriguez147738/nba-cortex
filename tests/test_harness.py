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
        # 4ª revisión de Codex: regresiones frente a 4908340
        {"tool_name": "Bash", "tool_input": {"command": "cp -r /x data/bronze/kaggle"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp -r /tmp data/silver/"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem C:/tmp/*.csv | Copy-Item data/bronze/kaggle/"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"from os import remove; remove('data/silver/x.parquet')\""}},
        {"tool_name": "Read", "tool_input": {"file_path": "C:/repo/.env.example.local"}},
        {"tool_name": "Bash", "tool_input": {"command": "cat .env.template.bak"}},
        # 4ª revisión: otras operaciones que pasaban
        {"tool_name": "Bash", "tool_input": {"command": "cp --target-directory=data/bronze /tmp/x.csv"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp -tdata/bronze /tmp/x.csv"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-Process | Export-Csv data/silver/x.csv"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "[IO.File]::AppendAllLines('data/gold/x.txt', $lines)"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$w = New-Object IO.StreamWriter 'data/gold/x.txt'"}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"from pathlib import Path; Path('/tmp/x').replace('data/silver/games.parquet')\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem data/silver -Recurse |\n  Remove-Item"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem data/silver -Recurse\n| Remove-Item"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$p = \"data/silver/games.parquet\"; Remove-Item $p"}},
        {"tool_name": "Bash", "tool_input": {"command": "P=data/bronze/bbref; rm -rf $P"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"import os; p = 'data/gold/nba_cortex.duckdb'; os.remove(p)\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem secrets | Get-Content"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep KEY .env"}},
        {"tool_name": "Bash", "tool_input": {"command": "git -C . push origin main"}},
        {"tool_name": "Bash", "tool_input": {"command": "git -c core.askpass=x push origin HEAD:main"}},
        {"tool_name": "Bash", "tool_input": {"command": "git push origin +claude/x"}},
        {"tool_name": "Bash", "tool_input": {"command": "git push origin +HEAD:claude/x"}},
        {"tool_name": "Bash", "tool_input": {"command": "find data/silver -name '*.parquet' -delete"}},
        {"tool_name": "Bash", "tool_input": {"command": "find data/bronze -type f -exec rm {} \\;"}},
        {"tool_name": "Bash", "tool_input": {"command": "sed -i 's/a/b/' data/bronze/bbref/salaries/2026.csv"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar -xzf /tmp/x.tgz -C data/silver"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar -czf data/gold/backup.tgz src"}},
        {"tool_name": "Bash", "tool_input": {"command": "unzip -o /tmp/x.zip -d data/bronze"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Expand-Archive C:/tmp/x.zip -DestinationPath data/silver"}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"import duckdb; duckdb.sql(\\\"COPY (SELECT 1) TO 'data/gold/x.parquet'\\\")\""}},
        # 5ª revisión (H9): rutas literales con ruido de shell, alias y argumentos nombrados
        {"tool_name": "Bash", "tool_input": {"command": "cp /tmp/x.csv data/silver/x.csv 2>&1"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp /tmp/x.csv data/bronze/x.csv # copia"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp /tmp/x.csv data/silver/x.csv &"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "cp C:/tmp/x data/silver/x -ErrorAction Stop"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar -xzf /tmp/x.tgz -Cdata/silver"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar -czfdata/gold/x.tgz src"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar --create --file=data/gold/x.tgz src"}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"import pandas as pd; pd.DataFrame().to_csv(index=False, path_or_buf='data/silver/x.csv')\""}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"import shutil; shutil.copy(src='/tmp/x', dst='data/bronze/x')\""}},
        # 5ª revisión (H10): el fichero leído no es el patrón
        {"tool_name": "Bash", "tool_input": {"command": "grep --regexp=KEY .env"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -eKEY .env"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -a KEY .env"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -f .env src"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Select-String -Pattern:KEY .env"}},
        {"tool_name": "Bash", "tool_input": {"command": "git show HEAD:.env"}},
        # 6ª revisión (H15): caracteres de shell dentro de comillas y -T ≠ -t
        {"tool_name": "Bash", "tool_input": {"command": "cp \"stats #1.csv\" data/bronze/2026.csv"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item \"A&B.csv\" data/bronze/2026.csv"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Remove-Item \"C:/R&D/data/silver/x.csv\""}},
        {"tool_name": "Bash", "tool_input": {"command": "cp -T fresh.csv data/bronze/2026.csv"}},
        # 6ª revisión (H16): lecturas de secretos
        {"tool_name": "Bash", "tool_input": {"command": "tar -tf archive.tar --files-from secrets/keys.txt"}},
        {"tool_name": "Bash", "tool_input": {"command": "rsync -a --exclude-from secrets/keys.txt src/ /tmp/out"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -T KEY .env"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -f.env src/test.py"}},
        # 6ª revisión (H17): push en Windows
        {"tool_name": "PowerShell", "tool_input": {"command": "git.exe push origin main"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "git -C \"Proyecto Capston\" push origin main"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "git -C \"Proyecto Capston\" push --force origin topic"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "& \"C:\\Program Files\\Git\\cmd\\git.exe\" push origin main"}},
        # 7ª revisión (H19): órdenes encadenadas dentro de bash -c '…'
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'unzip -t x.zip && unzip -o x.zip -d data/bronze'"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'git status && less -S .env'"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'git status && less -S secrets/keys.txt'"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'git status | cat .env'"}},
        # 7ª revisión (H20): en rsync -t es una opción sin valor; valor pegado a un bloque de opciones
        {"tool_name": "Bash", "tool_input": {"command": "rsync -t fresh.csv data/bronze/2026.csv"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -nf.env src"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -nfsecrets/keys.txt src"}},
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
        # 4ª revisión: falsos positivos en el uso diario
        {"tool_name": "Bash", "tool_input": {"command": "tar -czf /tmp/gold_backup.tgz data/gold"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar -tzf data/gold/backup.tgz"}},
        {"tool_name": "Bash", "tool_input": {"command": "unzip -l data/gold/exports.zip"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Compress-Archive -Path data/gold/exports -DestinationPath C:/tmp/e.zip"}},
        {"tool_name": "Bash", "tool_input": {"command": "ls data/gold | xargs wc -l"}},
        {"tool_name": "Bash", "tool_input": {"command": "find data/gold -name '*.json' | xargs wc -l"}},
        {"tool_name": "PowerShell", "tool_input": {"command":
            "Copy-Item data/gold/exports/a.json, data/gold/exports/b.json C:/tmp/out"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem data/gold/exports/*.json | Copy-Item -Destination C:/tmp/out"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp -r data/gold/exports /tmp/x"}},
        {"tool_name": "Bash", "tool_input": {"command": "git commit -m \"docs: prohibido hacer git push a main\""}},
        {"tool_name": "Bash", "tool_input": {"command": "rg -n \"\\.env\" src"}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -rn \".env\" scripts/"}},
        {"tool_name": "Bash", "tool_input": {"command": "rg -g \"*.py\" secrets ."}},
        {"tool_name": "PowerShell", "tool_input": {"command": "Select-String -Path src/*.py -Pattern \".env\""}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"import pandas as pd; print(pd.read_parquet('data/gold/x.parquet').head().to_json())\""}},
        {"tool_name": "Bash", "tool_input": {"command":
            "python -c \"import pandas as pd; df = pd.read_parquet('data/silver/games.parquet').copy(); print(df.shape)\""}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"print('data/gold/x'.replace('/', '-'))\""}},
        {"tool_name": "Bash", "tool_input": {"command": "git push -u origin claude/fix-main-bug"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"import secrets; print(secrets.token_hex(8))\""}},
        {"tool_name": "PowerShell", "tool_input": {"command": "$g = \"data/gold/exports\"; Get-ChildItem $g"}},
        # 5ª revisión (H12): falsos positivos de git, pytest y Python
        {"tool_name": "Bash", "tool_input": {"command": "git stash push -m \"wip antes de volver a main\""}},
        {"tool_name": "Bash", "tool_input": {"command": "git stash push src/main.py"}},
        {"tool_name": "Bash", "tool_input": {"command": "git log --oneline --grep \"push a main\""}},
        {"tool_name": "Bash", "tool_input": {"command": "git log --grep secrets"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -m pytest -k secrets"}},
        {"tool_name": "Bash", "tool_input": {"command": "python -c \"from secrets import token_hex; print(token_hex(4))\""}},
        {"tool_name": "PowerShell", "tool_input": {"command":
            "Copy-Item -Path data/gold/exports/a.json, data/gold/exports/b.json -Destination C:/tmp/out"}},
        {"tool_name": "Bash", "tool_input": {"command": "tar -czf /tmp/g.tgz -C data/gold ."}},
        {"tool_name": "Bash", "tool_input": {"command": "python -m pytest -q 2>&1 &"}},
        # 6ª revisión: lo legítimo sigue pasando
        {"tool_name": "PowerShell", "tool_input": {"command": "git -C \"Proyecto Capston\" push -u origin claude/T-02"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp data/gold/exports/champions.json \"/tmp/R&D #1/\""}},
        {"tool_name": "Bash", "tool_input": {"command": "rg -T js \"\\.env\" src"}},
        # 7ª revisión: lo legítimo sigue pasando
        {"tool_name": "Bash", "tool_input": {"command": "rsync -t data/gold/exports/champions.json /tmp/out/"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'git log --grep secrets && git status'"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'cd src && python -m pytest -q'"}},
        {"tool_name": "PowerShell", "tool_input": {"command": "pip install -rrequirements.txt"}},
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
