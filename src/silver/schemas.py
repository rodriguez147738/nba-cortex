"""Contratos de datos (Pandera) de la capa Silver: completitud, unicidad, consistencia y rangos."""
from __future__ import annotations

import pandas as pd
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

from src.common.paths import FIRST_SEASON, LAST_COMPLETE_SEASON
from src.silver.games import FILL_FROM_PLAYERS_SINCE, FIRST_RECORDED_SEASON
from src.silver.lineups import FIRST_LINEUP_SEASON, period_end, period_start

SEASON = Column(int, Check.in_range(FIRST_SEASON, LAST_COMPLETE_SEASON + 1))
SEASON_TYPE = Column(str, Check.isin(["regular", "playoffs", "play_in"]))
PCT = lambda hi=1.0: Column(float, Check.in_range(0, hi), nullable=True)  # noqa: E731
NONNEG_INT = Column("Int64", Check.ge(0), nullable=True)
NONNEG_FLOAT = Column(float, Check.ge(0), nullable=True)


def _box_consistent(d) -> bool:
    """Invariantes del box score cuando todos sus términos se conocen: aciertos ≤ intentos, triples ≤ canastas,
    canastas de 2 ≤ intentos de 2, orb + drb = trb, orb ≤ trb, drb ≤ trb y pts = 2·FG + 3P + FT."""
    bad = [d[made] > d[att] for made, att in (("fg", "fga"), ("fg3", "fg3a"), ("ft", "fta"), ("fg3", "fg"), ("fg3a", "fga"))]
    bad += [d["fg"] - d["fg3"] > d["fga"] - d["fg3a"], d["orb"] + d["drb"] != d["trb"],
            d["orb"] > d["trb"], d["drb"] > d["trb"],  # también con el otro componente NULL
            2 * d["fg"] + d["fg3"] + d["ft"] != d["pts"]]
    return not any(b.fillna(False).astype(bool).any() for b in bad)


BOX_CONSISTENT = Check(_box_consistent, error="box score imposible (aciertos > intentos, rebotes o puntos que no suman)")


def _recorded_in_era(d) -> bool:
    """Ninguna estadística tiene valor antes de la temporada en que empezó a registrarse (un 0 ahí es "no se contaba")."""
    return all(d.loc[d["season"] < first, col].isna().all()
               for col, first in FIRST_RECORDED_SEASON.items() if col in d.columns)


RECORDED_IN_ERA = Check(_recorded_in_era, error="estadística con valor antes de que se registrara (debe ser NULL)")

TEAM_SEASONS_XREF = DataFrameSchema(
    {
        "season": SEASON,
        "lg": Column(str, Check.isin(["NBA", "BAA"])),
        "team_abbr": Column(str, Check.str_length(3, 3)),
        "team_name": Column(str),
        "franchise_id": Column("Int64", nullable=False),
        "season_complete": Column(bool),
    },
    unique=["season", "team_abbr"],
    strict=True,
)

PLAYER_XREF = DataFrameSchema(
    {
        "player_id": Column(str),
        "nba_person_id": Column("int64", unique=True),
        "match_method": Column(str, Check.isin(["name+birth", "birth+last_name", "name+debut", "team+season", "alias"])),
    },
    # muchos IDs NBA a un jugador (alias, T-05), pero un único ID principal por jugador y ningún alias huérfano
    checks=[
        Check(lambda df: ~df.loc[df["match_method"] != "alias", "player_id"].duplicated().any(),
              element_wise=False, error="un jugador BBRef con dos IDs NBA principales"),
        Check(lambda df: df.loc[df["match_method"] == "alias", "player_id"]
              .isin(df.loc[df["match_method"] != "alias", "player_id"]).all(),
              element_wise=False, error="alias sin ID NBA principal"),
    ],
    strict=True,
)

PLAYERS = DataFrameSchema(
    {
        "player_id": Column(str, unique=True),
        "player_name": Column(str),
        "height_in": Column("Int64", Check.in_range(60, 95), nullable=True),
        "weight_lb": Column("Int64", Check.in_range(120, 400), nullable=True),
        "from_season": Column(int, Check.in_range(FIRST_SEASON, LAST_COMPLETE_SEASON + 1)),
        "to_season": Column(int, Check.in_range(FIRST_SEASON, LAST_COMPLETE_SEASON + 1)),
        "nba_person_id": Column("Int64", nullable=True),
    },
    checks=Check(lambda d: (d["from_season"] <= d["to_season"]).all(), error="from_season > to_season"),
)

