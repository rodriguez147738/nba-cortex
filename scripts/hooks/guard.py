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
SECRETS = re.compile(r"(^|[\\/\s\"'=:])(\.env(\.[\w-]+)?|secrets[\\/])(\s|$|[\"'])", re.I)
PUSH_MAIN = re.compile(r"\bgit\s+push\b[^\n;|&]*\b(main|master)\b", re.I)
PUSH_FORCE = re.compile(r"\bgit\s+push\b[^\n;|&]*(--force\b|-f\b)", re.I)
# Verbos que borran o sobrescriben (con sus alias de PowerShell). Solo cuentan en posición de comando: la palabra
# "del" de un texto en español ("el Python del entorno ... data/gold") no es el comando del de Windows.
DESTRUCTIVE_VERBS = {
    "rm", "rmdir", "rd", "ri", "del", "erase", "remove-item", "mv", "move", "mi", "move-item",
    "clear-content", "clc", "set-content", "sc", "add-content", "ac", "out-file", "tee", "tee-object", "truncate", "shred",
}
COMMAND_PREFIXES = {"sudo", "&", ".", "call", "cmd", "cmd.exe", "/c", "/k", "xargs", "command", "exec", "nohup"}
PROTECTED_IN_TEXT = re.compile(r"data[\\/](bronze|silver|gold)", re.I)
HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@|<<-?\s*['\"]?(\w+)['\"]?\n.*?\n\2\b", re.S)
EXECUTED_HERE_STRING = re.compile(r"\|\s*(iex|invoke-expression|powershell|pwsh|bash|sh|zsh|cmd)(\.exe)?\b", re.I)
STATEMENT_SPLIT = re.compile(r"\r?\n|;|&&|\|\||\||(?<![<>&])&(?![>&])")
REDIRECT_INTO_DATA = re.compile(r"(?<![-\w])\d?>{1,2}\s*[\"']?[^\s\"']*data[\\/](bronze|silver|gold)", re.I)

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


def _first_command(statement: str) -> str:
    """Primer token de una instrucción de shell, saltando prefijos como sudo, & o cmd /c."""
    tokens = statement.strip().lstrip("({").split()
    while tokens and tokens[0].lower().strip("\"'") in COMMAND_PREFIXES:
        tokens = tokens[1:]
    if not tokens:
        return ""
    return re.split(r"[\\/]", tokens[0].strip("\"'"))[-1].lower()


def shell_writes_protected_data(cmd: str) -> bool:
    """¿Borra o sobrescribe data/bronze|silver|gold? Se ignora el texto de here-strings (prompts, mensajes)."""
    # un here-string que se ejecuta como código (| iex, | bash...) sí cuenta
    code = cmd if EXECUTED_HERE_STRING.search(cmd) else HERE_STRING.sub(" ", cmd)
    for statement in STATEMENT_SPLIT.split(code):
        if not PROTECTED_IN_TEXT.search(statement):
            continue
        if _first_command(statement) in DESTRUCTIVE_VERBS or REDIRECT_INTO_DATA.search(statement):
            return True
    return False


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
        if re.search(r"\b(cat|type|Get-Content|more)\b[^\n;|&]*\.env\b", cmd, re.I):
            return "Lectura de secretos (.env) bloqueada."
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
