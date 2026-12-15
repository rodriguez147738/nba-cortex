"""Silver · clasificación final de temporada regular: conferencia, división, puestos y balance (1947-2026).

Fuente única: Basketball-Reference (`data/bronze/bbref/standings/`, `scrape_bbref.py --only standings`), con un
mismo criterio para todas las épocas.
- Hasta 1970 no había conferencias: la liga se dividía en "divisiones" (Eastern, Western y, en 1949-50, Central) que
  hacían su papel. `conference` es nula y `division` lleva ese grupo.
- `division_rank` = orden de BBRef dentro de la división, que ya aplica los desempates.
- `conference_rank` (1971+) = puesto por % de victorias en la temporada regular con los **desempates oficiales de la
  NBA** (reglas actuales, apartado L.2 de nba.com/standings, aplicadas a todas las temporadas; ver `break_tie`).
  Solo queda un empate compartido (1, 2, 2, 4…) si ningún criterio lo deshace (la NBA lo sortearía). Excepción: el
  campeón de división es el real (`division_rank` 1 de BBRef), no el que saldría de desempatar la división con las
  reglas actuales; solo cambia Oeste 2003 (SAS, campeón real, 1.º; DAL lo sería con las reglas actuales).
- `league_rank` = puesto por % de victorias en la liga, con los empates compartidos: no hay un desempate oficial.
- **No son la cabeza de serie**: la cabeza de serie dependió de los campeones de división (2005: SEA, 3.º cabeza de
  serie con peor balance que DAL) y, desde 2021, del play-in. Para el cuadro, usar los emparejamientos reales de
  `playoff_series`.
- nba_api (`regular_season_standings_seeds_1997_2026.parquet`) no se usa: su `PlayoffRank` mezcla criterios (en 2021
  incluye el resultado del play-in: GSW 9.º con mejor balance que MEM; en 2005 ordena por balance). Revisión de Codex.
- La temporada en curso no está en la fuente: en Gold hereda la conferencia y la división de la anterior, nunca los
  puestos.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from fractions import Fraction

import duckdb
import pandas as pd

from src.common.bronze import bbref

# Equipos que están en las páginas de BBRef pero no en Silver (ver docs/arquitectura_datos.md): 1955 Baltimore
# Bullets, que desapareció en noviembre de 1954 y cuyo balance anuló la liga.
EXCLUDED_TEAMS = {(1955, "BLB")}

COLUMNS = ["season", "team_abbr", "franchise_id", "conference", "division", "conference_rank", "division_rank",
           "league_rank", "w", "l", "win_pct"]


def competition_rank(win_pct: pd.Series, groups: list[pd.Series]) -> pd.Series:
    """1 + nº de equipos del grupo con mejor % de victorias (empates compartidos: 1, 2, 2, 4…)."""
    return win_pct.groupby(groups).rank(method="min", ascending=False).astype("Int64")


# --- desempates oficiales de la NBA (nba.com/standings, «Play-In and Playoff Tie-Break Procedures», L.2) -----------

def _pct(w: int, l: int) -> Fraction | None:
    return Fraction(w, w + l) if w + l else None


@dataclass
class SeasonGames:
    """Lo que necesitan los criterios de desempate de una temporada: grupos de cada equipo, campeones de división,
    equipos con plaza de postemporada y los partidos de temporada regular (balance contra cada rival y puntos)."""
    conference: dict[str, str]
    division: dict[str, str]
    division_winners: set[str]
    eligible: set[str]
    record: dict[tuple[str, str], list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    net_points: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def add_game(self, team: str, opp: str, win: bool, pts: int, opp_pts: int) -> None:
        self.record[team, opp][0 if win else 1] += 1
        self.net_points[team] += pts - opp_pts

    def pct_against(self, team: str, opponents: set[str]) -> Fraction | None:
        w = sum(self.record[team, o][0] for o in opponents if o != team)
        l = sum(self.record[team, o][1] for o in opponents if o != team)
        return _pct(w, l)

    def members(self, groups: dict[str, str], value: str) -> set[str]:
        return {t for t, g in groups.items() if g == value}


Criterion = Callable[[SeasonGames, list[str]], dict[str, Hashable] | None]


def _head_to_head(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    return {t: s.pct_against(t, set(tied)) for t in tied}


def _division_winner(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    return {t: t in s.division_winners for t in tied}


def _division_record(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    if len({s.division[t] for t in tied}) > 1:
        return None  # solo si todos son de la misma división
    return {t: s.pct_against(t, s.members(s.division, s.division[t])) for t in tied}


def _conference_record(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    return {t: s.pct_against(t, s.members(s.conference, s.conference[t])) for t in tied}


def _vs_eligible_own(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    return {t: s.pct_against(t, s.eligible & s.members(s.conference, s.conference[t])) for t in tied}


def _vs_eligible_other(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    return {t: s.pct_against(t, s.eligible - s.members(s.conference, s.conference[t])) for t in tied}


def _net_points(s: SeasonGames, tied: list[str]) -> dict[str, Hashable] | None:
    return {t: s.net_points[t] for t in tied}


# L.2.a (dos equipos) y L.2.b (más de dos): en orden
TWO_TEAMS: list[Criterion] = [_head_to_head, _division_winner, _division_record, _conference_record,
                              _vs_eligible_own, _vs_eligible_other, _net_points]
MORE_TEAMS: list[Criterion] = [_division_winner, _head_to_head, _division_record, _conference_record,
                               _vs_eligible_own, _net_points]


def break_tie(s: SeasonGames, tied: list[str]) -> list[list[str]]:
    """Orden de equipos empatados a % de victorias: grupos de mejor a peor; un grupo de varios = empate sin deshacer.

    Se aplica el primer criterio que separe a alguno (L.2.c.2). Los que siguen empatados tras una separación parcial
    vuelven a empezar desde el primer criterio, con las reglas de dos o de más equipos según cuántos queden. Un
    criterio sin datos para algún equipo (p. ej. no se enfrentaron) no separa a nadie.
    """
    if len(tied) == 1:
        return [tied]
    for criterion in TWO_TEAMS if len(tied) == 2 else MORE_TEAMS:
        values = criterion(s, tied)
        if values is None or any(v is None for v in values.values()) or len(set(values.values())) == 1:
            continue
        levels = sorted(set(values.values()), reverse=True)  # type: ignore[type-var]
        return [group for level in levels for group in break_tie(s, sorted(t for t in tied if values[t] == level))]
    return [sorted(tied)]  # la NBA lo sortearía: siguen empatados


def tiebreak_rank(teams: pd.DataFrame, s: SeasonGames) -> pd.Series:
    """Puesto de cada equipo de un grupo (una conferencia de una temporada) con los desempates; índice de `teams`."""
    pct = {t: Fraction(int(w), int(w) + int(l)) for t, w, l in zip(teams["team_abbr"], teams["w"], teams["l"], strict=True)}
    rank: dict[str, int] = {}
    position = 1
    for level in sorted(set(pct.values()), reverse=True):
        for group in break_tie(s, sorted(t for t in pct if pct[t] == level)):
            for team in group:
                rank[team] = position
            position += len(group)
    return teams["team_abbr"].map(rank).astype("Int64")


def season_games(teams: pd.DataFrame, games: pd.DataFrame, postseason: set[str]) -> SeasonGames:
    """`teams`: la clasificación de una temporada; `games`: sus partidos de regular, una fila por equipo y partido;
    `postseason`: equipos que jugaron playoffs o play-in. Con plaza también cuentan los empatados a % de victorias con
    alguno de ellos en su conferencia («including teams tied for one of the best records»). No los que tienen mejor
    balance sin haberse clasificado: pasó cuando se clasificaba por división (1971: BOS, DET y PHO)."""
    conference = dict(zip(teams["team_abbr"], teams["conference"], strict=True))
    pct = {t: Fraction(int(w), int(w) + int(l)) for t, w, l in zip(teams["team_abbr"], teams["w"], teams["l"], strict=True)}
    eligible = set(postseason)
    for conf in set(conference.values()):
        qualified = {pct[t] for t in postseason if conference.get(t) == conf}
        eligible |= {t for t, c in conference.items() if c == conf and pct[t] in qualified}
    # campeones de división: los reales (BBRef), sin volver a desempatar la división con las reglas actuales
    s = SeasonGames(conference=conference, division=dict(zip(teams["team_abbr"], teams["division"], strict=True)),
                    division_winners=set(teams.loc[teams["division_rank"] == 1, "team_abbr"]), eligible=eligible)
    for team, opp, win, pts, opp_pts in games[["team_abbr", "opp_team_abbr", "win", "pts", "opp_pts"]].itertuples(index=False):
        s.add_game(team, opp, bool(win), int(pts), int(opp_pts))
    return s


def build_team_standings(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT CAST(b.season AS INTEGER) AS season, b.team_abbr_link AS team_abbr, x.franchise_id,
               b.conference, b.division, CAST(b.division_order AS INTEGER) AS division_rank,
               CAST(b.wins AS INTEGER) AS w, CAST(b.losses AS INTEGER) AS l
        FROM {bbref("standings")} b
        LEFT JOIN xref_teams x ON x.season = CAST(b.season AS INTEGER) AND x.team_abbr = b.team_abbr_link
        """
    ).df()
    excluded = pd.Series([(int(s), t) in EXCLUDED_TEAMS for s, t in zip(df["season"], df["team_abbr"], strict=True)],
                         index=df.index)
    df = df[~excluded].copy()
    unmatched = df[df["franchise_id"].isna()]
    if not unmatched.empty:
        raise ValueError("equipos de la clasificación de BBRef sin cruce con xref_teams: "
                         f"{unmatched[['season', 'team_abbr']].values.tolist()[:5]}")
    df["win_pct"] = df["w"] / (df["w"] + df["l"])
    df["conference_rank"] = pd.Series(pd.NA, index=df.index, dtype="Int64")
    games = con.execute("""SELECT season, season_type, team_abbr, opp_team_abbr, win, pts, opp_pts
                           FROM silver_team_games""").df()
    for season, teams in df[df["conference"].notna()].groupby("season"):
        played = games[games["season"] == season]
        regular = played[played["season_type"] == "regular"]
        postseason = set(played.loc[played["season_type"].isin(["playoffs", "play_in"]), "team_abbr"])
        s = season_games(teams, regular, postseason)
        for _, conference in teams.groupby("conference"):
            df.loc[conference.index, "conference_rank"] = tiebreak_rank(conference, s)
    df["league_rank"] = competition_rank(df["win_pct"], [df["season"]])
    df["franchise_id"] = df["franchise_id"].astype("Int64")
    df["division_rank"] = df["division_rank"].astype("Int64")
    return df[COLUMNS].sort_values(["season", "league_rank", "team_abbr"]).reset_index(drop=True)