GAMES = DataFrameSchema(
    {
        "game_id": Column(str, Check.str_length(10, 10), unique=True),
        "season": SEASON,
        "season_type": SEASON_TYPE,
        "home_team_abbr": Column(str, nullable=False),
        "away_team_abbr": Column(str, nullable=False),
        "home_pts": Column(int, Check.in_range(0, 200)),
        "away_pts": Column(int, Check.in_range(0, 200)),
        "home_win": Column(bool),
        "source": Column(str, Check.isin(["eoin", "wyatt", "eoin+wyatt_fix", "eoin+reference_fix"])),
    },
    checks=[
        Check(lambda d: (d["home_franchise_id"] != d["away_franchise_id"]).all(), error="equipo contra sí mismo"),
        Check(lambda d: (d["home_pts"] != d["away_pts"]).all(), error="empate en un partido NBA"),
    ],
)

TEAM_GAMES = DataFrameSchema(
    {
        "game_id": Column(str),
        "season": SEASON,
        "season_type": SEASON_TYPE,
        "team_abbr": Column(str, nullable=False),
        "opp_team_abbr": Column(str, nullable=False),
        "pts": Column(int, Check.in_range(0, 200)),
        # 48 minutos + 5 por prórroga
        "game_minutes": Column(float, [Check.in_range(48, 80), Check(lambda s: ((s - 48) % 5).eq(0))], nullable=True),
        # columnas completadas con la suma de sus jugadores: solo las que se pueden rellenar (nunca las pérdidas)
        "filled_from_players": Column(object, [
            Check(lambda s: s.map(lambda v: set(v) <= set(FILL_FROM_PLAYERS_SINCE)),
                  error="columna completada que no se puede rellenar"),
            Check(lambda s: s.map(lambda v: len(v) == len(set(v))), error="columna completada repetida"),
        ]),
    },
    unique=["game_id", "franchise_id"],
    checks=[
        Check(lambda d: d.groupby("game_id").size().eq(2).all(), error="cada partido debe tener 2 equipos"),
        Check(lambda d: all(d.loc[[c in v for v in d["filled_from_players"]], c].notna().all()
                            for c in FILL_FROM_PLAYERS_SINCE),
              error="columna marcada como completada pero nula"),
        Check(lambda d: all(d.loc[[c in v for v in d["filled_from_players"]], "season"].ge(since).all()
                            for c, since in FILL_FROM_PLAYERS_SINCE.items()),
              error="columna completada antes de su primera temporada (FILL_FROM_PLAYERS_SINCE)"),
        Check(lambda d: d.groupby("game_id")["game_minutes"].nunique().le(1).all(),
              error="los dos equipos de un partido con duración distinta"),
        BOX_CONSISTENT,
        RECORDED_IN_ERA,
    ],
)

# Varios IDs NBA pueden ir al mismo player_id (alias, T-05): una persona sale una vez por partido
ONE_ROW_PER_PLAYER_GAME = Check(
    lambda d: not d.dropna(subset=["player_id"]).duplicated(["game_id", "player_id"]).any(),
    error="un player_id dos veces en el mismo partido (alias mal cruzado)")

PLAYER_GAMES = DataFrameSchema(
    {
        "game_id": Column(str),
        "season": SEASON,
        "season_type": SEASON_TYPE,
        "nba_person_id": Column("int64"),
        "franchise_id": Column("Int64", nullable=False, coerce=True),
        "team_abbr": Column(str, nullable=True),
        "is_home": Column("boolean", nullable=False, coerce=True),
        "win": Column("boolean", nullable=False, coerce=True),
        "starter": Column("boolean", nullable=True, coerce=True),
        "minutes": Column(float, Check.in_range(0, 70), nullable=True),
        "pts": Column("Int64", Check.in_range(0, 110), nullable=True, coerce=True),
    },
    unique=["game_id", "nba_person_id"],
    checks=[
        BOX_CONSISTENT,
        RECORDED_IN_ERA,
        ONE_ROW_PER_PLAYER_GAME,
        Check(lambda d: d[d["starter"].fillna(False).astype(bool)].groupby(["game_id", "franchise_id"]).size().eq(5).all(),
              error="un equipo con un número de titulares distinto de 5"),
    ],
)

