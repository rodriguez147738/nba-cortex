"""
Capa Bronze - Relleno de huecos desde Basketball-Reference (fuente original del dataset de Sumitro).

Descarga lo que ninguna otra fuente Bronze cubre completo:
  1. playoffs_totals/    Totales de jugadores en Playoffs por temporada (1947-2026; antes solo había box scores
                         incompletos antes de 1955 e IDs NBA, no de BBRef).
  2. playoffs_advanced/  Métricas avanzadas de Playoffs (PER, TS%, USG%, WS, BPM, VORP...).
  3. playoffs_per_poss/  Estadísticas por 100 posesiones + ORtg/DRtg individuales de Playoffs (1974-2026).
  4. awards/             Votaciones de premios y quintetos de 2026 (Sumitro llega solo hasta 2025) y MVP de las
                         Finales 1969-2026 (finals_mvp.csv; no lo trae ninguna otra fuente).
  5. salaries/           Salarios por jugador y equipo 2023-2026 (el dataset de salarios acaba en 2022).
  6. standings/          Clasificación final de temporada regular 1947-2026: conferencia, división, orden y balance
                         (nba_api solo la tiene desde 1997).

Respeta el límite de BBRef (20 peticiones/min): 1 petición cada 4 s y caché de HTML en _html_cache/
(gzip), así que relanzar el script no vuelve a descargar nada, salvo la página del MVP de las Finales: crece cada año
y se pide otra vez (una petición). Su caché solo se sustituye cuando el CSV nuevo pasa safe_write.
Uso:  python -m src.ingestion.scrape_bbref [--only playoffs|awards|finals_mvp|salaries|standings] [--from 1947]
      [--to 2026] [--force]
--force regenera los CSV existentes SOLO desde la caché (sin red) y nunca sustituye un CSV por uno con menos
filas, columnas o equipos: Bronze es la verdad histórica y una página incompleta no debe pisarla.
"""
from __future__ import annotations

import argparse
import gzip
import os
import time
from collections import Counter
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup, Comment

from src.common.numbers import money, to_number

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "bronze" / "bbref"
CACHE_DIR = OUT_DIR / "_html_cache"
BASE = "https://www.basketball-reference.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (educational capstone project; low-rate)"}
DELAY_S = 4.0
_last_request = 0.0


def _cache_file(path: str) -> Path:
    return CACHE_DIR / (path.strip("/").replace("/", "__") + ".gz")


def save_cache(path: str, html: str) -> None:
    """Guarda en la caché una página descargada con refresh, una vez validada por quien la pidió."""
    cache = _cache_file(path)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(cache.name + ".tmp")
    tmp.write_bytes(gzip.compress(html.encode("utf-8")))
    os.replace(tmp, cache)


def fetch(path: str, cache_only: bool = False, refresh: bool = False) -> str | None:
    """Descarga una página de BBRef con caché en disco y límite de ritmo. Devuelve None si es 404
    o, con cache_only, si la página no está en caché (entonces no se hace ninguna petición).
    refresh la vuelve a descargar aunque esté en caché (páginas que crecen cada año, como la del MVP de las Finales) y
    NO la guarda: una respuesta 200 incompleta no debe pisar una caché buena. Quien llama la guarda con save_cache
    cuando la ha validado. Con cache_only, refresh no se tiene en cuenta: nunca hay petición.
    El motivo concreto (404 o sin caché) lo imprime esta función; quien llama solo dice que no hay página."""
    global _last_request
    cache = _cache_file(path)
    if cache.exists() and (cache_only or not refresh):
        return gzip.decompress(cache.read_bytes()).decode("utf-8")
    if cache_only:
        print(f"  -- {path}: no está en caché (modo solo caché, sin petición)")
        return None
    for attempt in range(4):
        wait = DELAY_S - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
        resp = requests.get(BASE + path, headers=HEADERS, timeout=60)
        if resp.status_code == 404:
            print(f"  -- {path}: 404 (no existe en BBRef)")
            return None
        if resp.status_code == 429:
            pause = 90 * (attempt + 1)
            print(f"    429 (rate limit) en {path}: espero {pause}s")
            time.sleep(pause)
            continue
        resp.raise_for_status()
        if not refresh:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(gzip.compress(resp.content))
        # BBRef sirve UTF-8 pero no siempre lo declara en la cabecera: resp.text lo leería como Latin-1 (mojibake)
        return resp.content.decode("utf-8")
    raise RuntimeError(f"No se pudo descargar {path}")


