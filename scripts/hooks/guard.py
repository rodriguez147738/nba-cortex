"""Hook PreToolUse común a Claude Code, Codex y Antigravity.

Lee el evento JSON por stdin y bloquea (código 2 + motivo) si la herramienta:
  - escribe en data/bronze|silver|gold (Bronze es inmutable; Silver/Gold solo los escribe el pipeline),
  - lee o escribe secretos (.env, secrets/),
  - hace `git push` a main/master o un push forzado,
  - borra, mueve, sobrescribe o copia encima de ficheros de data/ desde la shell (también desde código Python/.NET).
Es deliberadamente agnóstico del formato: recorre todos los textos del evento. Es una red de seguridad contra
accidentes, no un sandbox: el aislamiento del sistema de ficheros de cada herramienta es la protección principal.
"""
from __future__ import annotations

import json
import re
import shlex
import sys

PROTECTED_DATA = re.compile(r"(^|[\\/\s\"'=:])data[\\/](bronze|silver|gold)([\\/]|$)", re.I)
# .env, .env.local… (no las plantillas .env.example/.sample/.template) y cualquier ruta bajo secrets/
_ENV = r"\.env(?!\.(example|sample|template)\b)(\.[\w-]+)*"
SECRETS = re.compile(r"(^|[\\/\s\"'=:])(" + _ENV + r"(?=$|[\s\"'])|secrets(?=[\\/]|$|[\s\"']))", re.I)
SECRETS_IN_SHELL = re.compile(r"(?<![\w.-])" + _ENV + r"(?![\w-])|(?<![\w-])secrets[\\/]", re.I)
PUSH_MAIN = re.compile(r"\bgit\s+push\b[^\n;|&]*\b(main|master)\b", re.I)
PUSH_FORCE = re.compile(r"\bgit\s+push\b[^\n;|&]*(--force\b|-f\b)", re.I)

# ---------------------------------------------------------------------------------------------------------------
# Shell. Criterio conservador: ante la duda, se bloquea. Se analiza el comando tras quitar SOLO el texto inerte
# (que la shell nunca ejecuta): here-strings literales de PowerShell (@'…'@), here-strings expandibles sin $(…) y
# mensajes de `git commit -m` sin expresiones. Así un prompt en español ("el Python del entorno … data/gold") no
# dispara el bloqueo, pero un borrado dentro de if {…}, bash -c "…", un heredoc o $(…) sí.
# ---------------------------------------------------------------------------------------------------------------
_P = r"data[\\/](bronze|silver|gold)"
PROTECTED_IN_TEXT = re.compile(_P, re.I)
_VERB = r"(?<![\w-])({})(?![\w-])"
DESTRUCTIVE_VERB = re.compile(_VERB.format(
    "rm|rmdir|rd|ri|del|erase|remove-item|mv|move|mi|move-item|rename-item|rni|ren|clear-content|clc|set-content|sc|"
    "add-content|ac|out-file|tee|tee-object|new-item|ni|touch|truncate|shred|unzip|expand-archive|tar"), re.I)
# verbos que reciben las rutas por la tubería: Get-ChildItem data/silver | Remove-Item
PIPE_DESTRUCTIVE = re.compile(r"\|[^\n;]*" + _VERB.format(
    "rm|rmdir|rd|ri|del|erase|remove-item|mv|move|mi|move-item|rename-item|rni|clear-content|clc|xargs"), re.I)
# escrituras desde código (Python, .NET): da igual si la ruta va antes o después del método
CODE_WRITE = re.compile(
    r"(write_text|write_bytes|to_csv|to_parquet|to_json|to_excel|to_feather|rmtree|unlink|os\.remove|os\.rename|"
    r"os\.replace|shutil\.(move|copy\w*)|\.write\s*\(|open\s*\([^)]*,\s*(mode\s*=\s*)?['\"][wax+]|"
    r"::\s*(write|append)all\w*|::\s*(delete|move|copy|replace|create)\b)",
    re.I,
)
COPY_VERB = re.compile(_VERB.format("cp|copy|copy-item|cpi|xcopy|robocopy|rsync|scp|install|ln|new-item"), re.I)
COPY_SOURCE_FLAGS = {"-path", "-literalpath", "-lp", "--source"}
COPY_DEST_FLAGS = {"-destination", "-destinationpath", "-t", "--target-directory", "-target", "-value"}
REDIRECT_INTO_DATA = re.compile(
    r"\d?>{1,2}\s*(\"[^\"\n]*" + _P + r"|'[^'\n]*" + _P + r"|[^\s\"'|;&]*" + _P + r")", re.I)
