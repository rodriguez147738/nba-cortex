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
# En la shell también el directorio a secas (Get-ChildItem secrets | Get-Content) y pegado a una opción corta
# (grep -f.env). Se excluye solo el módulo de Python: `import secrets` y `from secrets import …` (6ª revisión: la
# excepción anterior también dejaba pasar `tar --files-from secrets/keys.txt`).
_PATH_START = r"(?:(?<![\w.-])|(?<=\s-[A-Za-z]))"
SECRETS_IN_SHELL = re.compile(
    _PATH_START + _ENV + r"(?![\w-])|" + _PATH_START + r"(?<!import )secrets(?!\s+import\b)(?=$|[\\/\s\"'|;&)])",
    re.I)
# texto que no es una ruta: mensajes y búsquedas de git (--grep, -S, -G, --author, -m) y selección de tests (-k, -m)
GIT_TEXT_ARGS = re.compile(r"(?:--grep|--author|--message|-[SGm])(?:=|\s+)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s|;&]+)")
PYTEST_TEXT_ARGS = re.compile(r"\s-[km](?:=|\s+)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s|;&]+)")
# git push con opciones globales delante (git -C x push, git -c k=v push) y refspecs (HEAD:main, refs/heads/main).
# Solo cuenta si `push` es el SUBCOMANDO: `git stash push -m main` no publica nada (5ª revisión). También git.exe,
# "…\git.exe" entre comillas y opciones globales con valores entrecomillados: git -C "Proyecto Capston" push (6ª).
_QARG = r"(?:\"[^\"\n]*\"|'[^'\n]*'|\S+)"
_PUSH = (r"\bgit(?:\.exe)?[\"']?(?:\s+(?:-[Cc]\s+" + _QARG + r"|--(?:git-dir|work-tree|namespace|exec-path)\s+" + _QARG
         + r"|--?[\w-]+(?:=" + _QARG + r")?))*\s+push\b[^\n;|&]*")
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
# Criterio conservador (5ª revisión): con CUALQUIER argumento cuentan como escritura (to_csv(index=False, path_or_buf=…),
# shutil.copy(src=…, dst=…)). Solo se excluye la llamada vacía, que no escribe: df.to_json() devuelve texto y
# df.copy() copia en memoria. str.replace(a, b) tampoco: rename/replace solo cuentan con un argumento.
_WITH_ARG = r"\s*\((?!\s*\))"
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
UNIX_COPY = {"cp", "rsync", "scp", "install", "ln"}
WIN_COPY = {"robocopy", "xcopy"}                             # /X solo es opción en estas
COPY_SOURCE_FLAGS = {"-path", "-literalpath", "-lp", "--source"}
COPY_DEST_FLAGS = {"-destination", "-destinationpath", "-t", "--target-directory", "-target", "-value"}
ARCHIVE_VERB = re.compile(_VERB.format("tar|bsdtar|unzip|7z|7za|expand-archive"), re.I)
SEARCH_VERB = re.compile(r"(?<![\w-])(rg|grep|egrep|fgrep|findstr|select-string|sls)(\.exe)?(?![\w-])", re.I)
# Solo se ignora el patrón en la forma simple `rg [opciones conocidas] PATRÓN [rutas]` (5ª revisión: con -e, -f,
# --regexp=… o una opción desconocida delante, el primer posicional puede ser ya un fichero y no se quita nada).
SEARCH_BOOL_LETTERS = set("rRniIlLcwvHhsFEoxqP")
SEARCH_BOOL_LONG = {"--line-number", "--ignore-case", "--smart-case", "--files-with-matches", "--count", "--recursive",
                    "--word-regexp", "--fixed-strings", "--invert-match", "--hidden", "--no-heading", "--no-ignore",
                    "--only-matching", "--with-filename", "--no-filename", "--extended-regexp", "--perl-regexp"}
# opciones con valor según la herramienta (6ª revisión: en grep, -T es booleana; en rg, --type-not TIPO)
SEARCH_VALUE_FLAGS = {"-A", "-B", "-C", "-m", "--max-count", "--include", "--exclude", "--exclude-dir"}
RG_VALUE_FLAGS = SEARCH_VALUE_FLAGS | {"-g", "--glob", "-t", "--type", "-T", "--type-not"}
SEARCH_VALUE_PREFIXES = ("--glob=", "--type=", "--include=", "--exclude=", "--exclude-dir=", "--max-count=",
                         "--color=", "--colour=")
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
STATEMENT_SPLIT = re.compile(r"\r?\n|;|&&|\|\||(?<![&>])&(?![&>\d])")  # también `cmd & otro` (segundo plano)
PIPE = re.compile(r"\|")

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


