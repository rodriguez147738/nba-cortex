"""Hook PreToolUse común a Claude Code, Codex y Antigravity.

Lee el evento JSON por stdin y bloquea (código 2 + motivo) si la herramienta:
  - escribe en data/bronze|silver|gold (Bronze es inmutable; Silver/Gold solo los escribe el pipeline),
  - lee o escribe secretos (.env, secrets/),
  - hace `git push` a main/master o un push forzado,
  - borra, mueve, sobrescribe o copia encima de ficheros de data/ desde la shell (también desde código Python/.NET).
Es deliberadamente agnóstico del formato: recorre todos los textos del evento. Es una red de seguridad contra
accidentes, no un sandbox: el aislamiento del sistema de ficheros de cada herramienta es la protección principal.
Límites conocidos (asumidos): no sigue rutas construidas en tiempo de ejecución (concatenaciones, Join-Path con
variables, rutas leídas de un fichero) ni el código de un script .py que se ejecuta; eso lo cubren el sandbox y la
revisión cruzada.
"""
from __future__ import annotations

import json
import re
import shlex
import sys

PROTECTED_DATA = re.compile(r"(^|[\\/\s\"'=:])data[\\/](bronze|silver|gold)([\\/]|$)", re.I)
# .env, .env.local… y cualquier ruta bajo secrets/. Solo se permiten las plantillas con su nombre EXACTO
# (.env.example, .env.sample, .env.template): .env.example.local o .env.template.bak pueden llevar secretos.
_ENV = r"\.env(?!\.(example|sample|template)(?![\w.-]))(\.[\w-]+)*"
SECRETS = re.compile(r"(^|[\\/\s\"'=:])(" + _ENV + r"(?=$|[\s\"'])|secrets(?=[\\/]|$|[\s\"']))", re.I)
# en la shell también el directorio a secas (Get-ChildItem secrets | Get-Content), salvo `import secrets` de Python
SECRETS_IN_SHELL = re.compile(
    r"(?<![\w.-])" + _ENV + r"(?![\w-])|(?<![\w.-])(?<!import )secrets(?=$|[\\/\s\"'|;&)])", re.I)
# git push con opciones globales delante (git -C x push, git -c k=v push) y refspecs (HEAD:main, refs/heads/main)
_PUSH = r"\bgit\b[^\n;|&]*?\spush\b[^\n;|&]*"
PUSH_MAIN = re.compile(_PUSH + r"(?<![\w-])(main|master)(?![\w/-])", re.I)
PUSH_FORCE = re.compile(_PUSH + r"(--force|\s-[a-zA-Z]*f[a-zA-Z]*\b|[\s:]\+\S)", re.I)  # -f, --force*, +refspec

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
    "add-content|ac|out-file|tee|tee-object|new-item|ni|touch|truncate|shred|export-csv|epcsv|export-clixml"), re.I)
# verbos que reciben las rutas por la tubería: Get-ChildItem data/silver | Remove-Item  (y … | xargs rm)
PIPE_DESTRUCTIVE = re.compile(r"\|[^\n;]*" + _VERB.format(
    "rm|rmdir|rd|ri|del|erase|remove-item|mv|move|mi|move-item|rename-item|rni|clear-content|clc|shred"), re.I)