def parse_table(html: str, table_id: str) -> pd.DataFrame:
    """Parsea una tabla de BBRef por id (también si está dentro de un comentario HTML).
    Usa el atributo data-stat como nombre de columna y añade player_id / team_id desde los enlaces."""
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", id=table_id)
    if table is None:
        for c in soup.find_all(string=lambda s: isinstance(s, Comment) and f'id="{table_id}"' in s):
            table = BeautifulSoup(c, "lxml").find("table", id=table_id)
            if table is not None:
                break
    if table is None or table.find("tbody") is None:
        return pd.DataFrame()
    rows = []
    for tr in table.find("tbody").find_all("tr"):
        if "thead" in (tr.get("class") or []):
            continue
        rec: dict[str, str | None] = {}
        for cell in tr.find_all(["th", "td"]):
            stat = cell.get("data-stat")
            if not stat:
                continue
            rec[stat] = cell.get_text(strip=True)
            if cell.get("data-append-csv"):
                rec["player_id"] = cell["data-append-csv"]
            link = cell.find("a")
            if stat in ("team_id", "team_name_abbr") and link and "/teams/" in link.get("href", ""):
                rec["team_abbr_link"] = link["href"].split("/")[2]
        if rec.get("player_id") or rec.get("player") or rec.get("name_display"):
            rows.append(rec)
    return pd.DataFrame(rows)


def league_prefix(season: int) -> str:
    return "BAA" if season <= 1949 else "NBA"


# Lo que BBRef (o un CSV releído) usa para "sin dato": cuenta como ausente, no como valor (4ª revisión de Codex).
MISSING_TOKENS = frozenset({"", "-", "--", "—", "–", "nan", "NaN", "None", "none", "null", "NULL", "N/A", "n/a", "<NA>"})
# Columnas de texto de los CSV de BBRef; todas las demás son números y se leen con las funciones de Silver
# (src/common/numbers.py): así "conocido" significa lo mismo aquí que al construir Silver (5ª revisión de Codex).
TEXT_COLUMNS = frozenset({
    "player", "player_id", "pos", "team_id", "team_abbr_link", "team", "award", "type",
    "all_nba_team", "all_defense_team", "all_rookie_team", "rank", "ranker", "DUMMY",
    "conference", "division", "team_name", "playoff_marker",
})
SALARY_PARSERS = {"salary": money}


def _as_text(s: pd.Series) -> pd.Series:
    """Texto normalizado: sin espacios alrededor y con los marcadores de ausencia como NA."""
    text = s.astype("string").str.strip()
    return text.mask(text.isin(MISSING_TOKENS))