def _raw_tokens(text: str) -> list[str]:
    try:
        return shlex.split(text, posix=False)       # conserva las comillas: "stats #1.csv" es un solo token
    except ValueError:  # comillas sin cerrar: se analiza igualmente, de forma conservadora
        return text.split()


def _tokens(text: str) -> list[str]:
    """Argumentos respetando comillas (rutas con espacios)."""
    return [p.strip("\"'") for p in _raw_tokens(text)]


def _args(text: str) -> list[str]:
    """Argumentos sin el ruido de shell que no es un argumento: comentario final (# fuera de comillas),
    redirecciones (2>&1, > log, < in) y & de segundo plano (6ª revisión: respetando las comillas)."""
    out: list[str] = []
    skip_next = False
    for raw in _raw_tokens(text):
        if skip_next:
            skip_next = False
            continue
        if raw.startswith("#"):
            break
        if re.fullmatch(r"\d*>>?|\d*<|\*>>?", raw):   # redirección con el destino en el token siguiente
            skip_next = True
            continue
        if re.fullmatch(r"&|(\d|\*)?>>?&\d+|(\d|\*)?>>?\S+|\d*<\S+", raw):
            continue
        out.append(raw.strip("\"'"))
    return out


def _quoted_mask(text: str) -> list[bool]:
    """True en cada carácter que está dentro de comillas simples o dobles."""
    mask, quote = [], None
    for ch in text:
        if quote:
            mask.append(True)
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            mask.append(True)
        else:
            mask.append(False)
    return mask


def _split_outside_quotes(text: str, pattern: re.Pattern) -> list[str]:
    """Separa por `pattern` solo fuera de comillas (6ª revisión: "A&B.csv" o "C:/R&D/…" no son dos órdenes)."""
    quoted = _quoted_mask(text)
    parts, start = [], 0
    for m in pattern.finditer(text):
        if m.start() < len(quoted) and quoted[m.start()]:
            continue
        parts.append(text[start:m.start()])
        start = m.end()
    parts.append(text[start:])
    return parts


def _with_inner_parts(parts: list[str], pattern: re.Pattern) -> list[str]:
    """7ª revisión: dentro de `bash -c '…'` (o iex, cmd /c…) las comillas encierran código, no un argumento: además
    de la orden entera se analizan sus trozos separados sin respetar comillas (criterio conservador)."""
    extra = [p for part in parts if EXECUTES_TEXT.search(part) for p in pattern.split(part)]
    return parts + [p for p in extra if p.strip() and p not in parts]


def _statements(code: str) -> list[str]:
    return _with_inner_parts(_split_outside_quotes(code, STATEMENT_SPLIT), STATEMENT_SPLIT)