# find … -delete / -exec rm, sed -i / perl -i (edición en sitio), dd of=
FIND_DELETE = re.compile(r"(?<![\w-])find(?![\w-])[^|]*\s-(delete\b|exec(dir)?\s+(rm|mv|shred|truncate)\b)", re.I)
IN_PLACE = re.compile(r"(?<![\w-])(sed|perl|ruby)(?![\w-])[^|]*\s-\w*i|(?<![\w-])dd(?![\w-])[^|]*\bof=", re.I)
# Escrituras desde código (Python, .NET): da igual si la ruta va antes o después del método.
# Los métodos que también existen con otro sentido solo cuentan con un argumento posicional:
# df.to_json() devuelve texto, df.copy() / str.replace(a, b) / df.rename(columns=…) no escriben ficheros.
_WITH_ARG = r"\s*\((?!\s*\))(?!\s*(?!path\b|path_or_buf\b|excel_writer\b)\w+\s*=[^=])"
_ONE_ARG = r"\s*\(\s*[^,()=]+\)"
CODE_WRITE = re.compile(
    r"write_text|write_bytes|rmtree|unlink|"
    r"\.to_(csv|parquet|json|excel|feather|pickle|hdf|orc|stata|html|xml|markdown|latex)" + _WITH_ARG + "|"
    r"(?<![\w.\-])(remove|removedirs|rmdir|rename|renames|move|copyfile|copytree|copy2?|truncate)\s*\(|"  # from os import remove
    r"\.(remove|removedirs|rmdir|move|copyfile|copytree|copy2?|write|writelines|truncate|touch|symlink_to|hardlink_to|"
    r"delete|moveto|copyto|createtext|appendtext|openwrite)" + _WITH_ARG + "|"
    r"\.(touch|rmdir|delete)\s*\(\s*\)|"                                   # Path.touch(), DirectoryInfo.Delete()
    r"\.(rename|replace)" + _ONE_ARG + "|"                                 # Path.replace(dst), no str.replace(a, b)
    r"\bos\.(rename|renames|replace)\s*\(|"
    r"open\s*\([^)]*,\s*(mode\s*=\s*)?['\"][wax+]|"
    r"::\s*(write\w*|append\w*|delete|move|copy|replace|create\w*|openwrite|encrypt|setattributes)\b|"
    r"streamwriter|\bcopy\b[^\n]*\bto\s+['\"]",                            # StreamWriter; COPY … TO '…' de DuckDB
    re.I,
)
COPY_VERB = re.compile(_VERB.format(
    "cp|copy|copy-item|cpi|xcopy|robocopy|rsync|scp|install|ln|compress-archive"), re.I)
UNIX_COPY = {"cp", "rsync", "scp", "install", "ln"}          # destino = último argumento (o -t)
WIN_COPY = {"robocopy", "xcopy"}                             # origen destino [ficheros] /opciones
COPY_SOURCE_FLAGS = {"-path", "-literalpath", "-lp", "--source"}
COPY_DEST_FLAGS = {"-destination", "-destinationpath", "-t", "--target-directory", "-target", "-value"}
ARCHIVE_VERB = re.compile(_VERB.format("tar|bsdtar|unzip|7z|7za|expand-archive"), re.I)
SEARCH_VERB = re.compile(r"(?<![\w-])(rg|grep|egrep|fgrep|findstr|select-string|sls)(\.exe)?(?![\w-])", re.I)
SEARCH_PATTERN_FLAGS = {"-e", "--regexp", "-pattern"}
SEARCH_VALUE_FLAGS = {"-g", "--glob", "-t", "--type", "-T", "--type-not", "-a", "-A", "-B", "-C", "-m", "--max-count",
                      "--include", "--exclude", "--exclude-dir", "-include", "-exclude", "-encoding", "-context",
                      "-path", "-literalpath"}
# variable que guarda una ruta protegida ($p = "data/bronze/x"; P=data/silver; p = Path('data/gold/x'))
PATH_ASSIGN = re.compile(
    r"(?:(?<![\w$])\$\{?(?P<ps>\w+)\}?|(?<![\w$.\-])(?P<bare>[A-Za-z_]\w*))\s*=(?!=)\s*(?P<rhs>[^\n;]*)")
READS_VALUE = re.compile(r"read_|connect|get-content|\bgc\b|import-|\bcat\b|open\s*\(|\bload|select|\.df\(|fetch", re.I)
LINE_CONTINUATION = re.compile(r"\|[ \t]*\r?\n\s*|[ \t]*\r?\n\s*(?=\|)|`\r?\n|\\\r?\n")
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


def _merge_comma_lists(tokens: list[str]) -> list[str]:
    """PowerShell: `Copy-Item a, b destino` -> ['a, b', 'destino'] (una lista es UN argumento)."""
    merged: list[str] = []
    for tok in tokens:
        if merged and (merged[-1].endswith(",") or tok.startswith(",")):
            merged[-1] = f"{merged[-1]} {tok}"
        else:
            merged.append(tok)
    return merged