LINEUP_PLAYERS = [f"{s}_nba_person_{k}" for s in ("home", "away") for k in range(1, 6)]


def _stints_in_order(d: pd.DataFrame) -> bool:
    """Tramos numerados 1..n en cada partido y seguidos: cada uno empieza donde acaba el anterior (el primero, en el
    segundo 0), en el mismo periodo o en el siguiente."""
    g = d.sort_values(["game_id", "stint_number"])
    numbered = g["stint_number"].eq(g.groupby("game_id").cumcount() + 1)
    prev = g.groupby("game_id")[["period", "end_seconds"]].shift()
    first = prev["period"].isna()
    chained = ((g["start_seconds"] - prev["end_seconds"]).abs().le(1e-6)
               & (g["period"] - prev["period"]).isin([0, 1]))
    return bool(numbered.all() and g.loc[first, "start_seconds"].eq(0).all() and chained[~first].all())


def _scores_chained(d: pd.DataFrame) -> bool:
    """El marcador al empezar cada tramo es el del final del anterior (0-0 en el primero)."""
    g = d.sort_values(["game_id", "stint_number"])
    first = g["stint_number"].eq(1)
    ok = True
    for side in ("home", "away"):
        end = (g[f"{side}_score_start"] + g[f"{side}_pts"]).groupby(g["game_id"]).shift()
        ok &= bool(g.loc[first, f"{side}_score_start"].eq(0).all() and g.loc[~first, f"{side}_score_start"]
                   .eq(end[~first]).all())
    return ok


LINEUP_STINTS = DataFrameSchema(
    {
        "game_id": Column(str, Check.str_length(10, 10)),
        "season": Column(int, Check.in_range(FIRST_LINEUP_SEASON, LAST_COMPLETE_SEASON + 1)),
        "season_type": SEASON_TYPE,
        "game_date": Column(None, Check(lambda s: pd.api.types.is_datetime64_any_dtype(s), error="game_date sin tipo fecha")),
        "stint_number": Column("int64", Check.ge(1)),
        "period": Column("int64", Check.in_range(1, 10)),
        "start_seconds": Column(float, Check.ge(0)),
        "end_seconds": Column(float, Check.ge(0)),
        "duration_seconds": Column(float, Check.ge(0)),
        "home_franchise_id": Column("int64"),
        "home_team_abbr": Column(str),
        "away_franchise_id": Column("int64"),
        "away_team_abbr": Column(str),
        **{f"{s}_player_{k}": Column(str, nullable=True) for s in ("home", "away") for k in range(1, 6)},
        **{c: Column("int64", Check.gt(0)) for c in LINEUP_PLAYERS},
        "home_score_start": Column("int64", Check.ge(0)),
        "away_score_start": Column("int64", Check.ge(0)),
        "score_diff_start": Column("int64"),
        # nunca negativos: el marcador de lineups.py es el máximo hasta cada jugada de las jugadas anotadas
        "home_pts": Column("int64", Check.ge(0)),
        "away_pts": Column("int64", Check.ge(0)),
        "home_poss": Column("int64", Check.ge(0)),
        "away_poss": Column("int64", Check.ge(0)),
        "game_validated": Column(bool),
        "possessions_validated": Column(bool),
    },
    unique=["game_id", "stint_number"],
    strict=True,
    ordered=True,
    checks=[
        Check(lambda d: d[LINEUP_PLAYERS].nunique(axis=1).eq(10).all(), error="un tramo sin diez jugadores distintos"),
        Check(lambda d: (d["duration_seconds"] == d["end_seconds"] - d["start_seconds"]).all(),
              error="duration_seconds distinto de end_seconds - start_seconds"),
        Check(lambda d: (d["start_seconds"] >= period_start(d["period"])).all()
              and (d["end_seconds"] <= period_end(d["period"])).all(), error="tramo fuera de su periodo"),
        Check(lambda d: (d["score_diff_start"] == d["home_score_start"] - d["away_score_start"]).all(),
              error="score_diff_start distinto de home_score_start - away_score_start"),
        Check(lambda d: (d["home_franchise_id"] != d["away_franchise_id"]).all(), error="equipo contra sí mismo"),
        Check(_stints_in_order, error="tramos sin numerar 1..n, con huecos o solapados, o que no empiezan en 0"),
        Check(_scores_chained, error="marcador al empezar un tramo distinto del final del anterior (o del 0-0)"),
        Check(lambda d: d.groupby("game_id")[["season", "season_type", "game_date", "home_franchise_id",
                                              "away_franchise_id", "game_validated", "possessions_validated"]]
              .nunique().le(1).all().all(),
              error="datos de partido distintos entre los tramos de un mismo partido"),
    ],
)


