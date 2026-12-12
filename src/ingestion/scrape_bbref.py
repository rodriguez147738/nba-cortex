"""
Capa Bronze - Relleno de huecos desde Basketball-Reference (fuente original del dataset de Sumitro).

Descarga lo que ninguna otra fuente Bronze cubre completo:
  1. playoffs_totals/    Totales de jugadores en Playoffs por temporada (1947-2026; antes solo había box scores
                         incompletos antes de 1955 e IDs NBA, no de BBRef).
  2. playoffs_advanced/  Métricas avanzadas de Playoffs (PER, TS%, USG%, WS, BPM, VORP...).
  3. playoffs_per_poss/  Estadísticas por 100 posesiones + ORtg/DRtg individuales de Playoffs (1974-2026).
  4. awards/             Votaciones de premios y quintetos de 2026 (Sumitro llega solo hasta 2025).
  5. salaries/           Salarios por jugador y equipo 2023-2026 (el dataset de salarios acaba en 2022).

Respeta el límite de BBRef (20 peticiones/min): 1 petición cada 4 s y caché de HTML en _html_cache/
(gzip), así que relanzar el script no vuelve a descargar nada.
Uso:  python -m src.ingestion.scrape_bbref [--only playoffs|awards|salaries] [--from 1947] [--to 2026] [--force]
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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "bronze" / "bbref"
CACHE_DIR = OUT_DIR / "_html_cache"
BASE = "https://www.basketball-reference.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (educational capstone project; low-rate)"}
DELAY_S = 4.0
_last_request = 0.0


def fetch(path: str, cache_only: bool = False) -> str | None:
    """Descarga una página de BBRef con caché en disco y límite de ritmo. Devuelve None si es 404
    o, con cache_only, si la página no está en caché (entonces no se hace ninguna petición).
    El motivo concreto (404 o sin caché) lo imprime esta función; quien llama solo dice que no hay página."""
    global _last_request
    cache = CACHE_DIR / (path.strip("/").replace("/", "__") + ".gz")
    if cache.exists():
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
NUMERIC_SHARE = 0.95  # una columna es numérica si lo es al menos el 95 % de sus valores en el CSV existente


def _as_text(s: pd.Series) -> pd.Series:
    """Texto normalizado: sin espacios alrededor y con los marcadores de ausencia como NA."""
    text = s.astype("string").str.strip()
    return text.mask(text.isin(MISSING_TOKENS))


def _as_number(text: pd.Series) -> pd.Series:
    """Número como lo leería Silver ('$30,666,666' -> 30666666; '.380' -> 0.38); NaN si no es un número."""
    return pd.to_numeric(text.str.replace(r"[$,%\s]", "", regex=True), errors="coerce")


def _known_values(df: pd.DataFrame, cols: list[str], numeric: set[str]) -> pd.DataFrame:
    """Matriz booleana de valores conocidos: no ausentes y, en columnas numéricas, convertibles a número."""
    known = {}
    for c in cols:
        text = _as_text(df[c])
        known[c] = (_as_number(text).notna() if c in numeric else text.notna()).to_numpy()
    return pd.DataFrame(known, index=df.index)


def _numeric_columns(df: pd.DataFrame, cols: list[str]) -> set[str]:
    out = set()
    for c in cols:
        text = _as_text(df[c]).dropna()
        if len(text) and _as_number(text).notna().mean() >= NUMERIC_SHARE:
            out.add(c)
    return out


def _keys(df: pd.DataFrame, key_cols: tuple[str, ...]) -> Counter:
    parts = [_as_text(df[c]).fillna("<NA>") for c in key_cols]
    return Counter(zip(*parts, strict=True))


def replacement_problems(old: pd.DataFrame, new: pd.DataFrame, group_col: str | None = None,
                         key_cols: tuple[str, ...] | None = None) -> list[str]:
    """Motivos por los que `new` perdería información respecto a `old` (lista vacía = se puede sustituir).

    - No desaparece ninguna columna ni fila, ni ningún grupo (equipo, premio…).
    - Ninguna columna tiene menos valores conocidos, en total y dentro de cada grupo. "Conocido" se mide como lo leerá
      Silver: '', espacios o '--' son ausencias, y en columnas numéricas el valor tiene que poder convertirse a número.
      (4ª revisión: una página de Boston con las celdas de salario vacías pasaba el control porque '' contaba como dato.)
    - No desaparece ninguna clave de negocio (p. ej. equipo + jugador), contando repeticiones: un jugador sustituido
      por una segunda fila de un compañero conserva filas y equipos, pero pierde una clave."""
    problems = []
    lost_cols = sorted(set(old.columns) - set(new.columns))
    if lost_cols:
        problems.append(f"columnas perdidas {lost_cols}")
    if len(new) < len(old):
        problems.append(f"{len(old)} -> {len(new)} filas")
    common = [c for c in old.columns if c in new.columns]
    numeric = _numeric_columns(old, common)
    old_known, new_known = _known_values(old, common, numeric), _known_values(new, common, numeric)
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
        old_cov = old_known.groupby(old_groups.to_numpy()).sum()
        new_cov = new_known.groupby(new_groups.to_numpy()).sum().reindex(old_cov.index, fill_value=0)
        by_group = (new_cov < old_cov).stack()
        by_group = by_group[by_group]
        if len(by_group):
            problems.append("menos valores conocidos en " + ", ".join(f"{g}.{c}" for g, c in by_group.index[:5]))
    if key_cols:
        missing = [c for c in key_cols if c not in new.columns or c not in old.columns]
        if missing:
            return [*problems, f"faltan las columnas clave {missing}"]
        lost_keys = _keys(old, key_cols) - _keys(new, key_cols)
        if lost_keys:
            problems.append(f"{sum(lost_keys.values())} claves perdidas, p. ej. {sorted(lost_keys)[:3]}")
    return problems


def safe_write(df: pd.DataFrame, target: Path, group_col: str | None = None,
               key_cols: tuple[str, ...] | None = None) -> bool:
    """Escribe el CSV de forma atómica. Si ya existe, solo lo sustituye si el nuevo no pierde información
    (ver replacement_problems). Devuelve False si se niega a escribir."""
    if df.empty:
        print(f"  !! {target.name}: tabla vacía, no se escribe")
        return False
    absent = [c for c in (group_col, *(key_cols or ())) if c is not None and c not in df.columns]
    if absent:
        print(f"  !! {target.name}: faltan las columnas {absent}, no se escribe")
        return False
    if target.exists():
        problems = replacement_problems(pd.read_csv(target, dtype=str, keep_default_na=False), df, group_col, key_cols)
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
            if safe_write(df, target, group_col="team_id", key_cols=("team_id", "player_id")):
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
            written = safe_write(df, file, group_col=group, key_cols=keys)
            results[name] = f"{len(df)} escritos" if written else "se conserva el existente"
        status = "OK" if all(r.endswith("escritos") for r in results.values()) else "!!"
        print(f"  {status} awards {season}: votos {results['votos']}, quintetos {results['quintetos']}")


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
            if safe_write(df, target, group_col="team", key_cols=("team", "player_id")):
                print(f"  OK salaries {season}: {len(df)} filas de {len(frames)} equipos")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--only", choices=["playoffs", "awards", "salaries"])
    parser.add_argument("--from", dest="first", type=int, default=1947)
    parser.add_argument("--to", dest="last", type=int, default=2026)
    parser.add_argument("--force", action="store_true",
                        help="Regenera los CSV aunque existan (desde la caché HTML: sin peticiones nuevas)")
    args = parser.parse_args()
    if args.only in (None, "awards"):
        scrape_awards([2026], force=args.force)
    if args.only in (None, "salaries"):
        scrape_salaries([2023, 2024, 2025, 2026], force=args.force)
    if args.only in (None, "playoffs"):
        scrape_playoffs(args.first, args.last, force=args.force)


if __name__ == "__main__":
    main()