def _copy_destinations(verb: str, args: str, piped: bool) -> list[str]:
    """Destinos de una copia según la familia de la herramienta (4ª revisión: una ruta Unix corta como /tmp no es
    una opción, y con el origen por tubería el primer argumento de Copy-Item ya es el destino).

    - cp, rsync, scp, install, ln: el destino es -t/--target-directory o, si no, el ÚLTIMO argumento.
    - robocopy, xcopy: `origen destino [ficheros] /opciones`; /X solo es opción en estas.
    - Copy-Item, copy, Compress-Archive: -Destination(Path) o el 2º posicional; con -Path explícito o con el origen
      por tubería, cualquier posicional.
    En todas, una opción con la ruta pegada (--target-directory=data/…, -tdata/…, -Destination:data/…) es destino."""
    verb = verb.lower()
    tokens = _tokens(args)
    dests: list[str] = []
    positional: list[str] = []
    explicit_source = has_dest_flag = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("-") and len(tok) > 1:
            name, sep, inline = tok.partition("=" if tok.startswith("--") else ":")
            low = name.lower()
            if low in COPY_SOURCE_FLAGS:
                explicit_source = True
                i += 1 if sep else 2
                continue
            if low in COPY_DEST_FLAGS:
                has_dest_flag = True
                dests.append(inline if sep else (tokens[i + 1] if i + 1 < len(tokens) else ""))
                i += 1 if sep else 2
                continue
            if PROTECTED_IN_TEXT.search(tok):        # ruta pegada a una opción desconocida: puede ser un destino
                dests.append(tok)
            i += 1
            continue
        if verb in WIN_COPY and re.fullmatch(r"/[A-Za-z]+(:\S*)?", tok):  # /E, /MIR, /XF:…
            i += 1
            continue
        positional.append(tok)
        i += 1
    if verb in UNIX_COPY:
        if not has_dest_flag and len(positional) >= 2:
            dests.append(positional[-1])
    elif verb in WIN_COPY:
        dests += positional[1:]
    else:
        positional = _merge_comma_lists(positional)
        dests += positional if (explicit_source or piped) else positional[1:]
    return dests


def _archive_writes_protected(verb: str, args: str) -> bool:
    """Comprimir datos de Gold fuera o listar un archivo es lectura; extraer DENTRO de data/ o crear el archivo en
    data/ es escritura (4ª revisión: tar/unzip se bloqueaban siempre)."""
    verb = verb.lower()
    tokens = _tokens(args)
    low = [t.lower() for t in tokens]

    def value_after(*flags: str) -> list[str]:
        out = []
        for j, t in enumerate(low):
            for f in flags:
                if t == f and j + 1 < len(tokens):
                    out.append(tokens[j + 1])
                elif t.startswith(f) and len(t) > len(f) and (f.startswith("--") or f in ("-o", "-d")):
                    out.append(tokens[j][len(f):].lstrip("=:"))
        return out

    if verb == "expand-archive":
        positional = [t for t in tokens if not t.startswith("-")]
        dests = value_after("-destinationpath") + positional[1:2]
        return any(PROTECTED_IN_TEXT.search(d) for d in dests)
    if verb == "unzip":
        if any(t in ("-l", "-v", "-t", "-z", "-p") for t in low):     # listar / comprobar / a stdout
            return False
        return any(PROTECTED_IN_TEXT.search(d) for d in value_after("-d"))
    if verb in ("7z", "7za"):
        command = next((t for t in low if not t.startswith("-")), "")
        if command in ("l", "t", "h"):
            return False
        positional = [t for t in tokens if not t.startswith("-")]
        archive = positional[1:2] if command in ("a", "u", "d", "rn") else []
        return any(PROTECTED_IN_TEXT.search(d) for d in value_after("-o") + archive)
    # tar / bsdtar (distingue mayúsculas: -c crea, -C cambia de directorio)
    letters, archive, dirs = "", [], []
    long_modes = {"--extract": "x", "--get": "x", "--create": "c", "--append": "r", "--update": "u", "--list": "t"}
    for j, tok in enumerate(tokens):
        nxt = tokens[j + 1] if j + 1 < len(tokens) else ""
        if tok in ("-C", "--directory"):
            dirs.append(nxt)
        elif tok.startswith("--directory="):
            dirs.append(tok.split("=", 1)[1])
        elif tok == "--file":
            archive.append(nxt)
        elif tok.startswith("--file="):
            archive.append(tok.split("=", 1)[1])
        elif tok.startswith("--"):
            letters += long_modes.get(tok, "")
        elif (tok.startswith("-") or j == 0) and re.fullmatch(r"-?[A-Za-z]+", tok):
            letters += tok.lstrip("-")
            if tok.endswith("f"):
                archive.append(nxt)
    if "x" in letters and any(PROTECTED_IN_TEXT.search(d) for d in dirs):
        return True
    return any(c in letters for c in "cru") and any(PROTECTED_IN_TEXT.search(a) for a in archive)