def _is_competition_ranking(ranks) -> bool:
    """1, 2, 2, 4, 5…: cada puesto es 1 + el número de equipos por delante."""
    r = sorted(ranks)
    return all(v == r.index(v) + 1 for v in r)


PLAYER_GAME_EVIDENCE = DataFrameSchema(
    {
        "game_id": Column(str),
        "nba_person_id": Column("int64"),
        "blank": Column(bool),
        "zero_minutes": Column("boolean"),
        "in_pbp": Column("boolean", nullable=True),
        "hoopr_played": Column("boolean", nullable=True),
    },
    unique=["game_id", "nba_person_id"],
)

PLAYER_GAME_ABSENCES = DataFrameSchema(
    {
        "game_id": Column(str),
        "season": SEASON,
        "season_type": SEASON_TYPE,
        "nba_person_id": Column("int64"),
        "franchise_id": Column("Int64", nullable=False),
        "status": Column(str, Check.isin(["dnp", "dnd", "dnt", "nwt", "inactive", "other"])),
        "category": Column(str, Check.isin(["suspension", "coach_decision", "rest", "personal", "not_with_team",
                                            "injury_illness", "other", "unknown"])),
        "source": Column(str, Check.isin(["eoin", "wyatt"])),
    },
    unique=["game_id", "nba_person_id"],
    checks=ONE_ROW_PER_PLAYER_GAME,
)

FIRST_CONFERENCE_SEASON = 1971  # hasta 1970 la liga se dividía solo en "divisiones" (Eastern, Western, Central)
DIVISIONS = {
    "pre_conference": {"Eastern", "Western", "Central"},
    "conference": {"Atlantic", "Central", "Midwest", "Pacific", "Southeast", "Northwest", "Southwest"},
}


def _divisions_match_era(d: pd.DataFrame) -> bool:
    old = d["season"] < FIRST_CONFERENCE_SEASON
    return bool(d.loc[old, "division"].isin(DIVISIONS["pre_conference"]).all()
                and d.loc[~old, "division"].isin(DIVISIONS["conference"]).all()
                and d.loc[old, "conference"].isna().all() and d.loc[old, "conference_rank"].isna().all()
                and d.loc[~old, "conference"].notna().all() and d.loc[~old, "conference_rank"].notna().all())


def _ranked(d: pd.DataFrame, keys: list[str], col: str) -> bool:
    known = d[d[keys + [col]].notna().all(axis=1)]
    return bool(known.groupby(keys)[col].apply(lambda s: _is_competition_ranking(s.astype(int).tolist())).all())


def _rank_follows_win_pct(d: pd.DataFrame, keys: list[str], col: str) -> bool:
    """Mejor % de victorias = mejor puesto: los desempates solo ordenan a los empatados, y un puesto compartido es un
    empate a % de victorias."""
    known = d[d[keys + [col]].notna().all(axis=1)]

    def follows(g: pd.DataFrame) -> bool:
        g = g.sort_values(col)
        return bool(g["win_pct"].is_monotonic_decreasing and (g.groupby(col)["win_pct"].nunique() == 1).all())

    return bool(all(follows(g) for _, g in known.groupby(keys)))