def _known_values(old: pd.DataFrame, new: pd.DataFrame, cols: list[str],
                  parsers: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Valores conocidos de cada celda, medidos como en Silver: texto no vacío en las columnas de texto y, en las
    numéricas, convertible con la misma función que usa Silver ('82%', '8 2' o '20%' en un salario son nulos)."""
    parsers = parsers or {}
    old_known, new_known = {}, {}
    for c in cols:
        old_text, new_text = _as_text(old[c]), _as_text(new[c])
        if c in TEXT_COLUMNS:
            o, n = old_text.notna(), new_text.notna()
        else:
            parse = parsers.get(c, to_number)
            o, n = parse(old_text).notna(), parse(new_text).notna()
            if not o.any() and old_text.notna().any():   # columna de texto no declarada: basta con que haya valor
                o, n = old_text.notna(), new_text.notna()
        old_known[c], new_known[c] = o.to_numpy(), n.to_numpy()
    return pd.DataFrame(old_known, index=old.index), pd.DataFrame(new_known, index=new.index)


def _key_labels(df: pd.DataFrame, key_cols: tuple[str, ...]) -> pd.Series:
    parts = [_as_text(df[c]).fillna("<NA>") for c in key_cols]
    return pd.Series(["|".join(t) for t in zip(*parts, strict=True)], index=df.index)


def _duplicate_keys(df: pd.DataFrame, cols: tuple[str, ...]) -> list[str]:
    """Claves que aparecen más de una vez (sin contar las filas con alguna parte de la clave vacía)."""
    complete = pd.concat([_as_text(df[c]).notna() for c in cols], axis=1).all(axis=1)
    labels = _key_labels(df[complete], cols)
    return sorted(set(labels[labels.duplicated()]))


def _worse(old_known: pd.DataFrame, new_known: pd.DataFrame, old_by: pd.Series, new_by: pd.Series) -> list[str]:
    """Grupos (equipo, jugador…) y columnas con menos valores conocidos en el CSV nuevo."""
    old_cov = old_known.groupby(old_by.to_numpy()).sum()
    new_cov = new_known.groupby(new_by.to_numpy()).sum().reindex(old_cov.index, fill_value=0)
    flags = (new_cov < old_cov).stack()
    return [f"{g}.{c}" for g, c in flags[flags].index]


def _row_labels(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    """Fila completa normalizada (para detectar filas idénticas repetidas)."""
    parts = [_as_text(df[c]).fillna("<NA>") for c in cols]
    return pd.Series(["|".join(t) for t in zip(*parts, strict=True)], index=df.index)


def replacement_problems(old: pd.DataFrame, new: pd.DataFrame, group_col: str | None = None,
                         key_cols: tuple[str, ...] | None = None, parsers: dict | None = None,
                         unique_keys: tuple[str, ...] | None = None) -> list[str]:
    """Motivos por los que `new` perdería información respecto a `old` (lista vacía = se puede sustituir).

    - No desaparece ninguna columna ni fila, ni ningún grupo (equipo, premio…).
    - Ninguna columna tiene menos valores conocidos, en total, por grupo ni por clave de negocio (equipo + jugador).
      Por clave porque, si no, la pérdida del salario de un jugador se compensa con un importe nuevo de un compañero
      (5ª revisión). "Conocido" se mide con las funciones de Silver (ver _known_values).
    - No desaparece ninguna clave de negocio ni aumentan las repeticiones de una clave existente: un jugador sustituido
      por una segunda fila de un compañero, o una fila duplicada, cambiaría los agregados de Silver.
    - unique_keys son las columnas que Silver exige únicas (playoffs: player_id, porque un jugador juega los playoffs
      con un solo equipo; premios: premio + jugador). Ninguna puede repetirse, aunque sea nueva (6ª y 7ª revisión).
    - En cualquier tabla se rechazan filas completamente idénticas de más."""
    problems = []
    lost_cols = sorted(set(old.columns) - set(new.columns))
    if lost_cols:
        problems.append(f"columnas perdidas {lost_cols}")
    if len(new) < len(old):
        problems.append(f"{len(old)} -> {len(new)} filas")
    common = [c for c in old.columns if c in new.columns]
    old_known, new_known = _known_values(old, new, common, parsers)
    worse = [c for c in common if new_known[c].sum() < old_known[c].sum()]
    if worse:
        problems.append(f"menos valores conocidos en {worse[:5]}")
    if group_col is not None:
        if group_col not in new.columns or group_col not in old.columns:
            return [*problems, f"falta la columna de agrupación {group_col}"]
        old_groups, new_groups = _as_text(old[group_col]).fillna("<NA>"), _as_text(new[group_col]).fillna("<NA>")
        lost_groups = sorted(set(old_groups) - set(new_groups))
        if lost_groups:
            problems.append(f"grupos perdidos {lost_groups[:5]}")
        by_group = _worse(old_known, new_known, old_groups, new_groups)
        if by_group:
            problems.append("menos valores conocidos en " + ", ".join(by_group[:5]))
    if key_cols:
        missing = [c for c in key_cols if c not in new.columns or c not in old.columns]
        if missing:
            return [*problems, f"faltan las columnas clave {missing}"]
        old_keys, new_keys = _key_labels(old, key_cols), _key_labels(new, key_cols)
        old_count, new_count = Counter(old_keys), Counter(new_keys)
        lost_keys = old_count - new_count
        if lost_keys:
            problems.append(f"{sum(lost_keys.values())} claves perdidas, p. ej. {sorted(lost_keys)[:3]}")
        repeated = sorted(k for k, n in new_count.items() if k in old_count and n > old_count[k])
        if repeated:
            problems.append(f"{len(repeated)} claves con filas de más, p. ej. {repeated[:3]}")
        if unique_keys:
            if any(c not in new.columns for c in unique_keys):
                return [*problems, f"faltan las columnas únicas {list(unique_keys)}"]
            dup = _duplicate_keys(new, unique_keys)
            if dup:
                problems.append(f"{len(dup)} claves {list(unique_keys)} duplicadas, p. ej. {dup[:3]}")
        # filas idénticas de más (6ª revisión: el contrato vacío de Wallace sustituido por una copia del otro sumaría
        # dos veces el mismo salario). Los contratos múltiples legítimos tienen importes distintos.
        old_rows, new_rows = Counter(_row_labels(old, common)), Counter(_row_labels(new, common))
        copies = [r for r, n in new_rows.items() if n > max(old_rows.get(r, 0), 1)]
        if copies:
            problems.append(f"{len(copies)} filas idénticas repetidas")
        by_key = _worse(old_known, new_known, old_keys, new_keys)
        if by_key:
            problems.append("menos valores conocidos por jugador en " + ", ".join(by_key[:5]))
    return problems


def safe_write(df: pd.DataFrame, target: Path, group_col: str | None = None,
               key_cols: tuple[str, ...] | None = None, parsers: dict | None = None,
               unique_keys: tuple[str, ...] | None = None) -> bool:
    """Escribe el CSV de forma atómica. Si ya existe, solo lo sustituye si el nuevo no pierde información
    (ver replacement_problems). Devuelve False si se niega a escribir.

    Las claves duplicadas y las filas idénticas repetidas se rechazan también en la primera escritura (7ª revisión):
    Silver sumaría dos veces la misma fila o fallaría su contrato de unicidad."""
    if df.empty:
        print(f"  !! {target.name}: tabla vacía, no se escribe")
        return False
    absent = [c for c in (group_col, *(key_cols or ()), *(unique_keys or ())) if c is not None and c not in df.columns]
    if absent:
        print(f"  !! {target.name}: faltan las columnas {absent}, no se escribe")
        return False
    if unique_keys and _duplicate_keys(df, unique_keys):
        print(f"  !! {target.name}: claves {list(unique_keys)} duplicadas, no se escribe")
        return False
    if _row_labels(df, list(df.columns)).duplicated().any():
        print(f"  !! {target.name}: filas idénticas repetidas, no se escribe")
        return False
    if target.exists():
        old = pd.read_csv(target, dtype=str, keep_default_na=False)
        problems = replacement_problems(old, df, group_col, key_cols, parsers, unique_keys)
        if problems:
            print(f"  !! {target.name}: el nuevo CSV pierde datos ({'; '.join(problems)}); se conserva el existente")
            return False
    tmp = target.with_name(target.name + ".tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, target)
    return True


def scrape_playoffs(first: int, last: int, force: bool = False) -> None:
    kinds = [("totals", "totals_stats", 1947), ("advanced", "advanced_stats", 1947), ("per_poss", "per_poss_stats", 1974)]
    for kind, table_id, min_season in kinds:
        out = OUT_DIR / f"playoffs_{kind}"
        out.mkdir(parents=True, exist_ok=True)
        for season in range(max(first, min_season), last + 1):
            target = out / f"{season}.csv"
            if target.exists() and not force:
                continue
            html = fetch(f"/playoffs/{league_prefix(season)}_{season}_{kind}.html", cache_only=force)
            if html is None:
                print(f"  -- playoffs_{kind} {season}: sin página")
                continue
            df = parse_table(html, table_id)
            if df.empty:  # algunos años el id de tabla es el genérico de la página
                df = parse_table(html, kind if kind != "totals" else "totals_stats")
            df.insert(0, "season", season)
            # en playoffs no hay traspasos: un jugador = una fila por temporada, como exige Silver (7ª revisión)
            if safe_write(df, target, group_col="team_id", key_cols=("team_id", "player_id"),
                          unique_keys=("player_id",)):
                print(f"  OK playoffs_{kind} {season}: {len(df)} filas")


AWARD_TABLES = {
    "mvp": "nba mvp", "roy": "nba roy", "dpoy": "dpoy", "smoy": "smoy", "mip": "mip", "clutch_poy": "clutch_poy",
}
TEAM_TABLES = {"leading_all_nba": "All-NBA", "leading_all_defense": "All-Defense", "leading_all_rookie": "All-Rookie"}


def scrape_awards(seasons: list[int], force: bool = False) -> None:
    out = OUT_DIR / "awards"
    out.mkdir(parents=True, exist_ok=True)
    for season in seasons:
        html = fetch(f"/awards/awards_{season}.html", cache_only=force)
        if html is None:
            print(f"  -- awards {season}: sin página")
            continue
        shares, teams = [], []
        for tid, award in AWARD_TABLES.items():
            df = parse_table(html, tid)
            if not df.empty:
                df.insert(0, "award", award)
                shares.append(df)
        for tid, kind in TEAM_TABLES.items():
            df = parse_table(html, tid)
            if not df.empty:
                df.insert(0, "type", kind)
                teams.append(df)
        # el resumen dice lo que de verdad pasó con cada fichero (antes decía OK aunque se rechazara la escritura)
        results = {}
        for name, frames, group in (("votos", shares, "award"), ("quintetos", teams, "type")):
            keys = (group, "player_id")
            if not frames:
                results[name] = "sin datos"
                continue
            df = pd.concat(frames, ignore_index=True)
            df.insert(0, "season", season)
            file = out / (f"award_shares_{season}.csv" if name == "votos" else f"end_of_season_teams_{season}.csv")
            existed = file.exists()
            written = safe_write(df, file, group_col=group, key_cols=keys, unique_keys=keys)
            if written:
                results[name] = f"{len(df)} escritos"
            else:  # 5ª revisión: si no había CSV, no se puede decir que "se conserva"
                results[name] = "se conserva el existente" if existed else "no se escribe (no había CSV previo)"
        status = "OK" if all(r.endswith("escritos") for r in results.values()) else "!!"
        print(f"  {status} awards {season}: votos {results['votos']}, quintetos {results['quintetos']}")


def scrape_finals_mvp(force: bool = False) -> None:
    """MVP de las Finales de la NBA desde 1969: una sola página con todos (ni Sumitro ni las páginas de premios de
    cada temporada lo traen). Se guarda como lo da BBRef: `season` es la etiqueta '1968-69' y Silver la pasa al año
    de cierre. Es una lista que crece cada año: sin --force se vuelve a descargar aunque esté en caché (una sola
    petición); con --force se regenera desde la caché, sin red. safe_write no deja perder filas, y la caché solo se
    sustituye por la página nueva si safe_write la acepta: una respuesta incompleta no deja --force sin la buena."""
    page = "/awards/finals_mvp.html"
    out = OUT_DIR / "awards"
    out.mkdir(parents=True, exist_ok=True)
    html = fetch(page, cache_only=force, refresh=not force)
    if html is None:
        print("  -- finals_mvp: sin página")
        return
    df = parse_table(html, "finals_mvp_NBA")
    if not safe_write(df, out / "finals_mvp.csv", group_col="lg_id", key_cols=("season",), unique_keys=("season",)):
        if not force:
            print("  !! finals_mvp: la página descargada no se guarda en la caché (se conserva la anterior)")
        return
    if not force:
        save_cache(page, html)
    print(f"  OK finals_mvp: {len(df)} temporadas")


def scrape_salaries(seasons: list[int], force: bool = False) -> None:
    abbrev = pd.read_csv(PROJECT_ROOT / "data" / "bronze" / "kaggle_sumitro_stats" / "Team Abbrev.csv")
    out = OUT_DIR / "salaries"
    out.mkdir(parents=True, exist_ok=True)
    for season in seasons:
        target = out / f"{season}.csv"
        if target.exists() and not force:
            continue
        teams = sorted(abbrev.loc[(abbrev["season"] == season) & (abbrev["lg"] == "NBA"), "abbreviation"].unique())
        frames = []
        for team in teams:
            html = fetch(f"/teams/{team}/{season}.html", cache_only=force)
            if html is None:
                print(f"  -- salaries {team} {season}: sin página")
                continue
            df = parse_table(html, "salaries2")
            if df.empty:
                print(f"  -- salaries {team} {season}: sin tabla")
                continue
            df.insert(0, "team", team)
            frames.append(df)
        if frames:
            df = pd.concat(frames, ignore_index=True)
            df.insert(0, "season", season)
            if safe_write(df, target, group_col="team", key_cols=("team", "player_id"), parsers=SALARY_PARSERS):
                print(f"  OK salaries {season}: {len(df)} filas de {len(frames)} equipos")


STANDINGS_TABLES = {"divs_standings_": None, "divs_standings_E": "East", "divs_standings_W": "West"}


def parse_standings(html: str) -> pd.DataFrame:
    """Clasificación final de temporada regular de una página /leagues/<liga>_<año>_standings.html.

    Hasta 1970 hay una sola tabla (`divs_standings_`) cuyos grupos son las divisiones de entonces (Eastern, Western y,
    en 1950, Central); desde 1971, una tabla por conferencia (`_E`, `_W`) con sus divisiones como filas de cabecera.
    `division_order` es la posición en la tabla de BBRef, que ya aplica los desempates (UTA antes que SAS en 1985)."""
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for table_id, conference in STANDINGS_TABLES.items():
        table = soup.find("table", id=table_id)
        if table is None or table.find("tbody") is None:
            continue
        division, order = None, 0
        for tr in table.find("tbody").find_all("tr"):
            if "thead" in (tr.get("class") or []):
                division, order = tr.get_text(strip=True).removesuffix(" Division"), 0
                continue
            cells = {c.get("data-stat"): c for c in tr.find_all(["th", "td"]) if c.get("data-stat")}
            name_cell = cells.get("team_name")
            link = name_cell.find("a") if name_cell else None
            if link is None or "/teams/" not in link.get("href", ""):
                continue
            order += 1
            name = name_cell.get_text(strip=True)
            rows.append({
                "conference": conference, "division": division, "division_order": order,
                "team_name": link.get_text(strip=True), "team_abbr_link": link["href"].split("/")[2],
                "playoff_marker": "*" if "*" in name else "",
                **{k: cells[k].get_text(strip=True) for k in ("wins", "losses", "win_loss_pct", "gb") if k in cells},
            })
    return pd.DataFrame(rows)


def scrape_standings(first: int, last: int, force: bool = False) -> None:
    """Clasificaciones finales 1947-2026 (nba_api solo las tiene desde 1997)."""
    out = OUT_DIR / "standings"
    out.mkdir(parents=True, exist_ok=True)
    for season in range(first, last + 1):
        target = out / f"{season}.csv"
        if target.exists() and not force:
            continue
        html = fetch(f"/leagues/{league_prefix(season)}_{season}_standings.html", cache_only=force)
        if html is None:
            print(f"  -- standings {season}: sin página")
            continue
        df = parse_standings(html)
        if df.empty:
            print(f"  !! standings {season}: no se encontró la tabla de clasificación")
            continue
        df.insert(0, "season", season)
        if safe_write(df, target, group_col="division", key_cols=("team_abbr_link",), unique_keys=("team_abbr_link",)):
            print(f"  OK standings {season}: {len(df)} equipos")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--only", choices=["playoffs", "awards", "finals_mvp", "salaries", "standings"])
    parser.add_argument("--from", dest="first", type=int, default=1947)
    parser.add_argument("--to", dest="last", type=int, default=2026)
    parser.add_argument("--force", action="store_true",
                        help="Regenera los CSV aunque existan (desde la caché HTML: sin peticiones nuevas)")
    args = parser.parse_args()
    if args.only in (None, "awards"):
        scrape_awards([2026], force=args.force)
    if args.only in (None, "finals_mvp"):
        scrape_finals_mvp(force=args.force)
    if args.only in (None, "salaries"):
        scrape_salaries([2023, 2024, 2025, 2026], force=args.force)
    if args.only in (None, "playoffs"):
        scrape_playoffs(args.first, args.last, force=args.force)
    if args.only in (None, "standings"):
        scrape_standings(args.first, args.last, force=args.force)


if __name__ == "__main__":
    main()