PS_LITERAL_HERE_STRING = re.compile(r"@'\r?\n.*?\r?\n'@", re.S)
PS_EXPANDABLE_HERE_STRING = re.compile(r"@\"\r?\n(?:(?!\$\().)*?\r?\n\"@", re.S)  # sin $(…), no ejecuta nada
COMMIT_MESSAGE = re.compile(
    r"(\bgit\b[^\n;|&]*?\bcommit\b[^\n;|&]*?\s(?:-m|--message)(?:\s+|=))('[^'\n]*'|\"[^\"$`\n]*\")", re.I)
# si el comando ejecuta texto (iex, bash -c, cmd /c, heredoc…), lo "inerte" puede ser código: no se quita nada
_SHELLS = r"(powershell|pwsh|bash|sh|zsh|cmd|python\d?)(\.exe)?"
EXECUTES_TEXT = re.compile(
    r"(?<![\w-])(iex|invoke-expression|invoke-command|icm|start-process|scriptblock)(?![\w-])"
    r"|(?<![\w-])" + _SHELLS + r"\b[^\n;|&]*?\s[-/](c|k|command|encodedcommand)\b"  # bash -c, cmd /c, pwsh -Command
    r"|\|\s*" + _SHELLS + r"\b"                                                      # … | bash
    r"|<<",                                                                          # heredoc: siempre es código
    re.I,
)
STATEMENT_SPLIT = re.compile(r"\r?\n|;|&&|\|\|")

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


def strip_inert_text(cmd: str) -> str:
    """Quita el texto que la shell nunca ejecuta (prompts, mensajes). Si el comando ejecuta texto (iex, | bash…),
    no quita nada. Esa decisión se toma sobre el código ya sin el texto inerte: la palabra "python -c" dentro de un
    prompt no ejecuta nada; un "| iex" fuera de él, sí."""
    code = PS_LITERAL_HERE_STRING.sub(" ", cmd)
    code = PS_EXPANDABLE_HERE_STRING.sub(" ", code)
    code = COMMIT_MESSAGE.sub(r"\1''", code)
    return cmd if EXECUTES_TEXT.search(code) else code


def _tokens(text: str) -> list[str]:
    """Argumentos respetando comillas (rutas con espacios)."""
    try:
        parts = shlex.split(text, posix=False)
    except ValueError:  # comillas sin cerrar: se analiza igualmente, de forma conservadora
        parts = text.split()
    return [p.strip("\"'") for p in parts]


def _copy_writes_protected(args: str) -> bool:
    """Copia/enlace: el origen es -Path o el primer argumento posicional; CUALQUIER otro argumento puede ser un
    destino (también con opciones detrás, filtros de robocopy o -Destination:valor). Copiar DESDE data/ se permite."""
    tokens = _tokens(args)
    positional: list[str] = []
    explicit_source = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        name, _, inline = tok.partition(":") if tok.startswith("-") else (tok, "", "")
        low = name.lower()
        if low in COPY_DEST_FLAGS:
            value = inline or (tokens[i + 1] if i + 1 < len(tokens) else "")
            if PROTECTED_IN_TEXT.search(value):
                return True
            i += 1 if inline else 2
            continue
        if low in COPY_SOURCE_FLAGS:
            explicit_source = True
            i += 1 if inline else 2
            continue
        if not tok.startswith("-") and not re.fullmatch(r"/[A-Za-z]{1,4}(:\S*)?", tok):  # /E, /MIR: opciones
            positional.append(tok)
        i += 1
    candidates = positional if explicit_source else positional[1:]
    return any(PROTECTED_IN_TEXT.search(t) for t in candidates)


def shell_writes_protected_data(cmd: str) -> bool:
    """¿Borra, mueve, sobrescribe o copia encima de data/bronze|silver|gold?"""
    code = strip_inert_text(cmd)
    if REDIRECT_INTO_DATA.search(code):
        return True
    for statement in STATEMENT_SPLIT.split(code):
        if not PROTECTED_IN_TEXT.search(statement):
            continue
        if PIPE_DESTRUCTIVE.search(statement) or CODE_WRITE.search(statement):
            return True
        for element in statement.split("|"):
            verb = DESTRUCTIVE_VERB.search(element)
            if verb and PROTECTED_IN_TEXT.search(element[verb.end():]):
                return True
            for copy in COPY_VERB.finditer(element):
                if _copy_writes_protected(element[copy.end():]):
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
        if SECRETS_IN_SHELL.search(strip_inert_text(cmd)):
            return "Acceso a secretos (.env, secrets/) desde la shell bloqueado (lectura o escritura)."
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