TEAM_STANDINGS = DataFrameSchema(
    {
        "season": Column(int, Check.in_range(FIRST_SEASON, LAST_COMPLETE_SEASON)),
        "team_abbr": Column(str, nullable=False),
        "franchise_id": Column("Int64", nullable=False),
        "conference": Column(str, Check.isin(["East", "West"]), nullable=True),
        "division": Column(str, nullable=False),
        "conference_rank": Column("Int64", Check.in_range(1, 15), nullable=True),
        "division_rank": Column("Int64", Check.in_range(1, 9), nullable=False),
        "league_rank": Column("Int64", Check.in_range(1, 30), nullable=False),
        "w": Column(int, Check.ge(0)),
        "l": Column(int, Check.ge(0)),
        "win_pct": Column(float, Check.in_range(0, 1)),
    },
    unique=["season", "team_abbr"],
    checks=[
        Check(_divisions_match_era, error="conferencia o división que no corresponde a la época (conferencias desde 1971)"),
        # ranking de competición: 1..n en la conferencia (desempates oficiales; 1, 2, 2, 4… solo si ninguno separa) y
        # 1, 2, 2, 4… en la liga (empates compartidos); nunca huecos de otro tipo, y siempre de acuerdo con el balance
        Check(lambda d: _ranked(d, ["season", "conference"], "conference_rank"),
              error="puestos de conferencia que no forman un ranking (1, 2, 2, 4…)"),
        Check(lambda d: _ranked(d, ["season"], "league_rank"), error="puestos de liga que no forman un ranking"),
        Check(lambda d: _rank_follows_win_pct(d, ["season", "conference"], "conference_rank"),
              error="puestos de conferencia que no siguen el % de victorias"),
        Check(lambda d: _rank_follows_win_pct(d, ["season"], "league_rank"),
              error="puestos de liga que no siguen el % de victorias"),
        # BBRef da el orden con los desempates ya aplicados: 1..n sin repetir
        Check(lambda d: d.groupby(["season", "division"])["division_rank"]
              .apply(lambda s: sorted(s.astype(int).tolist()) == list(range(1, len(s) + 1))).all(),
              error="puestos de división de BBRef que no son 1..n"),
    ],
)

PLAYER_SEASONS = DataFrameSchema(
    {
        "season": SEASON,
        "season_type": Column(str, Check.isin(["regular", "playoffs"])),
        "lg": Column(str, Check.isin(["NBA", "BAA"])),
        "player_id": Column(str),
        "team_abbr": Column(str),
        "is_season_total": Column(bool),
        "n_teams": Column("int64", Check.in_range(1, 6)),
        "stint": Column("int64", Check.in_range(0, 6)),
        "g": Column("Int64", Check.in_range(0, 90), nullable=True),
        "mp": NONNEG_FLOAT,
        "pts": NONNEG_INT,
        # recuento oficial, solo de temporada regular
        "triple_doubles": Column("Int64", Check.in_range(0, 82), nullable=True, coerce=True),
        "fg_pct": PCT(),
        "fg3_pct": PCT(),
        "ft_pct": PCT(),
        "ts_pct": PCT(1.6),
        "usg_pct": PCT(2.0),
        "trb_pct": PCT(),
        "ast_pct": PCT(),
    },
    unique=["season", "season_type", "player_id", "team_abbr"],
    checks=[
        Check(lambda d: d[d["is_season_total"]].duplicated(["season", "season_type", "player_id"]).sum() == 0,
              error="más de una fila total por jugador y temporada"),
        # orden de los equipos de un traspasado: 0 en la fila TOT y 1..n sin huecos ni repetidos en sus equipos
        Check(lambda d: ((d["stint"] == 0) == (d["team_abbr"] == "TOT")).all(), error="stint 0 fuera de la fila TOT"),
        Check(lambda d: _numbered_1_to_n(d[d["stint"] > 0].groupby(["season", "season_type", "player_id"])["stint"]),
              error="los equipos de un traspasado no van numerados 1..n"),
    ],
)


def _numbered_1_to_n(groups) -> bool:
    size = groups.size()
    return bool(((groups.min() == 1) & (groups.max() == size) & (groups.nunique() == size)).all())


TEAM_SEASONS = DataFrameSchema(
    {
        "season": SEASON,
        "season_type": Column(str, Check.isin(["regular", "playoffs"])),
        "team_abbr": Column(str),
        "franchise_id": Column("Int64", nullable=False),
        "w": Column("Int64", Check.ge(0)),
        "l": Column("Int64", Check.ge(0)),
        "win_pct": PCT(),
        "off_rtg": Column(float, Check.in_range(60, 140), nullable=True),
        "def_rtg": Column(float, Check.in_range(60, 140), nullable=True),
        "pace": Column(float, Check.in_range(70, 140), nullable=True),
    },
    unique=["season", "season_type", "team_abbr"],
)

PLAYOFF_SERIES = DataFrameSchema(
    {
        "series_id": Column(str, unique=True),
        "season": SEASON,
        "stage": Column(str, Check.isin(["knockout", "round_robin"])),
        "round_num": Column(int, Check.ge(1)),
        "winner_abbr": Column(str, nullable=False),
        "loser_abbr": Column(str, nullable=False),
        "winner_wins": Column(int, Check.ge(1)),
        "loser_wins": Column(int, Check.ge(0)),
    },
    checks=[
        Check(lambda d: (d["winner_wins"] >= d["loser_wins"]).all(), error="el ganador tiene menos victorias"),
        Check(lambda d: d.groupby("season")["depth_from_finals"].apply(lambda s: (s == 0).sum() == 1).all(),
              error="cada temporada debe tener exactamente una Final"),
    ],
)