def _pipeline(statement: str) -> list[str]:
    return _with_inner_parts(_split_outside_quotes(statement, PIPE), PIPE)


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
    """Posibles destinos de una copia. Criterio conservador (5ª revisión): el ÚNICO argumento que se da por origen es
    el primero (o -Path); cualquier otro puede ser un destino. Así no importa si detrás vienen opciones con valor,
    redirecciones o comentarios. Copiar desde data/ a otro sitio se permite; copiar varios ficheros de data/ con cp
    se bloquea (usar Copy-Item a, b destino, o un fichero cada vez).

    - Con el origen por tubería (… | Copy-Item x) o con -Path explícito, todos los posicionales son destinos.
    - Con -t/--target-directory (cp, rsync), los posicionales son todos orígenes.
    - En robocopy/xcopy, /X son opciones; en el resto, /tmp es una ruta.
    - Una opción con la ruta pegada (--target-directory=data/…, -tdata/…, -Destination:data/…) es destino."""
    verb = verb.lower()
    tokens = _args(args)
    dests: list[str] = []
    positional: list[str] = []
    explicit_source = target_dir = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("-") and len(tok) > 1:
            name, sep, inline = tok.partition("=" if tok.startswith("--") else ":")
            # opciones cortas de Unix distinguen mayúsculas (cp -t DIR ≠ cp -T); las de PowerShell no (-Path = -path)
            low = name if re.fullmatch(r"-[A-Za-z]", name) else name.lower()
            if low in COPY_SOURCE_FLAGS:
                explicit_source = True
                i += 1 if sep else 2
                while not sep and i < len(tokens) and tokens[i - 1].endswith(","):  # -Path a, b, c
                    i += 1
                continue
            if low == "-t" and re.match(r"(rsync|scp)\b", verb):   # 7ª revisión: en rsync -t = conservar fechas
                i += 1
                continue
            if low in COPY_DEST_FLAGS:
                target_dir = target_dir or low in ("-t", "--target-directory")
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
    positional = _merge_comma_lists(positional)
    if verb in UNIX_COPY and target_dir:
        return dests
    return dests + (positional if (explicit_source or piped) else positional[1:])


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
    # tar / bsdtar, criterio conservador (5ª revisión): listar es lectura; crear permite data/ SOLO como entrada
    # (argumento suelto o tras -C); cualquier otro uso con data/ (extraer, -Cdata/…, -fdata/…, --file=data/…) bloquea.
    tokens = _args(args)
    if not any(PROTECTED_IN_TEXT.search(t) for t in tokens):
        return False
    letters, archive_idx, inputs = "", set(), set()
    long_modes = {"--extract": "x", "--get": "x", "--create": "c", "--append": "r", "--update": "u", "--list": "t"}
    for j, tok in enumerate(tokens):
        if tok in ("-C", "--directory"):
            inputs.add(j + 1)                        # en modo creación, -C dir es de dónde se lee
        elif tok == "--file" or tok == "-f":
            archive_idx.add(j + 1)
        elif tok.startswith("--"):
            letters += long_modes.get(tok, "")
        elif (tok.startswith("-") or j == 0) and re.fullmatch(r"-?[A-Za-z]+", tok):
            letters += tok.lstrip("-")
            if tok.endswith("f"):
                archive_idx.add(j + 1)
    if "t" in letters and not any(c in letters for c in "xcru"):
        return False                                 # solo listar
    if "c" not in letters or any(c in letters for c in "xru"):
        return True                                  # extraer / añadir / modo desconocido con data/ delante
    for j, tok in enumerate(tokens):
        if not PROTECTED_IN_TEXT.search(tok):
            continue
        if j in archive_idx or (tok.startswith("-") and j not in inputs):
            return True                              # el archivo creado o una opción con la ruta pegada
    return False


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
    for statement in _statements(code):
        if not PROTECTED_IN_TEXT.search(statement):
            continue
        if PIPE_DESTRUCTIVE.search(statement) or CODE_WRITE.search(statement) or FIND_DELETE.search(statement):
            return True
        for position, element in enumerate(_pipeline(statement)):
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
    tool = m.group(1).lower()
    tokens = _tokens(element[m.end():])
    head = element[:m.end()]
    if tool in ("select-string", "sls"):
        # solo la forma -Pattern X (token aparte); -Path sigue siendo un fichero
        for i, tok in enumerate(tokens[:-1]):
            if tok.lower() == "-pattern":
                return head + " " + " ".join(tokens[:i] + tokens[i + 2:])
        return element
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tool == "findstr" and re.fullmatch(r"/[A-Za-z]+", tok):
            i += 1
        elif tok in (RG_VALUE_FLAGS if tool == "rg" else SEARCH_VALUE_FLAGS):
            i += 2
        elif (tok.startswith(SEARCH_VALUE_PREFIXES) or tok in SEARCH_BOOL_LONG
              or (re.fullmatch(r"-[A-Za-z]+", tok) and set(tok[1:]) <= SEARCH_BOOL_LETTERS)):
            i += 1                                  # opción booleana conocida (-rn, --ignore-case) o --glob=…
        elif tok.startswith("-") or (tool == "findstr" and tok.startswith("/")):
            return element                          # -e, -f, --regexp=…, /c:… u opción desconocida: no se quita nada
        else:
            return head + " " + " ".join(tokens[:i] + tokens[i + 1:])   # el primer posicional es el patrón
    return element


def shell_touches_secrets(cmd: str) -> bool:
    code = _prepare(cmd)
    for statement in _statements(code):
        for element in _pipeline(statement):
            if re.search(r"(?<![\w-])git(?![\w-])", element):
                element = GIT_TEXT_ARGS.sub(" ", element)       # git log --grep secrets, git log -S ".env"
            if re.search(r"(?<![\w-])pytest(?![\w-])", element):
                element = PYTEST_TEXT_ARGS.sub(" ", element)    # pytest -k secrets
            # 7ª revisión: valor pegado a un bloque de opciones cortas (grep -nf.env, -nfsecrets/…): se separa
            element = re.sub(r"(\s-[A-Za-z]+?)(?=\.env|secrets\b|[.~]?[\\/])", r"\1 ", element)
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