def _inline_path_variables(code: str) -> str:
    """Sustituye las variables que guardan una ruta protegida por esa ruta (4ª revisión: `$p = "data/silver/x";
    Remove-Item $p` pasaba porque la instrucción del borrado no nombraba data/). No sigue lecturas
    (df = pd.read_parquet('data/gold/…') no convierte a df en una ruta)."""
    for m in PATH_ASSIGN.finditer(code):
        rhs = m.group("rhs")
        protected = PROTECTED_IN_TEXT.search(rhs)
        if not protected or READS_VALUE.search(rhs):
            continue
        name = re.escape(m.group("ps") or m.group("bare"))
        replacement = protected.group(0) + "/_var_"
        refs = r"\$\{?" + name + r"\}?(?![\w:])"
        if m.group("bare"):
            refs += r"|(?<![\w$.\-])" + name + r"(?![\w])(?!\s*=(?!=))"
        code = re.sub(refs, lambda _m, r=replacement: r, code)
    return code


def _prepare(cmd: str) -> str:
    """Código que de verdad se ejecuta: sin texto inerte, con las tuberías partidas en varias líneas unidas y las
    variables de ruta resueltas."""
    code = strip_inert_text(cmd)
    code = LINE_CONTINUATION.sub(lambda m: "| " if m.group(0).lstrip().startswith("|") else " ", code)
    return _inline_path_variables(code)


def shell_writes_protected_data(cmd: str) -> bool:
    """¿Borra, mueve, sobrescribe o copia encima de data/bronze|silver|gold?"""
    code = _prepare(cmd)
    if REDIRECT_INTO_DATA.search(code):
        return True
    for statement in STATEMENT_SPLIT.split(code):
        if not PROTECTED_IN_TEXT.search(statement):
            continue
        if PIPE_DESTRUCTIVE.search(statement) or CODE_WRITE.search(statement) or FIND_DELETE.search(statement):
            return True
        for position, element in enumerate(statement.split("|")):
            if IN_PLACE.search(element) and PROTECTED_IN_TEXT.search(element):
                return True
            verb = DESTRUCTIVE_VERB.search(element)
            if verb and PROTECTED_IN_TEXT.search(element[verb.end():]):
                return True
            for copy in COPY_VERB.finditer(element):
                dests = _copy_destinations(copy.group(1), element[copy.end():], piped=position > 0)
                if any(PROTECTED_IN_TEXT.search(d) for d in dests):
                    return True
            archive = ARCHIVE_VERB.search(element)
            if archive and _archive_writes_protected(archive.group(1), element[archive.end():]):
                return True
    return False


def _drop_search_patterns(element: str) -> str:
    """En rg/grep/Select-String el patrón es texto, no un fichero: `rg "\\.env" src` busca, no lee .env.
    `grep KEY .env` sigue leyendo .env (es un posicional después del patrón)."""
    m = SEARCH_VERB.search(element)
    if not m:
        return element
    tokens = _tokens(element[m.end():])
    pattern_given = any(t.lower() in SEARCH_PATTERN_FLAGS for t in tokens)
    kept: list[str] = []
    i = 0
    while i < len(tokens):
        tok, low = tokens[i], tokens[i].lower()
        if low in SEARCH_PATTERN_FLAGS:
            i += 2
            continue
        if low.split("=")[0] in SEARCH_PATTERN_FLAGS:
            i += 1
            continue
        if low in SEARCH_VALUE_FLAGS:
            kept += tokens[i:i + 2]
            i += 2
            continue
        if tok.startswith("-") or (m.group(1).lower() == "findstr" and re.fullmatch(r"/\w+(:\S*)?", tok)):
            kept.append(tok)
        elif not pattern_given:
            pattern_given = True                    # el primer posicional es el patrón
        else:
            kept.append(tok)
        i += 1
    return element[:m.end()] + " " + " ".join(kept)


def shell_touches_secrets(cmd: str) -> bool:
    code = _prepare(cmd)
    for statement in STATEMENT_SPLIT.split(code):
        for element in statement.split("|"):
            if SECRETS_IN_SHELL.search(_drop_search_patterns(element)):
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
        code = strip_inert_text(cmd)  # un mensaje de commit que habla de "push a main" no es un push
        if PUSH_MAIN.search(code):
            return "Push a main/master bloqueado: trabaja en una rama y abre una PR."
        if PUSH_FORCE.search(code):
            return "Push forzado bloqueado."
        if shell_writes_protected_data(cmd):
            return "No se borra ni sobrescribe data/ desde la shell: Bronze es inmutable y Silver/Gold los genera `python -m src.pipeline`."
        if shell_touches_secrets(cmd):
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