CHAMPIONS = DataFrameSchema(
    {
        "season": Column(int, Check.in_range(FIRST_SEASON, LAST_COMPLETE_SEASON), unique=True),
        "champion_abbr": Column(str),
        "runner_up_abbr": Column(str),
        # True = coincide con data/reference; NA = sin referencia. Nunca False.
        "verified_vs_reference": Column("boolean", Check(lambda s: s.fillna(True).all()), nullable=True),
    },
    checks=Check(lambda d: len(d) == LAST_COMPLETE_SEASON - FIRST_SEASON + 1, error="falta algún campeón"),
)

AWARD_VOTES = DataFrameSchema(
    {
        "season": SEASON,
        "award": Column(str, Check.isin(["mvp", "roy", "dpoy", "smoy", "mip", "clutch_poy"])),
        "player_id": Column(str),
        "award_share": PCT(),
        "winner": Column(bool),
    },
    unique=["season", "award", "player_id"],
)

FINALS_MVP_SINCE = 1969
FINALS_MVP = DataFrameSchema(
    {
        "season": Column(int, Check.in_range(FINALS_MVP_SINCE, LAST_COMPLETE_SEASON), unique=True),
        "player_id": Column(str),
        "player_name": Column(str),
        "team_abbr": Column(str),
    },
    checks=Check(lambda d: len(d) == LAST_COMPLETE_SEASON - FINALS_MVP_SINCE + 1,
                 error="falta algún MVP de las Finales: python -m src.ingestion.scrape_bbref --only finals_mvp "
                       "(sin --force: vuelve a descargar la página)"),
)

ALL_LEAGUE_TEAMS = DataFrameSchema(
    {
        "season": SEASON,
        "selection_type": Column(str, Check.isin(["All-NBA", "All-Defense", "All-Rookie", "All-BAA"])),
        "team_number": Column("int64", Check.isin([1, 2, 3])),
        "player_id": Column(str, nullable=True),
    },
)

ALL_STAR = DataFrameSchema(
    {
        "season": Column(int, Check.in_range(1951, LAST_COMPLETE_SEASON + 1)),
        "player_id": Column(str),
        "player_name": Column(str),
        "all_star_team": Column(str),
        "team_abbr": Column(str, Check.str_length(3, 3)),
    },
    unique=["season", "player_id"],
)

PLAYER_SALARIES = DataFrameSchema(
    {
        "season": Column(int, Check.in_range(1991, LAST_COMPLETE_SEASON + 1)),
        "player_name": Column(str),
        "salary": Column("int64", Check.gt(0)),
        "source": Column(str, Check.isin(["kaggle_loganlauton", "bbref"])),
    },
)

TEAM_PAYROLLS = DataFrameSchema(
    {
        "season": Column(int, Check.in_range(1991, LAST_COMPLETE_SEASON + 1)),
        "team_abbr": Column(str, nullable=False),
        "payroll": Column("int64", Check.gt(0)),
    },
    unique=["season", "team_abbr"],
)


def validate(name: str, schema: DataFrameSchema | None, df):
    """Valida en modo lazy: recoge todos los errores y los muestra juntos antes de fallar."""
    # DuckDB devuelve INTEGER como int32; el contrato trabaja con int64
    df = df.astype({c: "int64" for c in df.columns if str(df[c].dtype) == "int32"})
    df = df.astype({c: "Int64" for c in df.columns if str(df[c].dtype) == "Int32"})
    if schema is None:
        return df
    try:
        return schema.validate(df, lazy=True)
    except pa.errors.SchemaErrors as err:
        cases = err.failure_cases
        summary = (
            cases.groupby(["column", "check"], dropna=False)["failure_case"]
            .agg(n="size", ejemplos=lambda s: ", ".join(map(str, s.drop_duplicates().head(5))))
            .reset_index()
        )
        print(f"\n[Pandera] silver.{name}: {len(cases)} fallos de contrato")
        print(summary.to_string(index=False))
        raise RuntimeError(f"Contrato Pandera roto en silver.{name} (ver resumen arriba)") from None
