"""Hook PreToolUse común a Claude Code, Codex y Antigravity.

Lee el evento JSON por stdin y bloquea (código 2 + motivo) si la herramienta:
  - escribe en data/bronze|silver|gold (Bronze es inmutable; Silver/Gold solo los escribe el pipeline),
  - lee o escribe secretos (.env, secrets/),
  - hace `git push` a main/master o un push forzado,
  - borra o sobrescribe ficheros de data/ desde la shell.
Es deliberadamente agnóstico del formato: recorre todos los textos del evento.
"""
from __future__ import annotations

import json
import re
import sys

PROTECTED_DATA = re.compile(r"(^|[\\/\s\"'=:])data[\\/](bronze|silver|gold)([\\/]|$)", re.I)
# .env, .env.local… y cualquier ruta bajo secrets/ (antes "secrets/clave.json" se escapaba)
SECRETS = re.compile(r"(^|[\\/\s\"'=:])(\.env(\.[\w.-]+)?(?=$|[\s\"'])|secrets(?=[\\/]|$|[\s\"']))", re.I)
PUSH_MAIN = re.compile(r"\bgit\s+push\b[^\n;|&]*\b(main|master)\b", re.I)
PUSH_FORCE = re.compile(r"\bgit\s+push\b[^\n;|&]*(--force\b|-f\b)", re.I)

# Shell. Criterio conservador: un verbo destructivo en CUALQUIER posición de un segmento (también dentro de
# if {…}, bash -c "…", heredocs…) junto a una ruta protegida bloquea. Lo único que se ignora es el texto de un
# here-string de PowerShell que no se ejecuta (prompts para otras IAs, mensajes): de ahí venía el falso positivo
# del español "el Python del entorno … data/gold".
_P = r"data[\\/](bronze|silver|gold)"
SEGMENT = r"[^\n;|&]*"
DESTRUCTIVE = re.compile(
    r"(?<![\w-])(rm|rmdir|rd|ri|del|erase|remove-item|mv|move|mi|move-item|rename-item|rni|ren|clear-content|clc|"
    r"set-content|sc|add-content|ac|out-file|tee|tee-object|new-item|ni|touch|truncate|shred|"
    r"rmtree|unlink|remove|to_csv|to_parquet|write_text|write_bytes)(?![\w-])" + SEGMENT + _P,
    re.I,
)
COPY = re.compile(r"(?<![\w-])(cp|copy|copy-item|cpi|xcopy|robocopy|rsync|scp|install)(?![\w-])(" + SEGMENT + ")", re.I)
REDIRECT_INTO_DATA = re.compile(r"(?<![-=<])\d?>{1,2}\s*[\"']?[^\s\"'|;&]*" + _P, re.I)
PS_HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.S)
# si el comando ejecuta texto (iex, -Command, bash -c…), un here-string puede ser código: no se ignora nada
_SHELLS = r"(powershell|pwsh|bash|sh|zsh|cmd|python\d?)(\.exe)?"
EXECUTES_TEXT = re.compile(
    r"(?<![\w-])(iex|invoke-expression|invoke-command|icm|start-process|scriptblock)(?![\w-])"
    r"|(?<![\w-])" + _SHELLS + r"\b[^\n;|&]*?\s[-/](c|k|command|encodedcommand)\b"  # bash -c, cmd /c, pwsh -Command
    r"|\|\s*" + _SHELLS + r"\b"                                                      # … | bash
    r"|<<",                                                                          # heredoc: siempre es código
    re.I,
)
READ_SECRETS = re.compile(
    r"(?<![\w-])(cat|type|get-content|gc|more|less|head|tail|select-string|sls|grep|rg|findstr|cp|copy|copy-item|"
    r"open)(?![\w-])" + SEGMENT + r"(\.env\b|secrets[\\/])",
    re.I,
)

WRITE_TOOLS = re.compile(r"edit|write|patch|create|replace|notebook|save", re.I)
READ_TOOLS = re.compile(r"read|view|open|cat", re.I)
SHELL_TOOLS = re.compile(r"bash|shell|powershell|exec|command|terminal|run", re.I)


def strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in strings(v)]
    return []


PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete|Move to:?) File: (.+)$|^\*\*\* Move to: (.+)$", re.M)


def target_paths(obj) -> list[str]:
    """Rutas destino de una herramienta de ficheros (no el contenido que se escribe)."""
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = str(k).lower()
            if isinstance(v, str) and any(w in key for w in ("path", "file", "target", "uri")):
                found.append(v)
            elif isinstance(v, (dict, list)):
                found.extend(target_paths(v))
            elif isinstance(v, str) and "*** " in v:
                found.extend(a or b for a, b in PATCH_FILE.findall(v))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(target_paths(v))
    elif isinstance(obj, str) and "*** " in obj:
        found.extend(a or b for a, b in PATCH_FILE.findall(obj))
    return found


def _copy_destination(args: str) -> str:
    """Destino de cp/Copy-Item…: el valor de -Destination/-t o el último argumento que no es una opción."""
    tokens = [t.strip("\"'") for t in args.split()]
    for i, tok in enumerate(tokens[:-1]):
        if tok.lower() in ("-destination", "-destinationpath", "-t", "--target-directory"):
            return tokens[i + 1]
    # opciones: -x, --xx y las de Windows tipo /E o /MIR (una ruta como /tmp/ no es una opción)
    plain = [t for t in tokens if t and not t.startswith("-") and not re.fullmatch(r"/[A-Za-z]{1,4}(:\S*)?", t)]
    return plain[-1] if plain else ""


def shell_writes_protected_data(cmd: str) -> bool:
    """¿Borra, mueve, sobrescribe o copia encima de data/bronze|silver|gold?"""
    code = cmd if EXECUTES_TEXT.search(cmd) else PS_HERE_STRING.sub(" ", cmd)
    if DESTRUCTIVE.search(code) or REDIRECT_INTO_DATA.search(code):
        return True
    # copiar DESDE data/ está permitido (exportar resultados); copiar HACIA data/ no
    return any(re.search(_P, _copy_destination(m.group(2)), re.I) for m in COPY.finditer(code))


def decide(event: dict) -> str | None:
    """Devuelve el motivo de bloqueo o None si se permite."""
    tool = str(event.get("tool_name") or event.get("tool") or event.get("name") or "")
    payload = event.get("tool_input") or event.get("input") or event.get("args") or event.get("arguments") or {}
    texts = strings(payload)
    if not texts:
        return None

    if SHELL_TOOLS.search(tool):
        cmd = "\n".join(texts)
        if PUSH_MAIN.search(cmd):
            return "Push a main/master bloqueado: trabaja en una rama y abre una PR."
        if PUSH_FORCE.search(cmd):
            return "Push forzado bloqueado."
        if shell_writes_protected_data(cmd):
            return "No se borra ni sobrescribe data/ desde la shell: Bronze es inmutable y Silver/Gold los genera `python -m src.pipeline`."
        if READ_SECRETS.search(cmd):
            return "Lectura de secretos (.env, secrets/) bloqueada."
        return None

    paths = [" " + p.strip() for p in target_paths(payload)]
    if WRITE_TOOLS.search(tool):
        for p in paths:
            if PROTECTED_DATA.search(p):
                return "data/bronze es inmutable y data/silver|gold solo los escribe el pipeline (python -m src.pipeline)."
            if SECRETS.search(p + " "):
                return "Escritura en secretos (.env, secrets/) bloqueada."
        return None

    if READ_TOOLS.search(tool):
        for p in paths:
            if SECRETS.search(p + " "):
                return "Lectura de secretos (.env, secrets/) bloqueada."
    return None


def main() -> int:
    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return 0
    reason = decide(event)
    if reason is None:
        return 0
    # stdout JSON (Antigravity/Codex entienden decision/permissionDecision) + stderr y código 2 (Claude/Codex)
    print(json.dumps({"decision": "deny", "permissionDecision": "deny", "reason": reason}))
    print(f"[guard] {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
