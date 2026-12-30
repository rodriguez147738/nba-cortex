"""Tests unitarios de las transformaciones Silver con datos sintéticos (no necesitan data/)."""
from __future__ import annotations

import gzip
from pathlib import Path

import duckdb
import pandas as pd
import pandera.pandas as pa
import pytest

from src.common import paths
from src.common.bronze import sql_path
from src.ingestion import scrape_bbref
from src.ingestion.scrape_bbref import replacement_problems, safe_write
from src.quality.coverage_report import _ranges
from src.silver.games import (
    FILL_FROM_PLAYERS_SINCE,
    PLAYED_SQL,
    SEASON_CHECKED,
    clean_box_zeros,
    clean_impossible,
    clean_player_rebounds,
    clean_unrecorded_by_era,
    complete_team_totals,
    fill_from_players,
    game_player_sums,
    null_zeros_contradicted_by_players,
    reconcile_team_with_players,
    resolve_game_minutes,
    validate_starters,
)
from src.silver.absences import classify
from src.silver.awards import build_all_star, build_finals_mvp, season_from_label
from src.silver.player_seasons import PCT_0_100, _per100_rename, finalize, mark_season_totals
from src.silver.schemas import (
    ALL_STAR, FINALS_MVP, FINALS_MVP_SINCE, TEAM_GAMES, _is_competition_ranking, _rank_follows_win_pct, validate,
)
from src.silver.players import match_players
from src.silver.playoffs import series_from_games, stage_from_game_id
from src.silver.team_seasons import FILL_FROM_PLAYERS, _possessions, build_playoffs, fill_from_player_totals

BOX = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]


def _game(season, day, home, away, home_win):
    abbr = {1: "AAA", 2: "BBB", 3: "CCC", 4: "DDD"}
    return {"season": season, "game_date": pd.Timestamp(f"{season}-05-{day:02d}"), "home_franchise_id": home,
            "away_franchise_id": away, "home_team_abbr": abbr[home], "away_team_abbr": abbr[away], "home_win": home_win}


def test_series_rounds_and_champion():
    # Semifinales: 1 gana a 2 (2-1), 3 gana a 4 (2-0). Final: 3 gana a 1 (2-1).
    games = pd.DataFrame([
        _game(2000, 1, 1, 2, True), _game(2000, 2, 2, 1, True), _game(2000, 3, 1, 2, True),
        _game(2000, 1, 3, 4, True), _game(2000, 2, 4, 3, False),
        _game(2000, 10, 1, 3, False), _game(2000, 11, 3, 1, False), _game(2000, 12, 3, 1, True),
    ])
    s = series_from_games(games).set_index("winner_abbr")
    assert s.loc["CCC"].query("loser_abbr == 'AAA'")["round_name"].item() == "Finals"
    assert s.loc["CCC"].query("loser_abbr == 'AAA'")["series_result"].item() == "2-1"
    assert s.loc["AAA", "round_num"] == 1 and s.loc["AAA", "round_name"] == "Conference Finals"
    assert (s["depth_from_finals"] == 0).sum() == 1


def test_series_with_bye_team():
    # 4 tiene bye: juega solo la Final contra el ganador de 1-2.
    games = pd.DataFrame([
        _game(1950, 1, 1, 2, True), _game(1950, 2, 1, 2, True),
        _game(1950, 10, 4, 1, True), _game(1950, 11, 4, 1, True),
    ])
    s = series_from_games(games)
    final = s[s["depth_from_finals"] == 0].iloc[0]
    assert (final["winner_abbr"], final["loser_abbr"]) == ("DDD", "AAA")
    assert s["round_num"].max() == 2


def test_match_players_is_one_to_one_and_ordered():
    bb = pd.DataFrame({
        "player_id": ["jamesle01", "smithjo01", "smithjo02", "doncilu01"],
        "norm": ["lebron james", "john smith", "john smith", "luka doncic"],
        "birth_date": pd.to_datetime(["1984-12-30", "1950-01-01", "1960-01-01", None]),
        "from_season": [2004, 1972, 1982, 2019],
    })
    nba = pd.DataFrame({
        "nba_person_id": [2544, 10, 11, 1629029],
        "norm": ["lebron james", "john smith", "john smith", "luka doncic"],
        "birth_date": pd.to_datetime(["1984-12-30", "1950-01-01", "1960-01-01", None]),
        "from_season": [2004, 1972, 1982, 2019],
    })
    x = match_players(bb, nba).set_index("player_id")
    assert x.loc["jamesle01", "nba_person_id"] == 2544
    assert x.loc["smithjo01", "nba_person_id"] == 10 and x.loc["smithjo02", "nba_person_id"] == 11
    assert x.loc["doncilu01", "match_method"] == "name+debut"
    assert x["nba_person_id"].is_unique


def test_similar_names_for_team_season_pass():
    from src.common.text import normalize_name
    from src.silver.players import similar_names

    for a, b in [("johnny kerr", "red kerr"), ("jianlian yi", "yi jianlian"), ("nene hilario", "nene"),
                 ("sid tannenbaum", "sid tanenbaum"), ("wang zhi zhi", "wang zhizhi"), ("wayne englestad", "wayne engelstad")]:
        assert similar_names(a, b), (a, b)
    # compañeros con apellidos parecidos (revisión de Antigravity) y "J.R." como nombre de pila, no como sufijo
    for a, b in [("ricky rubio", "nemanja bjelica"), ("omer asik", "cristiano felicio"), ("", "red kerr"),
                 ("deandre ayton", "elfrid payton"), ("rudy gay", "aaron gray"), ("luol deng", "gorgui dieng"),
                 (normalize_name("J.R. James"), normalize_name("James Harden"))]:
        assert not similar_names(a, b), (a, b)


def test_match_by_team_seasons_resolves_nicknames_order_and_duplicate_ids():
    """Cuarta pasada del cruce (T-05), con casos reales simplificados."""
    from src.silver.players import match_by_team_seasons

    nba = pd.DataFrame({"nba_person_id": [1, 2, 3, 4, 5, 709, 77741, 6],
                        "norm": ["johnny kerr", "omer asik", "cristiano felicio", "jianlian yi", "bobby smith",
                                 "ed obannon", "ed obannon", "nate bittle"]})
    bb = pd.DataFrame({"player_id": ["kerrre01", "asikom01", "feliccr01", "jianlyi01", "smithbo01", "jonesbo01",
                                     "obanned01"],
                       "norm": ["red kerr", "omer asik", "cristiano felicio", "yi jianlian", "bobby smith",
                                "bobby jones", "ed obannon"]})

    def ts(id_col, rows):
        return pd.DataFrame(rows, columns=[id_col, "season", "team_abbr"])

    nba_ts = ts("nba_person_id", [(1, 1955, "SYR"), (1, 1956, "SYR"),
                                  (2, 2016, "CHI"), (2, 2016, "HOU"),            # Asik: CHI y HOU
                                  (3, 2016, "CHI"), (3, 2019, "CHI"),            # Felicio: solo CHI
                                  (4, 2008, "MIL"), (5, 1980, "BOS"),
                                  (77741, 1996, "NJN"), (6, 2027, "TOR")]).assign(games=1)
    bb_ts = ts("player_id", [("kerrre01", 1955, "SYR"), ("kerrre01", 1956, "SYR"), ("kerrre01", 1957, "SYR"),
                             ("asikom01", 2016, "CHI"), ("asikom01", 2016, "HOU"),
                             ("feliccr01", 2016, "CHI"), ("feliccr01", 2019, "CHI"), ("jianlyi01", 2008, "MIL"),
                             ("smithbo01", 1980, "BOS"), ("jonesbo01", 1980, "BOS"), ("obanned01", 1996, "NJN")])
    matched = pd.DataFrame({"player_id": ["obanned01"], "nba_person_id": [709]})
    days = pd.DataFrame({"nba_person_id": [1, 2, 3, 4, 5, 709, 77741, 6],
                         "game_date": pd.date_range("2000-01-01", periods=8)})
    out = match_by_team_seasons(nba, bb, nba_ts, bb_ts, matched, days).set_index("nba_person_id")
    assert out.loc[1, "player_id"] == "kerrre01" and out.loc[1, "match_method"] == "team+season"  # apodo
    # dos jugadores del mismo equipo: decide quién estuvo en todos los equipos del ID NBA
    assert out.loc[2, "player_id"] == "asikom01" and out.loc[3, "player_id"] == "feliccr01"
    assert out.loc[4, "player_id"] == "jianlyi01"                                                # orden del nombre
    assert out.loc[5, "player_id"] == "smithbo01"     # "bobby jones" comparte equipo pero no se parece
    assert out.loc[77741, "player_id"] == "obanned01" and out.loc[77741, "match_method"] == "alias"  # ID duplicado
    assert 6 not in out.index                                                       # sin ficha BBRef: sin cruce
    assert out.index.is_unique


def test_match_by_team_seasons_edge_cases():
    """Revisión de T-05: temporada sin BBRef, novato con el apellido de un compañero, hermanos e IDs repetidos."""
    from src.silver.players import match_by_team_seasons

    def ts(id_col, rows):
        return pd.DataFrame(rows, columns=[id_col, "season", "team_abbr"])

    nba = pd.DataFrame({"nba_person_id": [1, 2, 3, 4, 5, 6],
                        "norm": ["cody williams", "jalen williams", "ed brown", "al brown", "joe coker", "joe coker"]})
    bb = pd.DataFrame({"player_id": ["willija06", "browned01", "brownal01", "cokerjo01"],
                       "norm": ["jalen williams", "ed brown", "al brown", "joe coker"]})
    matched = pd.DataFrame({"player_id": ["willija06"], "nba_person_id": [2]})
    # una temporada que Eoin ya trae y BBRef todavía no: no falla, no cruza
    no_days = pd.DataFrame({"nba_person_id": [1], "game_date": pd.to_datetime(["2027-11-01"])})
    empty = match_by_team_seasons(nba, bb, ts("nba_person_id", [(1, 2028, "OKC")]).assign(games=1),
                                  ts("player_id", [("willija06", 2027, "OKC")]), matched, no_days)
    assert empty.empty and list(empty.columns) == ["player_id", "nba_person_id", "match_method"]

    nba_ts = ts("nba_person_id", [(1, 2027, "OKC"), (3, 1966, "DET"), (4, 1966, "DET"),
                                  (5, 1996, "SAC"), (6, 1996, "SAC")]).assign(games=[30, 1, 1, 2, 5])
    bb_ts = ts("player_id", [("willija06", 2027, "OKC"), ("browned01", 1966, "DET"), ("brownal01", 1966, "DET"),
                             ("cokerjo01", 1996, "SAC")])
    days = pd.DataFrame({"nba_person_id": [1, 2, 5, 6], "game_date": pd.to_datetime(
        ["2026-11-01", "2026-11-01", "1996-01-01", "1996-01-02"])})
    out = match_by_team_seasons(nba, bb, nba_ts, bb_ts, matched, days).set_index("nba_person_id")
    # novato sin ficha con el apellido de un compañero ya cruzado: ni alias (otro nombre) ni el mismo día
    assert 1 not in out.index
    # dos del mismo apellido en el mismo equipo y temporada: los dos encajan con los dos, no se cruza ninguno
    assert 3 not in out.index and 4 not in out.index
    # dos IDs nuevos del mismo jugador: principal el de más partidos, el otro alias
    assert out.loc[6, "match_method"] == "team+season" and out.loc[5, "match_method"] == "alias"
    # mismo jugador y mismo nombre, pero los dos IDs juegan el mismo día: son dos personas
    clash = pd.DataFrame({"nba_person_id": [5, 6], "game_date": pd.to_datetime(["1996-01-01", "1996-01-01"])})
    assert match_by_team_seasons(nba, bb, nba_ts, bb_ts, matched, clash).query("nba_person_id in (5, 6)").empty


def test_match_by_team_seasons_never_merges_two_people():
    """Segunda ronda de T-05 (Codex y Antigravity): casos que juntarían a dos personas en un player_id."""
    from src.silver.players import match_by_team_seasons

    def ts(id_col, rows):
        return pd.DataFrame(rows, columns=[id_col, "season", "team_abbr"])

    nba = pd.DataFrame({"nba_person_id": [1, 2, 10, 11, 12, 2544, 999999],
                        "norm": ["ed brown", "al brown", "jalen williams", "jalen williams", "cody williams",
                                 "lebron james", "lebron james"],
                        "birth_date": pd.to_datetime([None, None, None, None, None, "1984-12-30", "2004-10-06"])})
    bb = pd.DataFrame({"player_id": ["browned01", "willija06", "jamesle01"],
                       "norm": ["ed brown", "jalen williams", "lebron james"],
                       "birth_date": pd.to_datetime([None, None, "1984-12-30"])})
    matched = pd.DataFrame({"player_id": ["willija06", "jamesle01"], "nba_person_id": [10, 2544]})
    nba_ts = ts("nba_person_id", [(1, 2027, "BOS"), (2, 2027, "BOS"), (11, 2026, "OKC"), (12, 2026, "OKC"),
                                  (999999, 2025, "LAL")]).assign(games=[1, 2, 3, 30, 5])
    bb_ts = ts("player_id", [("browned01", 2027, "BOS"), ("willija06", 2026, "OKC"), ("jamesle01", 2025, "LAL")])
    days = pd.DataFrame({"nba_person_id": [1, 2, 10, 11, 12, 2544, 999999], "game_date": pd.to_datetime(
        ["2026-11-01", "2026-11-02", "2025-11-01", "2025-11-02", "2025-11-02", "2024-11-01", "2024-11-02"])})
    out = match_by_team_seasons(nba, bb, nba_ts, bb_ts, matched, days).set_index("nba_person_id")
    # dos IDs nuevos para una sola ficha: vale el de nombre idéntico aunque juegue menos; el otro, sin cruce
    assert out.loc[1, "player_id"] == "browned01" and out.loc[1, "match_method"] == "team+season"
    assert 2 not in out.index
    # el novato del mismo apellido que juega el mismo día que un alias real no se lleva por delante al alias
    assert out.loc[11, "match_method"] == "alias" and 12 not in out.index
    # mismo nombre pero nacidos con 20 años de diferencia (padre e hijo): no es alias
    assert 999999 not in out.index


@pytest.mark.parametrize(
    "bb_birth, births, previous, expected",
    [
        # segunda ronda de Codex: fechas comparadas también entre los IDs NBA, no solo con la ficha BBRef
        (None, ["1984-12-30", "2004-10-06"], True, {}),                       # alias de un principal previo
        (None, ["1984-12-30", "2004-10-06"], False, {}),                      # dos IDs nuevos: no se sabe cuál
        ("1984-12-30", ["1983-12-30", "1985-12-30"], False, {}),              # cerca de BBRef, 731 días entre sí
        ("1984-12-30", ["1984-12-30", "2004-10-06"], False, {1: "team+season"}),  # el hijo no encaja con BBRef
        (None, [None, None], False, {1: "team+season", 2: "alias"}),          # sin fechas: decide el resto
    ],
)
def test_match_by_team_seasons_compares_births_between_nba_ids(bb_birth, births, previous, expected):
    from src.silver.players import match_by_team_seasons

    nba = pd.DataFrame({"nba_person_id": [1, 2], "norm": ["alex smith"] * 2, "birth_date": pd.to_datetime(births)})
    bb = pd.DataFrame({"player_id": ["smithal01"], "norm": ["alex smith"], "birth_date": pd.to_datetime([bb_birth])})
    matched = pd.DataFrame({"player_id": ["smithal01"] if previous else [], "nba_person_id": [1] if previous else []})
    nba_ts = pd.DataFrame({"nba_person_id": [1, 2], "season": [2025, 2025], "team_abbr": ["LAL", "LAL"],
                           "games": [5, 3]})
    bb_ts = pd.DataFrame({"player_id": ["smithal01"], "season": [2025], "team_abbr": ["LAL"]})
    days = pd.DataFrame({"nba_person_id": [1, 2], "game_date": pd.to_datetime(["2024-11-01", "2024-11-02"])})
    out = match_by_team_seasons(nba, bb, nba_ts, bb_ts, matched, days)
    assert dict(zip(out["nba_person_id"], out["match_method"], strict=True)) == expected


@pytest.mark.parametrize(
    "primary_name, births, accepted",
    [
        # tercera comprobación de Codex: el grupo entero (ficha BBRef + principal previo + alias) es una persona
        ("alex smith", ["1983-12-30", "1985-12-30", "1984-12-30"], False),  # sin encadenar tolerancias de 400 días
        ("ben smith", [None, None, None], False),             # principal cruzado por nacimiento + apellido con otro nombre
        ("alex smith", ["1984-12-30", "1985-03-01", None], True),           # coherente: el alias se acepta
    ],
)
def test_match_by_team_seasons_checks_the_whole_alias_group(primary_name, births, accepted):
    from src.silver.players import match_by_team_seasons

    bb_birth, primary_birth, alias_birth = pd.to_datetime(births)
    nba = pd.DataFrame({"nba_person_id": [1, 2], "norm": [primary_name, "alex smith"],
                        "birth_date": [primary_birth, alias_birth]})
    bb = pd.DataFrame({"player_id": ["smithal01"], "norm": ["alex smith"], "birth_date": [bb_birth]})
    matched = pd.DataFrame({"player_id": ["smithal01"], "nba_person_id": [1]})
    nba_ts = pd.DataFrame({"nba_person_id": [2], "season": [2025], "team_abbr": ["LAL"], "games": [3]})
    bb_ts = pd.DataFrame({"player_id": ["smithal01"], "season": [2025], "team_abbr": ["LAL"]})
    days = pd.DataFrame({"nba_person_id": [1, 2], "game_date": pd.to_datetime(["2024-11-01", "2024-11-02"])})
    out = match_by_team_seasons(nba, bb, nba_ts, bb_ts, matched, days)
    assert (out.to_dict("records") == [{"player_id": "smithal01", "nba_person_id": 2, "match_method": "alias"}]) \
        is accepted


def test_player_xref_schema_rejects_two_primaries_and_orphan_alias():
    import pandera.errors
    from src.silver.schemas import PLAYER_XREF

    ok = pd.DataFrame({"player_id": ["a01", "a01", "b01"], "nba_person_id": [1, 2, 3],
                       "match_method": ["name+birth", "alias", "team+season"]})
    PLAYER_XREF.validate(ok)
    for bad in (ok.assign(match_method=["name+birth", "team+season", "team+season"]),   # dos principales
                ok.assign(player_id=["a01", "c01", "b01"])):                             # alias sin principal
        with pytest.raises(pandera.errors.SchemaError):
            PLAYER_XREF.validate(bad)


def test_one_row_per_player_game_check():
    import pandera.errors
    from pandera.pandas import DataFrameSchema
    from src.silver.schemas import ONE_ROW_PER_PLAYER_GAME

    schema = DataFrameSchema(checks=ONE_ROW_PER_PLAYER_GAME)
    df = pd.DataFrame({"game_id": ["g1", "g1", "g1", "g1"], "player_id": ["a01", "b01", None, None]})
    schema.validate(df)  # los nulos (sin cruce) no cuentan como repetidos
    with pytest.raises(pandera.errors.SchemaError):
        schema.validate(df.assign(player_id=["a01", "a01", None, None]))


def test_clean_box_zeros_marks_impossible_values_as_missing():
    cols = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]
    df = pd.DataFrame([
        dict.fromkeys(cols, 0),                                   # box score ausente
        {**dict.fromkeys(cols, 10), "tov": 0},                     # pérdidas no registradas
        {**dict.fromkeys(cols, 10), "orb": 0, "drb": 0},           # rebotes no registrados
        dict.fromkeys(cols, 10),                                   # completo
    ])
    out = clean_box_zeros(df)
    assert out.loc[0, cols].isna().all()
    assert pd.isna(out.loc[1, "tov"]) and out.loc[1, "fga"] == 10
    assert pd.isna(out.loc[2, "orb"]) and pd.isna(out.loc[2, "drb"])
    assert out.loc[3, cols].notna().all()


def test_clean_impossible_nulls_unrecorded_attempts_and_rebound_split():
    ok = {"fg": 40, "fga": 85, "fg3": 10, "fg3a": 30, "ft": 15, "fta": 20, "orb": 10, "drb": 30, "trb": 40,
          "ast": 20, "stl": 5, "blk": 4, "tov": 12, "pf": 20}
    df = pd.DataFrame([
        ok,
        {**ok, "fg3": 21, "fg3a": 0},          # UTA 1984: 21 triples de 0 intentos
        {**ok, "orb": 0, "drb": 0},            # rebotes antes de 1974: 0 + 0 con total conocido
        {**ok, "fg3": 41, "fg3a": 50},         # más triples que canastas
        {**ok, "fg": pd.NA, "fg3": pd.NA, "fg3a": 90},   # canastas desconocidas y más triples intentados que tiros
    ])
    out = clean_impossible(df)
    assert out.loc[0, BOX].notna().all()
    assert out.loc[1, "fg3"] == 21 and pd.isna(out.loc[1, "fg3a"])
    assert out.loc[2, "trb"] == 40 and pd.isna(out.loc[2, "orb"]) and pd.isna(out.loc[2, "drb"])
    assert pd.isna(out.loc[3, "fg3"]) and pd.isna(out.loc[3, "fg3a"]) and out.loc[3, "fg"] == 40
    assert pd.isna(out.loc[4, "fga"]) and pd.isna(out.loc[4, "fg3a"])


def _player_games(person, rebounds):
    return pd.DataFrame([{"nba_person_id": person, "season": 1996, "season_type": "regular",
                          "orb": o, "drb": d, "trb": t} for o, d, t in rebounds])


def test_player_rebounds_systematic_column_is_unrecorded_for_whole_season():
    """O'Bannon 1996: defensivos y total a 0 en TODOS sus partidos (también en los 0/0/0, que ocultaban rebotes):
    esas columnas no se registraron. Los ofensivos, que sí cuadran, se conservan."""
    df = _player_games(709, [(1, 0, 0), (2, 0, 0), (0, 0, 0), (0, 0, 0), (3, 0, 0), (0, 0, 0)])
    out = clean_player_rebounds(df)
    assert out["orb"].sum() == 6
    assert out["drb"].isna().all() and out["trb"].isna().all()


def test_player_rebounds_isolated_row_is_fully_unknown():
    """Una fila aislada 3/0/0 en una temporada con rebotes normales: sin corroboración no se conserva ningún componente."""
    df = _player_games(1, [(3, 0, 0), (1, 2, 3), (0, 4, 4), (2, 1, 3), (1, 1, 2), (0, 3, 3)])
    out = clean_player_rebounds(df)
    assert out.loc[0, ["orb", "drb", "trb"]].isna().all()
    assert out.loc[1:, ["orb", "drb", "trb"]].notna().all().all() and out.loc[1:, "orb"].sum() == 4


def test_player_rebounds_systematic_plus_isolated_never_leaves_component_above_total():
    """4ª revisión: drb sistemático (0 en toda la temporada) y además una fila 2/0/1. Anular drb no basta:
    2 ofensivos no caben en 1 rebote total, así que esa fila se trata como aislada (todo NULL)."""
    df = _player_games(2, [(2, 0, 1), (1, 0, 1), (1, 0, 1), (1, 0, 1), (1, 0, 1)])
    out = clean_impossible(clean_player_rebounds(df).assign(
        **{c: 0 for c in BOX if c not in ("orb", "drb", "trb")}))
    assert out.loc[0, ["orb", "drb", "trb"]].isna().all()
    assert out.loc[1:, "orb"].tolist() == [1] * 4 and out.loc[1:, "trb"].tolist() == [1] * 4
    assert out["drb"].isna().all()


def test_clean_impossible_component_above_total_with_other_unknown():
    row = {c: 0 for c in BOX} | {"orb": 5, "drb": None, "trb": 3}
    out = clean_impossible(pd.DataFrame([row]))
    assert pd.isna(out.loc[0, "orb"]) and out.loc[0, "trb"] == 3


def test_team_rebound_mismatch_keeps_total():
    row = {c: 0 for c in BOX} | {"fg": 30, "fga": 80, "orb": 2, "drb": 3, "trb": 4}
    out = clean_impossible(pd.DataFrame([row]))
    assert pd.isna(out.loc[0, "orb"]) and pd.isna(out.loc[0, "drb"]) and out.loc[0, "trb"] == 4


def test_clean_impossible_two_point_and_points_invariants():
    base = {"fg": 5, "fga": 10, "fg3": 1, "fg3a": 3, "ft": 2, "fta": 2, "orb": 1, "drb": 2, "trb": 3,
            "ast": 0, "stl": 0, "blk": 0, "tov": 0, "pf": 0}
    df = pd.DataFrame([
        {**base, "pts": 13},                                         # 2·5 + 1 + 2: correcto
        {**base, "fg": 0, "fga": 0, "fg3": 0, "fg3a": 2, "pts": 2},   # Spud Webb: 2 triples intentados y 0 tiros
        {**base, "fg": 1, "fga": 1, "fg3": 0, "fg3a": 1, "pts": 4},   # Lance Blanks: canasta de 2 sin intento de 2
        {**base, "pts": 20},                                         # puntos que no cuadran con las canastas
    ])
    out = clean_impossible(df)
    assert out.loc[0, ["fg", "fga", "fg3", "fg3a", "ft"]].notna().all()
    assert pd.isna(out.loc[1, "fga"]) and pd.isna(out.loc[1, "fg3a"])
    assert pd.isna(out.loc[2, "fga"]) and pd.isna(out.loc[2, "fg3a"])
    assert out.loc[3, ["fg", "fg3", "ft"]].isna().all() and out.loc[3, "pts"] == 20 and out.loc[3, "fga"] == 10


def test_reconcile_team_with_players_decides_which_value_is_wrong():
    base = {"season": 1985, "fg": 40, "fga": 85, "fg3": 5, "fg3a": 15, "ft": 15, "fta": 20, "orb": 10, "drb": 30,
            "trb": 40, "ast": 20, "stl": 5, "blk": 4, "tov": 12, "pf": 20, "pts": 100, "p_fg3a": 15, "p_orb": 10,
            "p_drb": 30}
    df = pd.DataFrame([
        {**base, "trb": 38},                                      # total erróneo; los jugadores corroboran el desglose
        # UTA 1984: 21 triples de 0 intentados; sus jugadores, 21 de 58. Intento no registrado; los 21 se conservan
        {**base, "fg3": 21, "fg3a": 0, "p_fg3a": 58, "fg": 32, "pts": 100},
        {**base, "fg": 12},                                       # MNL 1952: 12 canastas; los jugadores suman 40
        {**base, "stl": 0, "blk": 0},                             # robos y tapones sin registrar (1982-85)
        {**base, "ft": 25},                                       # STL 1960: más libres anotados que intentados
        {**base, "season": 1960, "fg3": 0, "fg3a": 0, "p_fg3a": 0, "ft": 25},   # sin línea de tres
        # Codex, PR #8: las canastas no dan el marcador (100 ≠ 101) y hay más triples intentados que tiros de campo
        {**base, "pts": 101, "fg": 40, "fg3": 4, "ft": 16, "fga": 80, "fg3a": 85},
    ]).astype({c: "Int64" for c in base})
    out = reconcile_team_with_players(df)
    assert out.loc[0, "trb"] == 40
    assert out.loc[1, "fg3"] == 21 and pd.isna(out.loc[1, "fg3a"])
    # Revisión de la PR #8: aquí no se toma ningún valor de los jugadores. Las canastas que no cuadran con el marcador
    # pasan a NULL y los ceros los anula null_zeros_contradicted_by_players; fill_from_players los completa marcados
    assert out.loc[2, ["fg", "fg3", "ft"]].isna().all() and out.loc[2, "fga"] == 85
    assert (out.loc[3, "stl"], out.loc[3, "blk"]) == (0, 0)
    # la canasta errónea se anula antes que clean_impossible: su intento (20) se conserva
    cleaned = clean_impossible(out)
    assert pd.isna(cleaned.loc[4, "ft"]) and cleaned.loc[4, "fta"] == 20
    # antes de 1980 el 0 de triples es seguro y se conserva (Antigravity, PR #8)
    assert out.loc[5, ["fg", "ft"]].isna().all() and (out.loc[5, "fg3"], out.loc[5, "fg3a"]) == (0, 0)
    # el desglose de intentos imposible se anula aunque las canastas sean desconocidas, y el contrato se cumple
    assert cleaned.loc[6, ["fga", "fg3a"]].isna().all()
    box = {c: cleaned.loc[6, c] for c in BOX}
    validate("team_games", TEAM_GAMES, _team_games_contract(1985, [], **box))


def _team_games(rows: list[dict]) -> pd.DataFrame:
    """Filas de silver.team_games: lo que no se da es NULL (box que la fuente no trae)."""
    df = pd.DataFrame([{"franchise_id": 1, "season_type": "regular", **dict.fromkeys(BOX, pd.NA), **r} for r in rows])
    return df.astype({c: "Int64" for c in [*BOX, "pts"]})


def _player_sums(rows: list[dict]) -> pd.DataFrame:
    """Sumas de jugadores por partido (games.PLAYER_SUMS_SQL); por defecto, los 2 jugadores tienen todos los datos."""
    return pd.DataFrame([{"franchise_id": 1, "n_players": 2, **dict.fromkeys(BOX, pd.NA), **{f"n_{c}": 2 for c in BOX},
                          **r} for r in rows])


def _team_games_contract(season: int, filled: list[str], **box) -> pd.DataFrame:
    """Un partido completo de silver.team_games (los 2 equipos) para validar el contrato TEAM_GAMES: el primer equipo
    con `box` y `filled` como marcas."""
    rows = [{"game_id": "g1", "season": season, "season_type": "regular", "game_date": pd.Timestamp(f"{season}-01-01"),
             "franchise_id": f, "team_abbr": abbr, "opp_franchise_id": 3 - f, "opp_team_abbr": opp, "is_home": f == 1,
             "win": f == 1, "pts": 101 if f == 1 else 99, "opp_pts": 99 if f == 1 else 101, "game_minutes": 48.0,
             **dict.fromkeys(BOX, pd.NA), "trb": 45, **(box if f == 1 else {}), "source": "eoin",
             "filled_from_players": filled if f == 1 else []}
            for f, abbr, opp in ((1, "AAA", "BBB"), (2, "BBB", "AAA"))]
    return pd.DataFrame(rows).astype({c: "Int64" for c in BOX})


def _bbref(team_games: pd.DataFrame, players: pd.DataFrame, override: dict | None = None) -> pd.DataFrame:
    """Totales de temporada de BBRef de los jugadores de cada equipo = la suma de sus partidos, salvo `override`
    ({(temporada, equipo, columna): valor})."""
    keys = ["season", "season_type", "team_abbr"]
    cols = list(FILL_FROM_PLAYERS_SINCE)
    b = team_games[["game_id", *keys]].merge(players, on="game_id").groupby(keys, as_index=False)[cols].sum()
    for (season, team, col), value in (override or {}).items():
        b.loc[(b["season"] == season) & (b["team_abbr"] == team), col] = value
    return b


def test_team_zeros_contradicted_by_players_become_null():
    """201 partidos con 0 rebotes y 293 con 0 asistencias (1950-1985) cuyos jugadores suman más: no se registraron."""
    teams = _team_games([{"game_id": "g1", "season": 1960, "team_abbr": "AAA", "pts": 100, "trb": 0, "ast": 0, "pf": 0},
                         {"game_id": "g2", "season": 1960, "team_abbr": "AAA", "pts": 90, "trb": 0, "ast": 0},
                         # SAS 1983: 39 + 0 triples + 27 = 105, pero sus jugadores meten 38 + 2 + 27
                         {"game_id": "g3", "season": 1983, "team_abbr": "SAS", "pts": 105, "fg": 39, "fg3": 0,
                          "ft": 27, "fga": 80}])
    players = _player_sums([{"game_id": "g1", "pts": 100, "trb": 61, "ast": 0, "pf": 25},   # g2: sin jugadores
                            {"game_id": "g3", "pts": 105, "fg": 38, "fg3": 2, "ft": 27, "fga": 80}])
    out = null_zeros_contradicted_by_players(teams, players)
    assert pd.isna(out.loc[0, "trb"]) and pd.isna(out.loc[0, "pf"])
    assert out.loc[0, "ast"] == 0                       # 0 corroborado por los jugadores: es real
    assert (out.loc[1, "trb"], out.loc[1, "ast"]) == (0, 0)   # sin jugadores no hay contradicción
    assert out.loc[2, ["fg", "fg3", "ft"]].isna().all() and out.loc[2, "fga"] == 80   # los anotados van juntos


def test_team_totals_filled_from_players_only_when_checked():
    full = {"fg": 40, "fga": 88, "fg3": 0, "fg3a": 0, "ft": 20, "fta": 26, "orb": 12, "drb": 30, "trb": 42, "ast": 22,
            "stl": 9, "blk": 4, "tov": 14, "pf": 21}
    teams = _team_games([
        {"game_id": "g1", "season": 1975, "team_abbr": "AAA", "pts": 100},                       # box ausente
        {"game_id": "g2", "season": 1975, "team_abbr": "AAA", "pts": 100, **full, "ast": 20},    # box de la fuente
        {"game_id": "g3", "season": 1960, "team_abbr": "BBB", "pts": 100},                       # con rebotes de equipo
        {"game_id": "g4", "season": 1975, "team_abbr": "CCC", "pts": 101},                       # faltan jugadores
    ])
    players = _player_sums([{"game_id": g, "pts": 100, **full} for g in ("g1", "g2", "g3", "g4")])
    # BBRef: a los jugadores de AAA en 1975 les faltan asistencias en los partidos (ceros no registrados)
    out = fill_from_players(teams, players, _bbref(teams, players, {(1975, "AAA", "ast"): 60}))
    g1, g2, g3, g4 = (out.loc[i] for i in range(4))
    assert g1["filled_from_players"] == ["fg", "fga", "ft", "fta", "orb", "drb", "trb", "stl", "blk", "pf"]
    assert (g1["fg"], g1["fta"], g1["trb"], g1["stl"]) == (40, 26, 42, 9)
    assert pd.isna(g1["ast"])                                    # su temporada no cuadra con BBRef
    assert pd.isna(g1["tov"])                                    # el total incluye las pérdidas de equipo
    assert pd.isna(g1["fg3"]) and pd.isna(g1["fg3a"])            # sin línea de tres antes de 1979-80
    assert g2["filled_from_players"] == [] and g2["ast"] == 20   # lo que trae la fuente no se toca
    assert g3["filled_from_players"] == ["fg", "fga", "ft", "fta", "ast", "pf"]
    assert pd.isna(g3["trb"])                                    # hasta 1967-68 el total incluye los de equipo
    assert g3[["orb", "drb", "stl", "blk"]].isna().all()         # no se registraban antes de 1973-74
    assert g4["filled_from_players"] == [] and pd.isna(g4["fg"])  # los jugadores no suman el marcador


def test_real_zero_from_players_when_the_season_adds_up_to_more_than_the_official_total():
    """MIL 1983: sus partidos suman 534 tapones y BBRef da 532. No falta nada, así que el partido a 0 es de verdad."""
    full = {"fg": 40, "fga": 88, "fg3": 0, "fg3a": 0, "ft": 20, "fta": 26, "ast": 22, "stl": 9, "blk": 0, "pf": 21}
    teams = _team_games([{"game_id": g, "season": 1983, "team_abbr": "AAA", "pts": 100} for g in ("g1", "g2")])
    players = _player_sums([{"game_id": "g1", "pts": 100, **full}, {"game_id": "g2", "pts": 100, **full, "blk": 5, "ast": 0}])
    out = fill_from_players(teams, players, _bbref(teams, players, {(1983, "AAA", "blk"): 3, (1983, "AAA", "ast"): 20}))
    assert out.loc[0, "blk"] == 0 and "blk" in out.loc[0, "filled_from_players"]
    assert pd.isna(out.loc[1, "blk"])            # los 5 no están comprobados: alguno sobra
    assert out["ast"].isna().all()               # y un equipo sin asistencias no existe, sumen lo que sumen
    out = fill_from_players(teams, players, _bbref(teams, players, {(1983, "AAA", "blk"): 6}))
    assert out["blk"].isna().all()               # falta uno, que puede ser de ese partido


def test_team_totals_from_players_need_every_player_and_the_score():
    full = {"fg": 40, "fga": 88, "fg3": 4, "fg3a": 10, "ft": 16, "fta": 20, "orb": 12, "drb": 30, "trb": 42, "ast": 22,
            "stl": 9, "blk": 4, "tov": 14, "pf": 21}
    teams = _team_games([{"game_id": g, "season": 1984, "team_abbr": "AAA", "pts": 100} for g in ("g1", "g2")])
    players = _player_sums([{"game_id": "g1", "pts": 100, **full, "n_stl": 1},       # a un jugador le falta el robo
                            {"game_id": "g2", "pts": 100, **full, "fg": 41}])        # 2·41 + 4 + 16 ≠ 100
    out = fill_from_players(teams, players, _bbref(teams, players))
    assert "stl" not in out.loc[0, "filled_from_players"] and pd.isna(out.loc[0, "stl"])
    assert pd.isna(out.loc[1, "stl"])        # sin el dato en un partido, la temporada no se puede comprobar
    assert out.loc[0, ["fg", "fg3", "ft"]].tolist() == [40, 4, 16]
    assert out.loc[1, ["fg", "fg3", "ft"]].isna().all() and out.loc[1, "fga"] == 88


def test_team_totals_from_players_never_contradict_the_source():
    full = {"fg": 40, "fga": 88, "fg3": 4, "fg3a": 3, "ft": 16, "fta": 20, "orb": 12, "drb": 33, "trb": 45, "ast": 22,
            "stl": 9, "blk": 4, "tov": 14, "pf": 21}
    # la fuente trae 5 triples y 40 rebotes; sus jugadores, 3 triples intentados y 12 + 33 rebotes
    teams = _team_games([{"game_id": "g1", "season": 1985, "team_abbr": "AAA", "pts": 100, "fg": 40, "fga": 88,
                          "fg3": 5, "ft": 15, "fta": 20, "trb": 40, "ast": 22}])
    players = _player_sums([{"game_id": "g1", "pts": 100, **full}])
    out = fill_from_players(teams, players, _bbref(teams, players))
    assert pd.isna(out.loc[0, "fg3a"])                            # 5 de 3 sería imposible: no se rellena
    assert pd.isna(out.loc[0, "orb"]) and pd.isna(out.loc[0, "drb"])   # 12 + 33 ≠ 40
    assert out.loc[0, "filled_from_players"] == ["stl", "blk", "pf"]
    assert (out.loc[0, "fg3"], out.loc[0, "trb"]) == (5, 40)


def test_team_three_point_attempts_from_players_never_exceed_field_goal_attempts():
    """Con las canastas desconocidas solo la regla fg3a ≤ fga lo ve (revisión de Codex de la PR #8)."""
    full = {"fg": 40, "fga": 88, "fg3": 4, "fg3a": 85, "ft": 16, "fta": 20}
    # la fuente trae 80 tiros de campo; sus jugadores, 85 triples intentados. 2·40 + 4 + 16 = 100 ≠ 101: los anotados
    # no se completan y las canastas siguen desconocidas
    teams = _team_games([{"game_id": "g1", "season": 1985, "team_abbr": "AAA", "pts": 101, "fga": 80}])
    players = _player_sums([{"game_id": "g1", "pts": 101, **full}])
    out = fill_from_players(teams, players, _bbref(teams, players))
    assert pd.isna(out.loc[0, "fg"]) and pd.isna(out.loc[0, "fg3a"]) and out.loc[0, "fga"] == 80
    assert out.loc[0, "filled_from_players"] == []      # se deshace lo comprobado con la temporada del grupo de tiro


def test_team_made_shots_from_players_are_kept_when_the_rest_of_the_group_is_undone():
    full = {"fg": 40, "fga": 88, "fg3": 4, "fg3a": 85, "ft": 16, "fta": 20}
    teams = _team_games([{"game_id": "g1", "season": 1985, "team_abbr": "AAA", "pts": 100, "fga": 80}])
    players = _player_sums([{"game_id": "g1", "pts": 100, **full}])
    out = fill_from_players(teams, players, _bbref(teams, players))
    assert pd.isna(out.loc[0, "fg3a"]) and pd.isna(out.loc[0, "fta"])
    assert out.loc[0, "filled_from_players"] == ["fg", "fg3", "ft"]   # cuadran con el partido: no se deshacen


def test_team_made_shots_from_players_do_not_depend_on_later_games():
    """El ML predice cada partido con lo anterior: los anotados completados solo pueden depender de su partido. Aquí
    un partido posterior decide si la temporada de triples intentados cuadra con BBRef (y entonces 85 > 80 tiros de
    campo se deshace) o no; los anotados del primero son los mismos en los dos casos."""
    full = {"fg": 40, "fga": 88, "fg3": 4, "fg3a": 85, "ft": 16, "fta": 20}
    teams = _team_games([{"game_id": g, "season": 1985, "team_abbr": "AAA", "pts": 100, "fga": 80} for g in ("g1", "g2")])
    for later_fg3a in (85, 84):          # BBRef fijo en 170: con 84 la temporada no cuadra
        players = _player_sums([{"game_id": "g1", "pts": 100, **full},
                                {"game_id": "g2", "pts": 100, **full, "fg3a": later_fg3a}])
        first = fill_from_players(teams, players, _bbref(teams, players, {(1985, "AAA", "fg3a"): 170})).loc[0]
        assert first[["fg", "fg3", "ft"]].tolist() == [40, 4, 16]
        assert pd.isna(first["fg3a"]) and {"fg", "fg3", "ft"} <= set(first["filled_from_players"])


def test_team_made_shots_come_from_the_players_of_the_game_only():
    """Revisiones de Codex de la PR #8: los anotados se completan (y los ceros se anulan) con los jugadores tal como
    salen en el partido (`game`, game_player_sums), no con los que deja drop_contradicted_by_bbref decidiendo con la
    temporada completa (`players`). Lo comprobado con la temporada sigue usando `players`, que cuadra con BBRef."""
    full = {"fg": 45, "fga": 90, "fg3": 0, "fg3a": 0, "ft": 24, "fta": 30, "ast": 20, "pf": 25}
    teams = _team_games([{"game_id": "g1", "season": 1976, "team_abbr": "CLE", "pts": 114},
                         {"game_id": "g2", "season": 1961, "team_abbr": "CIN", "pts": 137},
                         {"game_id": "g3", "season": 1983, "team_abbr": "SAS", "pts": 105, "fg": 39, "fg3": 0,
                          "ft": 27, "fga": 80}])
    # temporada completa: a CLE se le quita una fila de 23 puntos (Elmore Smith, con dos equipos ese día) y a CIN una
    # de 0 (Phil Jordon)
    players = _player_sums([{"game_id": "g1", "pts": 114, **full}, {"game_id": "g2", "pts": 137, "fg": 48, "ft": 41},
                            {"game_id": "g3", "pts": 105, "fg": 38, "fg3": 2, "ft": 27, "fga": 80}])
    # el partido: CLE no cuadra con el marcador; CIN sí; SAS no tiene triples (su 0 no es contradicho)
    game = _player_sums([{"game_id": "g1", "n_players": 3, "pts": 137, "fg": 54, "fg3": 0, "ft": 29,
                          **{f"n_{c}": 3 for c in ("fg", "fg3", "ft")}},
                         {"game_id": "g2", "n_players": 3, "pts": 137, "fg": 48, "fg3": 0, "ft": 41,
                          **{f"n_{c}": 3 for c in ("fg", "fg3", "ft")}},
                         {"game_id": "g3", "pts": 105, "fg": 39, "fg3": 0, "ft": 27}])
    zeros = null_zeros_contradicted_by_players(teams, game)
    assert zeros.loc[2, ["fg", "fg3", "ft"]].tolist() == [39, 0, 27]      # el 0 de triples no se anula
    out = fill_from_players(zeros, players, _bbref(zeros, players), game)
    assert out.loc[0, ["fg", "ft"]].isna().all()
    assert out.loc[0, "filled_from_players"] == ["fga", "fta", "ast", "pf"]
    assert out.loc[1, ["fg", "ft"]].tolist() == [48, 41] and out.loc[1, "filled_from_players"] == ["fg", "ft"]


def test_team_totals_not_checked_with_the_season_do_not_depend_on_later_games():
    """Revisión de Codex de la PR #8 (confirmación final): los ceros contradichos se anulaban con los jugadores que deja
    drop_contradicted_by_bbref con la temporada completa. Si un partido posterior hacía que se le quitara al equipo la
    fila de los 2 tiros libres, su 0 de intentados se quedaba y deshacía los anotados (2 libres de 0 intentados). Con
    BBRef fijo, todo lo que no se completa con la temporada (SEASON_CHECKED) es igual con y sin esa fila."""
    teams = _team_games([{"game_id": "g1", "season": 1985, "team_abbr": "AAA", "pts": 100, "fga": 85, "fg3a": 2,
                          "fta": 0, "ast": 0}])
    game = _player_sums([{"game_id": "g1", "pts": 100, "fg": 49, "fg3": 0, "ft": 2, "fga": 85, "fg3a": 2, "fta": 2,
                          "ast": 1}])
    without_row = _player_sums([{"game_id": "g1", "pts": 98, "fg": 49, "fg3": 0, "ft": 0, "fga": 85, "fg3a": 2,
                                 "fta": 0, "ast": 0}])
    bbref = _bbref(teams, game, {(1985, "AAA", "ast"): 99})     # fijo; sus asistencias de la temporada no cuadran
    outs = [complete_team_totals(teams, game, players, bbref).loc[0] for players in (game, without_row)]
    known = lambda out, cols: [None if pd.isna(out[c]) else out[c] for c in cols]
    season = [{c for c in out["filled_from_players"] if c in SEASON_CHECKED} for out in outs]
    assert season == [{"fta"}, set()]           # los 2 intentos solo se completan si la temporada cuadra
    for out in outs:
        assert known(out, ["fg", "fg3", "ft", "ast"]) == [49, 0, 2, None]   # el 0 de asistencias es contradicho
        assert [c for c in out["filled_from_players"] if c not in SEASON_CHECKED] == ["fg", "fg3", "ft"]
    rest = [c for c in BOX if c != "fta"]
    assert known(outs[0], rest) == known(outs[1], rest)


def test_team_game_player_sums_ignore_participation_evidence(tmp_path, monkeypatch):
    """Confirmación de Codex de la PR #8: la evidencia de participación decide con la temporada (hoopR: si el jugador
    jugó otro partido, si su nombre cruza con ESPN) si cuenta un jugador sin nada registrado. Con su tiro de campo nulo,
    la suma de anotados del equipo quedaba incompleta o no según los partidos posteriores. Las sumas del partido solo
    cuentan lo registrado en el box: salen iguales diga lo que diga hoopR."""
    monkeypatch.setattr(paths, "EOIN", tmp_path)
    zero = dict.fromkeys(["numMinutes", "points", "fieldGoalsMade", "fieldGoalsAttempted", "threePointersMade",
                          "threePointersAttempted", "freeThrowsMade", "freeThrowsAttempted", "reboundsOffensive",
                          "reboundsDefensive", "reboundsTotal", "assists", "steals", "blocks", "turnovers",
                          "foulsPersonal", "plusMinusPoints"], 0)

    def row(person: int, **stats) -> dict:
        return {"gameId": 29800001, "personId": person, "firstName": "J", "lastName": f"P{person}", "playerteamId": 1,
                "home": 1, "startingPosition": "", **zero, **stats}

    pd.DataFrame([row(1, numMinutes=30, points=60, fieldGoalsMade=25, fieldGoalsAttempted=50, freeThrowsMade=10,
                      freeThrowsAttempted=12),
                  row(2, numMinutes=18, points=40, fieldGoalsMade=17, fieldGoalsAttempted=35, threePointersMade=2,
                      threePointersAttempted=5, freeThrowsMade=4, freeThrowsAttempted=6),
                  row(3, fieldGoalsMade=pd.NA)]           # 0 minutos, nada registrado y el tiro de campo nulo
                 ).astype({"fieldGoalsMade": "Int64"}).to_csv(tmp_path / "PlayerStatistics.csv", index=False)
    con = duckdb.connect()
    con.execute("""CREATE TABLE silver_games AS
                   SELECT '0029800001' AS game_id, 1998 AS season, 'regular' AS season_type, DATE '1998-02-05' AS game_date,
                          1::BIGINT AS home_franchise_id, 2::BIGINT AS away_franchise_id, 100 AS home_pts, 90 AS away_pts""")
    sums = []
    for hoopr_played in ("FALSE", "NULL"):   # no jugó ningún partido de la temporada / sí jugó otros: no dice nada
        con.execute(f"""CREATE OR REPLACE TABLE silver_player_game_evidence AS
                        SELECT '0029800001' AS game_id, 3::BIGINT AS nba_person_id, TRUE AS blank, TRUE AS zero_minutes,
                               NULL::BOOLEAN AS in_pbp, {hoopr_played}::BOOLEAN AS hoopr_played""")
        sums.append(game_player_sums(con))
    pd.testing.assert_frame_equal(sums[0], sums[1])
    s = sums[0].iloc[0]
    assert (s["n_players"], s["pts"], s["fg"], s["n_fg"], s["fg3"], s["ft"]) == (2, 100, 42, 2, 2, 14)


def test_team_made_shots_from_players_without_three_point_line_count_unknown_triples_as_zero():
    """Antes de 1979-80 un triple desconocido de un jugador no impide cuadrar el marcador (como group_is_consistent)."""
    teams = _team_games([{"game_id": "g1", "season": 1975, "team_abbr": "AAA", "pts": 100}])
    players = _player_sums([{"game_id": "g1", "pts": 100, "fg": 40, "fg3": 0, "n_fg3": 1, "ft": 20}])
    out = fill_from_players(teams, players, _bbref(teams, players))
    assert out.loc[0, "filled_from_players"] == ["fg", "ft"]
    assert out.loc[0, ["fg", "ft"]].tolist() == [40, 20] and pd.isna(out.loc[0, "fg3"])


def test_team_games_contract_rejects_bad_filled_marks():
    """Antigravity, PR #8: marcas repetidas o anteriores a la primera temporada que se puede completar."""
    validate("team_games", TEAM_GAMES, _team_games_contract(1975, ["trb"]))
    for season, filled in ((1975, ["trb", "trb"]), (1960, ["trb"])):
        with pytest.raises(RuntimeError, match="team_games"):
            validate("team_games", TEAM_GAMES, _team_games_contract(season, filled))


def test_team_totals_from_players_without_bbref_season_fill_only_made_shots():
    """El play-in no tiene totales de temporada en BBRef: solo los anotados, que se comprueban con el marcador."""
    full = {"fg": 40, "fga": 88, "fg3": 4, "fg3a": 10, "ft": 16, "fta": 20, "orb": 12, "drb": 30, "trb": 42, "ast": 22,
            "stl": 9, "blk": 4, "tov": 14, "pf": 21}
    teams = _team_games([{"game_id": "g1", "season": 2021, "season_type": "play_in", "team_abbr": "AAA", "pts": 100}])
    players = _player_sums([{"game_id": "g1", "pts": 100, **full}])
    out = fill_from_players(teams, players, _bbref(teams, players).iloc[0:0])
    assert out.loc[0, "filled_from_players"] == ["fg", "fg3", "ft"]
    assert out.loc[0, ["fga", "trb", "ast", "stl"]].isna().all()


def test_playoff_team_totals_count_filled_games_as_gaps():
    """LAL 1982: la fuente trae 3 triples intentados en un partido y en el otro se completan 5 con sus jugadores, pero
    BBRef dice 7 en la serie. Lo completado cuenta como hueco y manda BBRef, en vez de sumar 3 + 5 = 8."""
    con = duckdb.connect()
    shooting = {"fg": 40, "fga": 80, "ft": 18, "fta": 20}
    games = pd.DataFrame([
        {"game_id": g, "franchise_id": f, "opp_franchise_id": 3 - f, "team_abbr": "AAA" if f == 1 else "BBB",
         "win": f == 1, **dict.fromkeys(BOX, pd.NA), **shooting, "fg3": fg3, "fg3a": fg3a, "pts": 98 + fg3,
         "filled": filled}
        for g, f, fg3, fg3a, filled in [("g1", 1, 1, 3, ""), ("g1", 2, 0, 1, ""),
                                         ("g2", 1, 2, 5, "fg3a"), ("g2", 2, 0, 1, "")]
    ]).astype({c: "Int64" for c in [*BOX, "pts"]})
    con.register("games_df", games)
    con.execute("""CREATE TABLE silver_team_games AS
                   SELECT * EXCLUDE (filled), 1982 AS season, 'playoffs' AS season_type, 48.0 AS game_minutes,
                          CASE WHEN filled = '' THEN []::VARCHAR[] ELSE string_split(filled, ',') END AS filled_from_players
                   FROM games_df""")
    con.execute("""CREATE TABLE xref_teams AS SELECT * FROM (VALUES (1982, 1, 'NBA', 'A'), (1982, 2, 'NBA', 'B'))
                   t(season, franchise_id, lg, team_name)""")
    seasons = pd.DataFrame([{"season": 1982, "season_type": "playoffs", "team_abbr": "AAA", "is_season_total": False,
                             "n_teams": 1, **dict.fromkeys(FILL_FROM_PLAYERS, pd.NA),
                             "fg": 80, "fga": 160, "fg3": 3, "fg3a": 7, "ft": 36, "fta": 40}])
    con.register("seasons_df", seasons.astype({c: "Int64" for c in FILL_FROM_PLAYERS}))
    con.execute("CREATE TABLE silver_player_seasons AS SELECT * FROM seasons_df")
    out = build_playoffs(con).set_index("team_abbr")
    assert out.loc["AAA", "fg3a"] == 7
    assert out.loc["AAA", "opp_fg3a"] == 2 and out.loc["BBB", "fg3a"] == 2
    assert pd.isna(out.loc["BBB", "opp_fg3a"])      # el rival solo tiene BBRef para sus propios totales
    # un 0 completado sí se suma (los tapones de NYK a PHI en 1983): no puede dar de más
    con.execute("UPDATE silver_team_games SET fg3a = 0 WHERE list_contains(filled_from_players, 'fg3a')")
    assert build_playoffs(con).set_index("team_abbr").loc["BBB", "opp_fg3a"] == 3


def _standings_table(table_id: str, groups: dict[str, list[tuple[str, str, int, int]]]) -> str:
    body = ""
    for division, teams in groups.items():
        body += f'<tr class="thead"><th colspan="8">{division} Division</th></tr>'
        for abbr, name, w, l in teams:
            body += (f'<tr class="full_table"><th data-stat="team_name"><a href="/teams/{abbr}/1985.html">{name}</a>*'
                     f'</th><td data-stat="wins">{w}</td><td data-stat="losses">{l}</td>'
                     f'<td data-stat="win_loss_pct">.5</td><td data-stat="gb">—</td></tr>')
    return f'<table id="{table_id}"><tbody>{body}</tbody></table>'


def test_parse_standings_both_eras():
    """Hasta 1970 una tabla sin conferencia y con las divisiones de entonces; desde 1971 una por conferencia.
    El orden de la tabla (con los desempates de BBRef) es el puesto en la división."""
    old = scrape_bbref.parse_standings(_standings_table("divs_standings_", {
        "Eastern": [("BOS", "Boston Celtics", 62, 18), ("NYK", "New York Knicks", 31, 49)],
        "Western": [("LAL", "Los Angeles Lakers", 49, 31)]}))
    assert old[["conference", "division", "division_order", "team_abbr_link"]].values.tolist() == [
        [None, "Eastern", 1, "BOS"], [None, "Eastern", 2, "NYK"], [None, "Western", 1, "LAL"]]
    assert old["playoff_marker"].tolist() == ["*", "*", "*"]
    new = scrape_bbref.parse_standings(
        _standings_table("divs_standings_E", {"Atlantic": [("BOS", "Boston Celtics", 63, 19)]})
        + _standings_table("divs_standings_W", {"Midwest": [("UTA", "Utah Jazz", 41, 41), ("SAS", "San Antonio Spurs", 41, 41)]}))
    assert new[["conference", "division", "division_order", "team_abbr_link", "wins"]].values.tolist() == [
        ["East", "Atlantic", 1, "BOS", "63"], ["West", "Midwest", 1, "UTA", "41"], ["West", "Midwest", 2, "SAS", "41"]]


def test_absence_comments_are_classified():
    comments = pd.Series(["DNP - Coach's Decision", "DND - Sprained Left Ankle", "NWT - Personal", "DND - Rest",
                          "Inactive - Injury/Illness", "NWT_LEAGUE_SUSPENSION", "DNT - Flu", "DNP_TRADE",
                          "DND - College Night", "no memo for staff", None, "DNP - Disciplinary Reasons",
                          "DND - Rest - Sore Lower Back", "DND - Rest (back-to-back)", "DND", "DNP - Herniated Disc",
                          "NWT - Ruptured Right Patella Tendon", "DND - Bronchitis", "DND - Planned Recovery Day",
                          "DND - Did Not Dress", "DNP - NWT", "DND - Inactive", "DNP - Separated Lt. Ribs",
                          "NWT - Personal - Washington"])
    out = classify(comments)
    assert out["status"].tolist() == ["dnp", "dnd", "nwt", "dnd", "inactive", "nwt", "dnt", "dnp", "dnd", "other", "other",
                                      "dnp", "dnd", "dnd", "dnd", "dnp", "nwt", "dnd", "dnd",
                                      "dnd", "nwt", "inactive", "dnp", "nwt"]
    assert out["category"].tolist() == ["coach_decision", "injury_illness", "personal", "rest", "injury_illness",
                                        "suspension", "injury_illness", "not_with_team", "other", "other", "unknown",
                                        "suspension", "injury_illness", "rest", "unknown", "injury_illness",
                                        "injury_illness", "injury_illness", "rest",
                                        "unknown", "not_with_team", "unknown", "injury_illness", "personal"]
    assert out.loc[1, "reason"] == "Sprained Left Ankle"
    assert pd.isna(out.loc[10, "reason"])
    # 3ª revisión de Codex: motivos médicos que caían en other/not_with_team y "Not Yet With Team"
    extra = classify(pd.Series(["DND - Anemia", "DNP - Chicken Pox", "NWT - Fever", "DND - Pneumothorax",
                                "Not Yet With Team"]))
    assert extra["category"].tolist() == ["injury_illness"] * 4 + ["not_with_team"]


def test_player_games_contradicted_by_bbref_are_dropped():
    from src.silver.games import drop_contradicted_by_bbref

    def row(pid, person, team, fid, date, season=1980, game="g", opp=99, home=True, win=True):
        return {"game_id": game, "season": season, "season_type": "regular", "player_id": pid, "team_abbr": team,
                "nba_person_id": person, "franchise_id": fid, "opp_franchise_id": opp,
                "game_date": pd.Timestamp(date), "is_home": home, "win": win}

    games = pd.DataFrame([
        # Jones: BBRef 1 partido en HOU y 2 en CHI; Eoin le da 2 en HOU, uno el mismo día que juega con CHI
        row("jones", 1, "HOU", 10, "1980-01-01"), row("jones", 1, "HOU", 10, "1980-01-05"),
        row("jones", 1, "CHI", 20, "1980-01-05"), row("jones", 1, "CHI", 20, "1980-01-09"),
        # Smith: BBRef solo lo tiene en POR; la fila de HOU sobra
        row("smith", 2, "POR", 30, "1980-01-02"), row("smith", 2, "HOU", 10, "1980-01-03"),
        # Marion: dos equipos el mismo día y cuadra en los dos (partido repetido): se quedan ambos
        row("marion", 3, "PHO", 40, "1980-01-04"), row("marion", 3, "MIA", 50, "1980-01-04"),
        # sin player_id, sin BBRef o en la temporada en curso no se toca (BBRef 2027 no lo tiene en HOU)
        row(None, 4, "HOU", 10, "1980-01-03"), row("nobbref", 5, "HOU", 10, "1980-01-03"),
        row("smith", 2, "HOU", 10, "2027-01-07", season=2027),
        # Marciulionis: en origen con CLE en un CLE-DEN; BBRef lo tiene en DEN, el rival: se pasa de lado
        row("marcis", 6, "CLE", 60, "1980-01-06", game="m", opp=70, home=True, win=False),
        row("denver", 7, "DEN", 70, "1980-01-06", game="m", opp=60, home=False, win=True),
    ])
    bbref = pd.DataFrame({"season": [1980] * 8 + [2027], "season_type": ["regular"] * 9,
                          "player_id": ["jones", "jones", "jones", "smith", "marion", "marion", "marcis", "denver",
                                        "smith"],
                          "team_abbr": ["HOU", "CHI", "TOT", "POR", "PHO", "MIA", "DEN", "DEN", "POR"],
                          "g": [1, 2, 3, 1, 1, 1, 1, 1, 1]})
    out = drop_contradicted_by_bbref(games, bbref, last_complete=2026)
    kept = set(zip(out["player_id"].fillna("-"), out["team_abbr"], out["game_date"].dt.strftime("%m-%d"), strict=True))
    assert ("jones", "HOU", "01-05") not in kept and ("smith", "HOU", "01-03") not in kept
    assert {("jones", "HOU", "01-01"), ("jones", "CHI", "01-05"), ("marion", "PHO", "01-04"),
            ("marion", "MIA", "01-04"), ("-", "HOU", "01-03"), ("nobbref", "HOU", "01-03"),
            ("smith", "HOU", "01-07")} <= kept
    assert len(out) == len(games) - 2
    moved = out[out["player_id"] == "marcis"].iloc[0]
    assert (moved["team_abbr"], moved["franchise_id"], moved["opp_franchise_id"], moved["is_home"], moved["win"]) == (
        "DEN", 70, 60, False, True)
    # sin el límite de temporada, la fila de 2027 (HOU, que BBRef no tiene) sí se quitaría
    assert len(drop_contradicted_by_bbref(games, bbref, last_complete=2027)) == len(games) - 3


def test_participation_from_evidence_truth_table():
    """Regla de participación sin estadísticas (EVIDENCE_PLAYED_SQL), revisiones finales de la PR #3."""
    from src.silver.games import EVIDENCE_PLAYED_SQL

    cases = [  # blank, zero_minutes, in_pbp, hoopr_played -> jugó
        (True, False, True, None, True),     # visto en pista en el jugada a jugada
        (False, True, True, False, False),   # DNP explícito + sustitución anulada: ni con 0 minutos (Shane Heal)
        (False, False, True, None, True),    # DNP explícito, en pista y hoopR no dice nada
        (True, True, None, None, True),      # sin jugada a jugada ni hoopR: 0 minutos en Eoin (Eddie House)
        (True, True, None, False, False),    # 0 minutos pero hoopR dice que no jugó (inactivos de 2026)
        (True, False, None, True, True),     # hoopR con minutos
        (True, False, None, None, False),    # nadie dice nada
        (False, True, None, True, False),    # DNP explícito sin jugada a jugada: se respeta el comentario
        (True, False, False, True, False),   # el jugada a jugada manda: no estuvo en pista
    ]
    con = duckdb.connect()
    for blank, zero, pbp, hoopr, expected in cases:
        got = con.execute(f"SELECT {EVIDENCE_PLAYED_SQL} FROM (SELECT ?::BOOLEAN AS blank, ?::BOOLEAN AS zero_minutes, "
                          "?::BOOLEAN AS in_pbp, ?::BOOLEAN AS hoopr_played) e",
                          [blank, zero, pbp, hoopr]).fetchone()[0]
        assert bool(got) is expected, (blank, zero, pbp, hoopr)


def test_names_comparable_between_nba_and_espn():
    import duckdb

    from src.silver.participation import norm_name_sql

    con = duckdb.connect()
    names = ["Lonnie Walker IV", "Nikola Jokić", "Juan Toscano-Anderson", "Gary Payton II", "D'Angelo  Russell",
             "T.J. Ford", "Otto Porter Jr."]
    got = [con.execute(f"SELECT {norm_name_sql('?')}", [n]).fetchone()[0] for n in names]
    assert got == ["lonnie walker", "nikola jokic", "juan toscanoanderson", "gary payton", "dangelo russell",
                   "tj ford", "otto porter"]


def test_conference_ranking_allows_ties_only_as_ranking():
    assert _is_competition_ranking([1, 2, 3, 4])
    assert _is_competition_ranking([1, 2, 2, 4, 5])        # empate compartido (liga, o sin desempate posible)
    assert not _is_competition_ranking([1, 2, 2, 3])       # tras un empate no puede seguir el 3
    assert not _is_competition_ranking([2, 3, 4])


def test_ranks_follow_win_pct():
    """Los desempates ordenan a los empatados, nunca a un equipo con peor balance por delante; un puesto compartido
    es un empate a % de victorias."""
    def standings(pcts, ranks):
        return pd.DataFrame({"season": 2016, "conference": "East", "win_pct": pcts, "conference_rank": ranks})

    assert _rank_follows_win_pct(standings([0.7, 0.5, 0.5, 0.4], [1, 3, 2, 4]), ["season", "conference"],
                                 "conference_rank")
    assert _rank_follows_win_pct(standings([0.7, 0.5, 0.5, 0.4], [1, 2, 2, 4]), ["season", "conference"],
                                 "conference_rank")
    assert not _rank_follows_win_pct(standings([0.7, 0.5, 0.6, 0.4], [1, 2, 3, 4]), ["season", "conference"],
                                     "conference_rank")
    assert not _rank_follows_win_pct(standings([0.7, 0.5, 0.6, 0.4], [1, 2, 2, 4]), ["season", "conference"],
                                     "conference_rank")


def test_unrecorded_stats_by_era_become_null():
    """Robos de 1965, pérdidas de 1975 o +/- de 1990 valen 0 en origen porque no se contaban: NULL. Desde la temporada
    en que se registran, el 0 es real. Los triples de antes de 1980 se quedan en 0 (no había línea de tres)."""
    df = pd.DataFrame({"season": [1950, 1965, 1975, 1990, 1997],
                       "ast": [3, 4, 5, 6, 7], "trb": [0, 10, 9, 8, 7], "stl": [0, 0, 2, 0, 0], "blk": [0, 0, 1, 0, 0],
                       "tov": [0, 0, 0, 3, 0], "plus_minus": [0, 0, 0, 0, 0], "fg3": [0, 0, 0, 1, 2]})
    out = clean_unrecorded_by_era(df)
    assert pd.isna(out.loc[0, "trb"]) and out.loc[1, "trb"] == 10
    assert out["stl"].isna().tolist() == [True, True, False, False, False]
    assert out["tov"].isna().tolist() == [True, True, True, False, False]
    assert out["plus_minus"].isna().tolist() == [True, True, True, True, False]
    assert out["fg3"].tolist() == [0, 0, 0, 1, 2] and out["ast"].tolist() == [3, 4, 5, 6, 7]


def test_playoff_team_totals_filled_from_bbref_players():
    """8ª revisión: robos y tapones de BBRef corrigen los ceros no registrados; el resto solo rellena huecos."""
    na = pd.NA
    cols = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "pf", "stl", "blk", "pts"]
    teams = pd.DataFrame(
        [[170, 404, 1, 3, 80, 100, na, na, 190, 90, 120, 0, 0, 421],          # ATL 1984: rebotes sin desglose
         [1003, 1879, 5, 20, 400, 500, 300, 603, 903, 600, 500, 170, 143, 2411],
         [na, na, na, na, na, na, na, na, na, na, na, na, na, 300],           # BOS 1960: box incompleto
         [na, na, na, na, na, na, na, na, na, na, na, na, na, 301]],          # BBRef no cuadra con el marcador
        columns=cols).astype("Float64")
    teams.insert(0, "team_abbr", ["ATL", "LAL", "BOS", "SYR"])
    teams.insert(0, "season", [1984, 1984, 1960, 1960])
    players = pd.DataFrame(
        [[171, 404, 1, 3, 79, 100, 60, 130, 190, 91, 120, 39, 23, 421],
         [1003, 1879, 5, 20, 400, 500, 300, 600, 900, 600, 500, 173, 143, 2411],
         [110, 250, None, None, 80, 100, None, None, 200, 50, 70, None, None, 300],
         [110, 250, None, None, 80, 100, None, None, 200, 50, 70, None, None, 300]],
        columns=cols)
    players.insert(0, "team_abbr", ["ATL", "LAL", "BOS", "SYR"])
    players.insert(0, "season", [1984, 1984, 1960, 1960])
    out = fill_from_player_totals(teams.copy(), players[["season", "team_abbr", *FILL_FROM_PLAYERS]])
    assert (out.loc[0, "stl"], out.loc[0, "blk"], out.loc[1, "stl"]) == (39, 23, 173)   # BBRef manda
    assert pd.isna(out.loc[2, "stl"])                                  # antes de 1974 no se registraban
    assert out.loc[0, "fg"] == 170 and out.loc[1, "drb"] == 603        # grupos completos: no se tocan
    assert (out.loc[0, "orb"], out.loc[0, "drb"], out.loc[0, "trb"]) == (60, 130, 190)  # hueco: grupo entero
    assert (out.loc[2, "fg"], out.loc[2, "fga"], out.loc[2, "trb"]) == (110, 250, 200)
    assert pd.isna(out.loc[2, "fg3"])                                  # sin línea de triples
    assert pd.isna(out.loc[3, "fg"]) and out.loc[3, "trb"] == 200      # 2·110 + 80 ≠ 301: el tiro no se rellena


def test_ranges_compacts_seasons():
    assert _ranges([1997, 1998, 1999, 2003, 2020, 2021]) == "1997–1999, 2003, 2020–2021"
    assert _ranges([]) == "ninguna"


def test_safe_write_never_loses_data(tmp_path):
    target = tmp_path / "2026.csv"
    full = pd.DataFrame({"season": 2026, "team": ["BOS", "NYK", "LAL"], "salary": [1, 2, 3]})
    assert safe_write(full, target, group_col="team")
    assert not safe_write(full.iloc[:1], target, group_col="team")             # una sola plantilla
    assert not safe_write(full.iloc[0:0], target)                              # tabla vacía
    assert not safe_write(full.drop(columns="salary"), target)                 # pierde una columna
    assert len(pd.read_csv(target)) == 3 and not list(tmp_path.glob("*.tmp"))
    extra = full.iloc[:1].assign(salary=4)
    assert safe_write(pd.concat([full, extra]), target, group_col="team")         # más filas: sí
    assert len(pd.read_csv(target)) == 4
    assert not safe_write(pd.concat([full, extra, extra]), target, group_col="team")  # pero no filas idénticas
    assert not safe_write(full.drop(columns="team"), target, group_col="team")    # sin columna de agrupación


def test_replacement_problems_detects_silent_losses():
    """3ª revisión: mismas filas, columnas y nº de equipos, pero datos perdidos."""
    old = pd.DataFrame({"team": ["BOS", "BOS", "NYK", "LAL"], "salary": [10, 20, 30, 40]})
    no_bos_salaries = old.assign(salary=[None, None, 30, 40])        # Boston deja de traer importes
    swapped = old.assign(team=["BOS", "BOS", "NYK", "MIA"])           # LAL sustituido por MIA
    assert replacement_problems(old, no_bos_salaries, "team")
    assert replacement_problems(old, swapped, "team")
    assert replacement_problems(old, no_bos_salaries)                  # también sin agrupación
    assert replacement_problems(old, old, "team") == []


def test_replacement_problems_blank_cells_are_missing():
    """4ª revisión: el HTML trae '' (no None) en las celdas vacías; al releer el CSV son nulos. También '  ', '--'
    y valores no numéricos en una columna numérica cuentan como pérdida."""
    old = pd.DataFrame({"team": ["BOS", "BOS", "NYK"], "player_id": ["a", "b", "c"],
                        "salary": ["$10,000", "$20,000", "$30,000"], "pos": ["G", "F", "C"]})
    for bad in ("", "   ", "--", "abc", "20%"):
        new = old.assign(salary=[bad, bad, "$30,000"])
        assert replacement_problems(old, new, "team", ("team", "player_id"), scrape_bbref.SALARY_PARSERS), bad
    assert replacement_problems(old, old.assign(pos=["", "F", "C"]), "team")            # texto vacío también
    # el mismo CSV releído como texto (celdas vacías = '') no se considera pérdida
    reread = old.assign(pos=["G", "F", "C"], salary=["$10,000", "$20,000", "$30,000"])
    assert replacement_problems(old.assign(pos=["G", "", "C"]), reread.assign(pos=["G", "", "C"]), "team") == []


def test_replacement_problems_business_keys():
    """Un jugador sustituido por una segunda fila de un compañero conserva filas y equipos, pero pierde su clave."""
    old = pd.DataFrame({"team_id": ["ATL", "ATL", "BOS"], "player_id": ["alexani01", "bradlto01", "tatumja01"],
                        "pts": ["82", "10", "200"]})
    swapped = old.copy()
    swapped.loc[0] = swapped.loc[1]
    problems = replacement_problems(old, swapped, "team_id", ("team_id", "player_id"))
    assert any("claves perdidas" in p and "alexani01" in p for p in problems)
    assert replacement_problems(old, old.iloc[[2, 0, 1]], "team_id", ("team_id", "player_id")) == []  # orden da igual
    assert replacement_problems(old, old.drop(columns="player_id"), "team_id", ("team_id", "player_id"))


def test_replacement_uses_silver_conversions():
    """5ª revisión: '82%', '8 2' o '82,' no son números para Silver, así que tampoco cuentan como conocidos aquí."""
    from src.common.numbers import money, to_number
    from src.silver import salaries

    assert salaries._money is money
    assert to_number(pd.Series(["82", "82%", "8 2", "82,", ".380"])).isna().tolist() == [False, True, True, True, False]
    old = pd.DataFrame({"team_id": ["ATL", "ATL"], "player_id": ["a", "b"], "pts": ["82", "10"]})
    for bad in ("82%", "8 2", "82,"):
        assert replacement_problems(old, old.assign(pts=[bad, "10"]), "team_id", ("team_id", "player_id")), bad


def test_replacement_compensated_loss_and_duplicates():
    """5ª revisión: perder el salario de un jugador y ganar uno de un compañero deja igual el recuento del equipo,
    pero no el del jugador; y una fila de más de una clave existente cambiaría los agregados de Silver."""
    old = pd.DataFrame({"team": ["BOS", "BOS", "BOS"], "player_id": ["tatumja01", "luisrj01", "brownja02"],
                        "salary": ["$54,126,450", "", "$53,000,000"]})
    keys, parsers = ("team", "player_id"), scrape_bbref.SALARY_PARSERS
    compensated = old.assign(salary=["", "$100,000", "$53,000,000"])
    assert any("por jugador" in p for p in replacement_problems(old, compensated, "team", keys, parsers))
    duplicated = pd.concat([old, old.iloc[[0]]], ignore_index=True)
    assert any("filas de más" in p for p in replacement_problems(old, duplicated, "team", keys, parsers))
    # completar un valor que faltaba, o añadir un jugador nuevo, sí se permite
    assert replacement_problems(old, old.assign(salary=["$54,126,450", "$1,000", "$53,000,000"]), "team", keys, parsers) == []
    newcomer = pd.concat([old, pd.DataFrame({"team": ["BOS"], "player_id": ["nuevo01"], "salary": ["$1"]})])
    assert replacement_problems(old, newcomer, "team", keys, parsers) == []
    # contratos múltiples legítimos que ya existían no son "filas de más"
    multi = pd.concat([old, old.iloc[[2]]], ignore_index=True)
    assert replacement_problems(multi, multi, "team", keys, parsers) == []


def test_replacement_rejects_new_duplicates():
    """6ª revisión: (A) el contrato vacío de Wallace sustituido por una copia exacta del otro; (B) un jugador que
    faltaba aparece dos veces en playoffs. Los contratos múltiples con importes distintos siguen permitidos."""
    keys, parsers = ("team", "player_id"), scrape_bbref.SALARY_PARSERS
    old = pd.DataFrame({"team": ["ATL", "ATL", "ATL"], "player_id": ["wallake01", "wallake01", "x01"],
                        "salary": ["$2,296,274", "", "$1,000"]})
    copied = old.copy()
    copied.loc[1] = copied.loc[0]
    assert any("idénticas" in p for p in replacement_problems(old, copied, "team", keys, parsers))
    other_contract = old.assign(salary=["$2,296,274", "$50,000", "$1,000"])
    assert replacement_problems(old, other_contract, "team", keys, parsers) == []

    po_keys = ("team_id", "player_id")
    po_old = pd.DataFrame({"team_id": ["ATL", "ATL"], "player_id": ["bradlto01", "x01"], "pts": ["10", "5"]})
    aw = pd.DataFrame({"team_id": ["ATL"], "player_id": ["alexani01"], "pts": ["82"]})
    twice = pd.concat([po_old, aw, aw], ignore_index=True)
    unique = ("player_id",)
    assert any("duplicadas" in p for p in replacement_problems(po_old, twice, "team_id", po_keys, unique_keys=unique))
    assert replacement_problems(po_old, pd.concat([po_old, aw]), "team_id", po_keys, unique_keys=unique) == []
    # 7ª revisión: el mismo jugador en dos equipos son claves (equipo, jugador) distintas, pero Silver exige una fila
    # por jugador y temporada en playoffs
    aw_bos = aw.assign(team_id="BOS")
    both = pd.concat([po_old, aw, aw_bos], ignore_index=True)
    assert any("duplicadas" in p for p in replacement_problems(po_old, both, "team_id", po_keys, unique_keys=unique))


def test_safe_write_first_write_rejects_duplicates(tmp_path):
    po_keys, unique = ("team_id", "player_id"), ("player_id",)
    df = pd.DataFrame({"team_id": ["ATL", "ATL"], "player_id": ["a", "a"], "pts": ["1", "2"]})
    assert not safe_write(df, tmp_path / "x.csv", group_col="team_id", key_cols=po_keys, unique_keys=unique)
    two_teams = df.assign(team_id=["ATL", "BOS"])                       # 7ª revisión: también en dos equipos
    assert not safe_write(two_teams, tmp_path / "x.csv", group_col="team_id", key_cols=po_keys, unique_keys=unique)
    # las filas sin player_id no cuentan como duplicadas (no se pueden cruzar, pero tampoco se suman dos veces)
    no_id = pd.DataFrame({"team_id": ["ATL", "BOS"], "player_id": ["", ""], "pts": ["1", "2"]})
    assert safe_write(no_id, tmp_path / "y.csv", group_col="team_id", key_cols=po_keys, unique_keys=unique)
    # 7ª revisión: primera escritura de salarios con el contrato de Wallace copiado dos veces
    wallace = pd.DataFrame({"team": ["ATL", "ATL", "ATL"], "player_id": ["wallake01", "wallake01", "x01"],
                            "salary": ["$2,296,274", "$2,296,274", "$1,000"]})
    assert not safe_write(wallace, tmp_path / "s.csv", group_col="team", key_cols=("team", "player_id"),
                          parsers=scrape_bbref.SALARY_PARSERS)
    two_contracts = wallace.assign(salary=["$2,296,274", "$50,000", "$1,000"])  # contratos distintos: sí
    assert safe_write(two_contracts, tmp_path / "s.csv", group_col="team", key_cols=("team", "player_id"),
                      parsers=scrape_bbref.SALARY_PARSERS)
    assert not (tmp_path / "x.csv").exists()


def test_safe_write_rejects_blank_regeneration(tmp_path):
    target = tmp_path / "2026.csv"
    full = pd.DataFrame({"season": 2026, "team": ["BOS", "BOS", "NYK"], "player_id": ["a", "b", "c"],
                         "salary": ["$10", "$20", "$30"]})
    assert safe_write(full, target, group_col="team", key_cols=("team", "player_id"))
    assert not safe_write(full.assign(salary=["", "", "$30"]), target, group_col="team", key_cols=("team", "player_id"))
    assert pd.read_csv(target)["salary"].tolist() == ["$10", "$20", "$30"]


def test_fetch_cache_only_makes_no_request(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(scrape_bbref, "CACHE_DIR", tmp_path)

    def no_network(*_a, **_k):
        raise AssertionError("petición HTTP en modo solo caché")

    monkeypatch.setattr(scrape_bbref.requests, "get", no_network)
    assert scrape_bbref.fetch("/teams/BOS/2026.html", cache_only=True) is None
    out = capsys.readouterr().out
    assert "no está en caché" in out and "404" not in out


def test_awards_summary_reports_cache_miss_and_rejections(monkeypatch, tmp_path, capsys):
    """Sin caché no se habla de 404; y el resumen refleja la escritura rechazada."""
    monkeypatch.setattr(scrape_bbref, "OUT_DIR", tmp_path)
    monkeypatch.setattr(scrape_bbref, "CACHE_DIR", tmp_path / "_html_cache")
    scrape_bbref.scrape_awards([2026], force=True)
    out = capsys.readouterr().out
    assert "no está en caché" in out and "sin página" in out and "404" not in out

    html = ('<table id="mvp"><tbody><tr><td data-stat="player" data-append-csv="a01">A</td></tr></tbody></table>'
            '<table id="leading_all_nba"><tbody><tr><td data-stat="player" data-append-csv="b01">B</td></tr></tbody></table>')
    monkeypatch.setattr(scrape_bbref, "fetch", lambda *_a, **_k: html)
    monkeypatch.setattr(scrape_bbref, "safe_write", lambda df, target, **_k: "award_shares" in target.name)
    (tmp_path / "awards").mkdir(exist_ok=True)
    (tmp_path / "awards" / "end_of_season_teams_2026.csv").write_text("season\n2026\n", encoding="utf-8")
    scrape_bbref.scrape_awards([2026], force=True)
    out = capsys.readouterr().out
    assert "!! awards 2026: votos 1 escritos, quintetos se conserva el existente" in out
    # 5ª revisión: sin CSV previo no se puede "conservar el existente"
    (tmp_path / "awards" / "end_of_season_teams_2026.csv").unlink()
    scrape_bbref.scrape_awards([2026], force=True)
    assert "quintetos no se escribe (no había CSV previo)" in capsys.readouterr().out


def _finals_mvp_row(label: str, player_id: str, name: str, team: str) -> str:
    return (f'<tr><th data-stat="season">{label}</th><td data-stat="lg_id">NBA</td>'
            f'<td data-stat="player" data-append-csv="{player_id}">{name}</td>'
            f'<td data-stat="team_id"><a href="/teams/{team}/2000.html">{team}</a></td></tr>')


def _champions(*rows: tuple[int, str, str]) -> duckdb.DuckDBPyConnection:
    """Conexión con silver_champions (temporada, campeón, subcampeón), como la que recibe Silver."""
    con = duckdb.connect()
    con.execute("CREATE TABLE silver_champions (season BIGINT, champion_abbr VARCHAR, runner_up_abbr VARCHAR)")
    con.executemany("INSERT INTO silver_champions VALUES (?, ?, ?)", list(rows))
    return con


def test_finals_mvp_from_bronze_to_silver(monkeypatch, tmp_path, capsys):
    """BBRef da la temporada como '1968-69': Bronze la guarda tal cual y Silver la pasa al año de cierre."""
    rows = [_finals_mvp_row("1999-00", "onealsh01", "Shaquille O'Neal", "LAL"),
            _finals_mvp_row("1968-69", "westje01", "Jerry West", "LAL")]
    page = '<table id="finals_mvp_NBA"><tbody>{}</tbody></table>'
    # West, del subcampeón: el único que la perdió
    con = _champions((1969, "BOS", "LAL"), (2000, "LAL", "IND"))
    monkeypatch.setattr(scrape_bbref, "OUT_DIR", tmp_path)
    monkeypatch.setattr(scrape_bbref, "CACHE_DIR", tmp_path / "_html_cache")
    monkeypatch.setattr(paths, "BBREF", tmp_path)
    with pytest.raises(FileNotFoundError, match="--only finals_mvp"):
        build_finals_mvp(con)
    calls = []
    monkeypatch.setattr(scrape_bbref, "fetch", lambda *a, **k: calls.append(k) or page.format("".join(rows)))
    scrape_bbref.scrape_finals_mvp()
    # la lista crece cada año: sin --force se vuelve a descargar; con --force, solo desde la caché
    scrape_bbref.scrape_finals_mvp(force=True)
    assert calls == [{"cache_only": False, "refresh": True}, {"cache_only": True, "refresh": False}]
    assert "OK finals_mvp: 2 temporadas" in capsys.readouterr().out
    assert pd.read_csv(tmp_path / "awards" / "finals_mvp.csv")["season"].tolist() == ["1999-00", "1968-69"]
    assert build_finals_mvp(con).to_dict("records") == [
        {"season": 1969, "player_id": "westje01", "player_name": "Jerry West", "team_abbr": "LAL"},
        {"season": 2000, "player_id": "onealsh01", "player_name": "Shaquille O'Neal", "team_abbr": "LAL"}]
    # un equipo que no jugó esa final (o una temporada sin final) para el build
    with pytest.raises(ValueError, match="2000 onealsh01 \\(LAL\\)"):
        build_finals_mvp(_champions((1969, "BOS", "LAL"), (2000, "SAS", "NYK")))
    with pytest.raises(ValueError, match="1969 westje01"):
        build_finals_mvp(_champions((2000, "LAL", "IND")))
    # una página con menos temporadas no pisa el CSV (Bronze no pierde filas)
    monkeypatch.setattr(scrape_bbref, "fetch", lambda *_a, **_k: page.format(rows[0]))
    scrape_bbref.scrape_finals_mvp()
    assert "se conserva el existente" in capsys.readouterr().out
    assert len(pd.read_csv(tmp_path / "awards" / "finals_mvp.csv")) == 2


def _serve(monkeypatch, html: str | None) -> list[str]:
    """requests.get simulado: responde 200 con `html` (None = sin red: la petición falla el test)."""
    class Response:
        status_code, content = 200, (html or "").encode()

        def raise_for_status(self):
            pass

    requests_made: list[str] = []

    def get(url, **_k):
        assert html is not None, f"petición HTTP sin red: {url}"
        requests_made.append(url)
        return Response()

    monkeypatch.setattr(scrape_bbref, "DELAY_S", 0)
    monkeypatch.setattr(scrape_bbref.requests, "get", get)
    return requests_made


def test_fetch_refresh_downloads_again_without_touching_the_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(scrape_bbref, "CACHE_DIR", tmp_path)
    cache = tmp_path / "awards__finals_mvp.html.gz"
    cache.write_bytes(gzip.compress(b"vieja"))
    requests_made = _serve(monkeypatch, "nueva")
    assert scrape_bbref.fetch("/awards/finals_mvp.html") == "vieja"                      # en caché: sin petición
    assert scrape_bbref.fetch("/awards/finals_mvp.html", cache_only=True, refresh=True) == "vieja"
    assert requests_made == []
    assert scrape_bbref.fetch("/awards/finals_mvp.html", refresh=True) == "nueva"
    assert requests_made == [scrape_bbref.BASE + "/awards/finals_mvp.html"]
    # la descarga no se guarda: la guarda quien la pidió cuando la ha validado
    assert gzip.decompress(cache.read_bytes()) == b"vieja"
    scrape_bbref.save_cache("/awards/finals_mvp.html", "validada")
    assert gzip.decompress(cache.read_bytes()) == b"validada"


def test_finals_mvp_incomplete_download_keeps_csv_and_cache(monkeypatch, tmp_path, capsys):
    """2ª revisión (Codex y Antigravity): una respuesta 200 sin la tabla no pisa ni el CSV ni la caché buena, y
    --force puede regenerar después sin red. Una página válida sí actualiza los dos."""
    monkeypatch.setattr(scrape_bbref, "OUT_DIR", tmp_path)
    monkeypatch.setattr(scrape_bbref, "CACHE_DIR", tmp_path / "_html_cache")
    page = '<table id="finals_mvp_NBA"><tbody>{}</tbody></table>'
    good = page.format(_finals_mvp_row("1968-69", "westje01", "Jerry West", "LAL"))
    csv, cache = tmp_path / "awards" / "finals_mvp.csv", tmp_path / "_html_cache" / "awards__finals_mvp.html.gz"
    _serve(monkeypatch, good)
    scrape_bbref.scrape_finals_mvp()
    assert len(pd.read_csv(csv)) == 1 and gzip.decompress(cache.read_bytes()).decode() == good

    _serve(monkeypatch, "<html>Mantenimiento</html>")
    scrape_bbref.scrape_finals_mvp()
    assert "no se guarda en la caché" in capsys.readouterr().out
    assert gzip.decompress(cache.read_bytes()).decode() == good and len(pd.read_csv(csv)) == 1

    _serve(monkeypatch, None)                                   # --force: solo la caché, sin red
    csv.unlink()
    scrape_bbref.scrape_finals_mvp(force=True)
    assert pd.read_csv(csv)["player_id"].tolist() == ["westje01"]

    newer = page.format(_finals_mvp_row("1969-70", "reedwi01", "Willis Reed", "NYK")
                        + _finals_mvp_row("1968-69", "westje01", "Jerry West", "LAL"))
    _serve(monkeypatch, newer)
    scrape_bbref.scrape_finals_mvp()
    assert len(pd.read_csv(csv)) == 2 and gzip.decompress(cache.read_bytes()).decode() == newer


def test_finals_mvp_contract_one_per_season_without_gaps():
    seasons = list(range(FINALS_MVP_SINCE, paths.LAST_COMPLETE_SEASON + 1))
    full = pd.DataFrame({"season": seasons, "player_id": "x01", "player_name": "X", "team_abbr": "BOS"})
    FINALS_MVP.validate(full)
    with pytest.raises(pa.errors.SchemaError, match="falta algún MVP de las Finales"):
        FINALS_MVP.validate(full.iloc[1:])                                           # un hueco
    with pytest.raises(pa.errors.SchemaError):
        FINALS_MVP.validate(full.assign(season=[*seasons[:-1], seasons[-2]]))        # una temporada repetida
    with pytest.raises(pa.errors.SchemaError):
        FINALS_MVP.validate(full.assign(season=[1968, *seasons[1:]]))               # antes del premio


@pytest.mark.parametrize(("label", "season"), [("1968-69", 1969), ("1999-00", 2000), ("2025-26", 2026)])
def test_season_from_label(label, season):
    assert season_from_label(pd.Series([label])).tolist() == [season]


@pytest.mark.parametrize("label", ["1999-01", "1999", "99-00", "1999-2000", None])
def test_season_from_label_rejects_other_forms(label):
    with pytest.raises(ValueError, match="formato inesperado"):
        season_from_label(pd.Series([label], dtype="object"))


def test_game_minutes_regulation_overtime_and_fallback():
    df = pd.DataFrame({
        "game_id": ["A", "A", "B", "B", "C", "C", "D", "D"],
        "team_minutes": [240, 240, 247, 240, 300, None, 265, 265],   # B: 49,4 min (error); C: 60 (error)
        "player_minutes": [None, None, None, None, 240.2, 239.9, None, None],
    })
    out = resolve_game_minutes(df).tolist()
    assert out[:2] == [48, 48]          # normal
    assert out[2:4] == [48, 48]         # el valor imposible se descarta y manda el otro equipo
    assert out[4:6] == [48, 48]         # respaldo: minutos sumados de los jugadores
    assert out[6:8] == [53, 53]         # una prórroga


def test_starters_only_kept_when_exactly_five():
    df = pd.DataFrame({
        "game_id": ["G"] * 13,
        "franchise_id": [1] * 6 + [2] * 7,
        "starter": [True] * 5 + [False] + [True] * 7,               # equipo 2: 7 "titulares"
    })
    out = validate_starters(df)
    assert out[:6].tolist() == [True] * 5 + [False]
    assert out[6:].isna().all()


def test_played_filter_keeps_zero_minute_steals():
    con = duckdb.connect()
    stats = ["minutes", "pts", "fga", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf", "plus_minus"]
    rows = pd.DataFrame([
        {**dict.fromkeys(stats, 0), "name": "dnp"},
        {**dict.fromkeys(stats, 0), "stl": 1, "name": "robo"},
        {**dict.fromkeys(stats, 0), "blk": 1, "name": "tapón"},
        {**dict.fromkeys(stats, 0), "minutes": 0.4, "name": "segundos"},
        {**dict.fromkeys(stats, 0), "plus_minus": -2, "name": "prosper"},   # 53 s en pista, +/- −2
        {**dict.fromkeys(stats, 0), "plus_minus": 3, "name": "positivo"},
    ])
    con.register("p", rows)
    kept = {r[0] for r in con.execute(f"SELECT name FROM p WHERE {PLAYED_SQL}").fetchall()}
    assert kept == {"robo", "tapón", "segundos", "prosper", "positivo"}


def test_per100_rename_keeps_ratings_separate():
    assert _per100_rename("x3p_per_100_poss") == "fg3_per100"
    assert _per100_rename("fg3_per_poss") == "fg3_per100"


def test_traded_player_keeps_bbref_team_order():
    """Fila total 'TOT' o '3TM' con stint 0 y sus equipos 1..n en el orden de BBRef (Scolari 1951: WSC y luego SYR),
    aunque jugara más partidos en el segundo; un solo equipo: su fila es la total, con stint 1."""
    rows = pd.DataFrame({
        "season": [1951, 1951, 1951, 1951, 2025, 2025, 2025, 2025],
        "player_id": ["scolafr01", "scolafr01", "scolafr01", "solo01", "schrode01", "schrode01", "schrode01",
                      "schrode01"],
        "team": ["TOT", "WSC", "SYR", "BOS", "3TM", "BRK", "GSW", "DET"],
    })
    out = mark_season_totals(rows)
    assert out[["team_abbr", "stint", "is_season_total", "n_teams"]].values.tolist() == [
        ["TOT", 0, True, 2], ["WSC", 1, False, 1], ["SYR", 2, False, 1], ["BOS", 1, True, 1],
        ["TOT", 0, True, 3], ["BRK", 1, False, 1], ["GSW", 2, False, 1], ["DET", 3, False, 1]]


def test_in_file_order_keeps_csv_rows_in_order(tmp_path):
    """La conexión de Bronze desactiva preserve_insertion_order: un CSV leído por bloques en paralelo sale desordenado
    (así se invertían equipos de un traspasado, revisión T-13). in_file_order lo lee en orden y restaura el ajuste."""
    import csv

    from src.common import bronze

    path = tmp_path / "orden.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["seq", "season", "team"])
        writer.writerows([i, 1950 + i % 70, ["TOT", "AAA", "BBB"][i % 3]] for i in range(300_000))
    con = bronze.connect()
    sql = f"SELECT * FROM read_csv({sql_path(path)}, header=true, buffer_size=65536) WHERE season > 0"
    for _ in range(3):
        assert bronze.in_file_order(con, sql)["seq"].tolist() == list(range(300_000))
    assert con.execute("SELECT current_setting('preserve_insertion_order')").fetchone()[0] is False


def test_all_star_team_is_the_one_he_was_playing_for_that_day(monkeypatch, tmp_path):
    """Un traspasado, el de su último partido antes del All-Star, aunque aún no haya debutado con él; sin sus partidos, el
    primero de la temporada si jugó con él más de los que ese equipo llevaba entonces; quien no jugó esa temporada, el último
    que tuvo."""
    monkeypatch.setattr(paths, "SUMITRO", tmp_path)
    monkeypatch.setattr(paths, "EOIN", tmp_path)
    monkeypatch.setattr(paths, "WYATT", tmp_path)
    (tmp_path / "csv").mkdir()
    stars = tmp_path / "All-Star Selections.csv"
    stars.write_text("player,player_id,team,season,lg,replaced\n"
                     "Uno,one01,East,2003,NBA,FALSE\nAntes,before01,West,2003,NBA,TRUE\nDespues,after01,West,2003,NBA,NA\n"
                     "Sin Debutar,hurt01,East,2003,NBA,FALSE\n"
                     "Sin Partidos,nobox01,East,2003,NBA,FALSE\nRetirado,retired01,West,2003,NBA,FALSE\n"
                     "Del Calendario,sched01,Team Shaq,2025,NBA,FALSE\nDe La ABA,aba01,East,1970,ABA,FALSE\n", encoding="utf-8")
    # Wyatt repite el partido con dos nombres de fase
    (tmp_path / "csv" / "game.csv").write_text(
        "season_id,game_date,season_type\n32002,2003-02-09 00:00:00,All Star\n32002,2003-02-09 00:00:00,All-Star\n"
        "22002,2003-03-01 00:00:00,Regular Season\n", encoding="utf-8")
    (tmp_path / "LeagueSchedule24_25.csv").write_text(
        "gameId,gameDateTimeEst,gameLabel\n32400001,2025-02-16 00:00:00+00:00,All-Star Game\n", encoding="utf-8")
    (tmp_path / "Games.csv").write_text(
        "gameId,gameDateTimeEst,gameType\n32500004,2026-02-13 21:00:00,All-Star Game\n", encoding="utf-8")
    stints = [("one01", "AAA", 80, 1, 1), ("before01", "TOT", 80, 0, 2), ("before01", "AAA", 30, 1, 2), ("before01", "BBB", 50, 2, 2),
              ("after01", "TOT", 80, 0, 2), ("after01", "AAA", 52, 1, 2), ("after01", "BBB", 28, 2, 2),
              ("hurt01", "TOT", 60, 0, 2), ("hurt01", "AAA", 40, 1, 2), ("hurt01", "BBB", 20, 2, 2),
              ("nobox01", "TOT", 62, 0, 2), ("nobox01", "AAA", 46, 1, 2), ("nobox01", "BBB", 16, 2, 2)]
    seasons = pd.DataFrame([{"season": 2003, "season_type": "regular", "player_id": p, "team_abbr": t, "g": g, "stint": s,
                             "n_teams": n, "is_season_total": s == 0 or n == 1} for p, t, g, s, n in stints]
                           + [{"season": s, "season_type": "regular", "player_id": "retired01", "team_abbr": t, "g": 9, "stint": 1,
                               "n_teams": 1, "is_season_total": True} for s, t in ((2000, "BBB"), (2001, "CCC"), (2005, "DDD"))]
                           + [{"season": 2025, "season_type": "regular", "player_id": "sched01", "team_abbr": t, "g": 40, "stint": s,
                               "n_teams": 2, "is_season_total": s == 0} for s, t in enumerate(("TOT", "AAA", "BBB"))])
    days = [("before01", "AAA", "2002-12-01"), ("before01", "BBB", "2003-02-08"), ("after01", "AAA", "2003-02-08"),
            ("after01", "BBB", "2003-02-20"), ("hurt01", "AAA", "2003-01-20"), ("hurt01", "BBB", "2003-02-20"), ("sched01", "AAA", "2025-02-01"), ("sched01", "BBB", "2025-02-20")]
    games = pd.DataFrame([{"season": 2025 if p == "sched01" else 2003, "season_type": "regular", "player_id": p, "team_abbr": t,
                           "game_date": pd.Timestamp(d)} for p, t, d in days])
    # lesionado: traspasado antes del All-Star, no debuta hasta después
    absences = pd.DataFrame([{"season": 2003, "season_type": "regular", "player_id": "hurt01", "team_abbr": t,
                              "game_date": pd.Timestamp(d)} for t, d in (("AAA", "2003-01-25"), ("BBB", "2003-02-07"))])
    team_games = pd.DataFrame([{"season": 2003, "season_type": "regular", "team_abbr": "AAA",
                                "game_date": pd.Timestamp("2002-11-01") + pd.Timedelta(days=i)} for i in range(45)])

    def build(team_games):
        con = duckdb.connect()
        for name, table in (("player_seasons", seasons), ("player_games", games), ("team_games", team_games),
                            ("player_game_absences", absences)):
            con.register(f"silver_{name}", table)
        return build_all_star(con)

    out = build(team_games)
    validate("all_star_selections", ALL_STAR, out)
    assert dict(zip(out["player_id"], out["team_abbr"])) == {
        "one01": "AAA", "before01": "BBB", "after01": "AAA", "hurt01": "BBB", "nobox01": "AAA", "retired01": "CCC", "sched01": "AAA"}
    assert out.loc[out["replaced"], "player_id"].tolist() == ["before01"]
    # con 46 partidos o más ya jugados por AAA, no se sabe si seguía en él: para el build
    more = pd.concat([team_games, team_games.tail(1)], ignore_index=True)
    with pytest.raises(ValueError, match="All-Star sin equipo: 2003 nobox01$"):
        build(more)


def test_triple_doubles_need_rebounds():
    """La fuente da 0 triples-dobles también hasta 1950, cuando no se registraban los rebotes: ahí no se sabe."""
    rows = pd.DataFrame({"season": [1949, 2017], "player_id": ["mikange01", "westbru01"], "team_abbr": ["MNL", "OKC"],
                         "is_season_total": True, "n_teams": 1, "stint": 1, "trb": [None, 864], "triple_doubles": [0, 42],
                         **dict.fromkeys(PCT_0_100)})
    out = finalize(rows, "regular")
    assert pd.isna(out["triple_doubles"][0]) and out["triple_doubles"][1] == 42


def test_player_seasons_schema_checks_team_order():
    import pandera

    from src.silver.schemas import PLAYER_SEASONS

    base = {"season": [2025] * 3, "season_type": ["regular"] * 3, "lg": ["NBA"] * 3, "player_id": ["x01"] * 3,
            "team_abbr": ["TOT", "BRK", "GSW"], "is_season_total": [True, False, False], "n_teams": [2, 1, 1]}
    ok = pd.DataFrame({**base, "stint": [0, 1, 2]}).astype({"stint": "int64", "n_teams": "int64"})
    for column in ("g", "pts", "triple_doubles"):
        ok[column] = pd.array([None] * 3, dtype="Int64")
    for column in ("mp", "fg_pct", "fg3_pct", "ft_pct", "ts_pct", "usg_pct", "trb_pct", "ast_pct"):
        ok[column] = float("nan")
    PLAYER_SEASONS.validate(ok)
    for stints in ([0, 1, 3], [0, 1, 1], [1, 1, 2]):  # hueco, repetido y TOT sin 0
        with pytest.raises(pandera.errors.SchemaError):
            PLAYER_SEASONS.validate(ok.assign(stint=stints))


def test_round_robin_games_form_their_own_series():
    """1954: SYR y BOS se cruzan en la liguilla y en la final de conferencia; no deben fusionarse."""
    games = pd.DataFrame([
        {**_game(1954, 1, 1, 2, True), "stage": "round_robin"},
        {**_game(1954, 2, 2, 1, False), "stage": "round_robin"},
        {**_game(1954, 3, 3, 4, True), "stage": "round_robin"},
        {**_game(1954, 10, 1, 2, True), "stage": "knockout"},
        {**_game(1954, 11, 2, 1, False), "stage": "knockout"},
        {**_game(1954, 20, 1, 3, True), "stage": "knockout"},
    ])
    s = series_from_games(games)
    assert (s["stage"] == "round_robin").sum() == 2
    knockout = s[s["stage"] == "knockout"].set_index("round_name")
    assert knockout.loc["Conference Finals", "series_result"] == "2-0"
    assert knockout.loc["Finals", "round_num"] == 3 and (s["depth_from_finals"] == 0).sum() == 1
    assert stage_from_game_id("0045300911") == "round_robin" and stage_from_game_id("0045300321") == "knockout"


def test_sql_path_escapes_quotes():
    assert sql_path(Path("C:/O'Neal/data.csv")) == "'C:/O''Neal/data.csv'"
    assert duckdb.connect().execute(f"SELECT {sql_path(Path('C:/O' + chr(39) + 'Neal'))}").fetchone()[0] == "C:/O'Neal"


def test_possessions_formula_symmetric():
    row = {"fga": 88, "fta": 22, "orb": 10, "fg": 40, "tov": 14, "drb": 34,
           "opp_fga": 85, "opp_fta": 20, "opp_orb": 9, "opp_fg": 38, "opp_tov": 13, "opp_drb": 33}
    poss = _possessions(pd.DataFrame([row])).item()
    assert 90 < poss < 105
    swapped = {**{k.replace("opp_", "TMP_"): v for k, v in row.items() if k.startswith("opp_")},
               **{f"opp_{k}": v for k, v in row.items() if not k.startswith("opp_")}}
    swapped = {k.replace("TMP_", ""): v for k, v in swapped.items()}
    assert _possessions(pd.DataFrame([swapped])).item() == pytest.approx(poss)

def test_per_game_columns_divide_by_games():
    """Los promedios por partido son total / g; NULL si g = 0 o si el total no se registraba."""
    from src.gold.build import OBT_PLAYER_SEASON, PER_GAME_STATS, _per_game

    for stat in PER_GAME_STATS:
        assert f" AS {stat}_per_g" in OBT_PLAYER_SEASON and f" AS po_{stat}_per_g" in OBT_PLAYER_SEASON
    for col in ("po_gs", "po_trb", "po_ast", "po_stl", "po_blk", "po_tov", "po_pf", "po_fg_pct", "po_ft_pct"):
        assert f" AS {col}," in OBT_PLAYER_SEASON or f" AS {col}\n" in OBT_PLAYER_SEASON
    con = duckdb.connect()
    con.execute("""CREATE TABLE t AS SELECT * FROM (VALUES
        (10, 250, 70, 60, 12, 5, 30, 25, 400, 800, 20, 60, 150, 180, 40, 30),
        (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        (4, 40, NULL, NULL, NULL, NULL, NULL, NULL, 16, 40, NULL, NULL, 8, 10, NULL, NULL))
        AS v(g, pts, trb, ast, stl, blk, tov, pf, fg, fga, fg3, fg3a, ft, fta, orb, drb)""")
    rows = con.execute(f"SELECT pts_per_g, trb_per_g, stl_per_g FROM (SELECT {_per_game('t')} FROM t)").fetchall()
    assert rows[0] == (25.0, 7.0, 1.2)
    assert rows[1] == (None, None, None)
    assert rows[2] == (10.0, None, None)


# --- desempates oficiales de la NBA en la clasificación de conferencia ------------------------------------------------

def _tiebreak_season(teams: list[tuple], games: list[tuple[str, str, int, int]], postseason: set[str] | None = None):
    """teams: (equipo, división, puesto en la división, w, l[, conferencia]), en la East si no se dice otra; games:
    (local, visitante, puntos del local, puntos del visitante) de temporada regular."""
    from src.silver.standings import season_games

    df = pd.DataFrame([t if len(t) == 6 else (*t, "East") for t in teams],
                      columns=["team_abbr", "division", "division_rank", "w", "l", "conference"])
    rows = []
    for home, away, hp, ap in games:
        rows += [(home, away, hp > ap, hp, ap), (away, home, ap > hp, ap, hp)]
    played = pd.DataFrame(rows, columns=["team_abbr", "opp_team_abbr", "win", "pts", "opp_pts"])
    return df, season_games(df, played, postseason or set())


def _ranks(df, s, conference: str = "East") -> dict[str, int]:
    from src.silver.standings import tiebreak_rank

    df = df[df["conference"] == conference]
    return dict(zip(df["team_abbr"], tiebreak_rank(df, s), strict=True))


def test_two_team_tie_head_to_head_then_division_winner():
    # AAA y BBB, 41-41: AAA ganó 2 de 3 a BBB
    df, s = _tiebreak_season([("AAA", "Atl", 2, 41, 41), ("BBB", "Atl", 3, 41, 41), ("CCC", "Atl", 1, 50, 32)],
                             [("AAA", "BBB", 100, 90), ("BBB", "AAA", 95, 90), ("AAA", "BBB", 101, 99)])
    assert _ranks(df, s) == {"CCC": 1, "AAA": 2, "BBB": 3}
    # 1-1 entre ellos: pasa delante el campeón de división, aunque sean de divisiones distintas
    df, s = _tiebreak_season([("AAA", "Atl", 2, 41, 41), ("BBB", "Cen", 1, 41, 41)],
                             [("AAA", "BBB", 100, 90), ("BBB", "AAA", 95, 90)])
    assert _ranks(df, s) == {"BBB": 1, "AAA": 2}


def test_two_team_tie_without_head_to_head_goes_to_the_next_criterion():
    # AAA y BBB no se enfrentaron: los enfrentamientos directos no separan y se pasa al siguiente criterio. Misma
    # división y ninguno campeón: decide la división (AAA ganó a CCC; BBB perdió), aunque BBB tenga mejor diferencia
    teams = [("CCC", "Atl", 1, 50, 32), ("AAA", "Atl", 2, 41, 41), ("BBB", "Atl", 3, 41, 41), ("DDD", "Cen", 1, 30, 52)]
    games = [("AAA", "CCC", 91, 90), ("CCC", "BBB", 90, 89), ("BBB", "DDD", 130, 90)]
    df, s = _tiebreak_season(teams, games)
    assert _ranks(df, s) == {"CCC": 1, "AAA": 2, "BBB": 3, "DDD": 4}


def test_two_team_tie_record_against_the_other_conference():
    # AAA y BBB: 1-1 entre ellos, de divisiones distintas, ninguno campeón y con el mismo balance en la conferencia y
    # contra sus equipos con plaza. Decide el balance contra los equipos con plaza de la otra conferencia (WWW: AAA le
    # ganó, BBB perdió), antes que la diferencia de puntos (mejor la de BBB)
    teams = [("AAA", "Atl", 2, 41, 41), ("BBB", "Cen", 2, 41, 41), ("WWW", "Pac", 1, 50, 32, "West")]
    games = [("BBB", "AAA", 130, 90), ("AAA", "BBB", 91, 90), ("AAA", "WWW", 91, 90), ("WWW", "BBB", 91, 90)]
    df, s = _tiebreak_season(teams, games, postseason={"AAA", "BBB", "WWW"})
    assert _ranks(df, s) == {"AAA": 1, "BBB": 2}


def test_three_team_tie_skips_the_other_conference():
    # con más de dos equipos no se mira el balance contra la otra conferencia (AAA ganó a WWW; BBB y CCC perdieron):
    # sin más datos, decide la diferencia de puntos (BBB +39, CCC +19, AAA +1)
    teams = [("AAA", "Atl", 2, 40, 42), ("BBB", "Cen", 2, 40, 42), ("CCC", "Sou", 2, 40, 42),
             ("WWW", "Pac", 1, 50, 32, "West"), ("XXX", "Pac", 2, 30, 52, "West")]
    games = [("AAA", "WWW", 91, 90), ("WWW", "BBB", 91, 90), ("BBB", "XXX", 130, 90), ("WWW", "CCC", 91, 90),
             ("CCC", "XXX", 110, 90)]
    df, s = _tiebreak_season(teams, games, postseason={"WWW"})
    assert _ranks(df, s) == {"BBB": 1, "CCC": 2, "AAA": 3}


def test_two_team_tie_division_record():
    # misma división, 1-1 entre ellos y ninguno campeón: AAA tiene mejor balance contra la división (gana a CCC)
    teams = [("CCC", "Atl", 1, 60, 22), ("AAA", "Atl", 2, 41, 41), ("BBB", "Atl", 3, 41, 41)]
    games = [("AAA", "BBB", 100, 90), ("BBB", "AAA", 95, 90), ("AAA", "CCC", 100, 90), ("CCC", "BBB", 100, 90)]
    df, s = _tiebreak_season(teams, games)
    assert _ranks(df, s) == {"CCC": 1, "AAA": 2, "BBB": 3}


def test_three_team_tie_division_winner_goes_first():
    # AAA, BBB y CCC, 45-37. CCC es campeón de división: primero, aunque perdiera sus tres partidos contra AAA. AAA
    # y BBB siguen con las reglas de dos equipos: enfrentamientos directos (BBB 2-0)
    teams = [("AAA", "Atl", 2, 45, 37), ("BBB", "Cen", 2, 45, 37), ("CCC", "Cen", 1, 45, 37)]
    games = [("BBB", "AAA", 100, 90), ("AAA", "BBB", 90, 100)] + [("AAA", "CCC", 100, 90)] * 3
    df, s = _tiebreak_season(teams, games)
    assert _ranks(df, s) == {"CCC": 1, "BBB": 2, "AAA": 3}


def test_three_team_tie_restarts_after_a_partial_break():
    # AAA, BBB y CCC, 40-42, ninguno campeón y cada uno de una división. Entre los tres: AAA 3-1 (2-0 a BBB, 1-1 con
    # CCC), BBB 1-2 y CCC 1-2. AAA, primero; BBB y CCC vuelven a empezar con las reglas de dos equipos: BBB ganó a CCC.
    # Sin volver a empezar, el siguiente criterio (conferencia) daría CCC, que ganó 2-0 a DDD
    teams = [("AAA", "Atl", 2, 40, 42), ("BBB", "Cen", 2, 40, 42), ("CCC", "Sou", 2, 40, 42), ("DDD", "Atl", 3, 30, 52)]
    games = [("AAA", "BBB", 100, 90), ("BBB", "AAA", 90, 100), ("AAA", "CCC", 100, 90), ("CCC", "AAA", 100, 90),
             ("BBB", "CCC", 100, 90), ("CCC", "DDD", 100, 90), ("DDD", "CCC", 90, 100)]
    df, s = _tiebreak_season(teams, games)
    assert _ranks(df, s) == {"AAA": 1, "BBB": 2, "CCC": 3, "DDD": 4}


def test_two_team_tie_conference_record():
    # 1-1 entre ellos, ninguno campeón y de divisiones distintas: decide la conferencia (AAA ganó a CCC; BBB perdió),
    # aunque BBB tenga mejor diferencia de puntos
    teams = [("CCC", "Sou", 1, 50, 32), ("AAA", "Atl", 2, 41, 41), ("BBB", "Cen", 2, 41, 41)]
    games = [("BBB", "AAA", 130, 90), ("AAA", "BBB", 91, 90), ("AAA", "CCC", 100, 99), ("CCC", "BBB", 100, 99)]
    df, s = _tiebreak_season(teams, games)
    assert _ranks(df, s) == {"CCC": 1, "AAA": 2, "BBB": 3}


def test_two_team_tie_record_against_postseason_teams():
    # QQQ fue el último clasificado (35-47). RRR, con su mismo balance, cuenta como equipo con plaza; TTT, con mejor
    # balance pero sin clasificarse (como en las épocas de clasificación por división), no; SSS tampoco
    teams = [("PPP", "Sou", 1, 50, 32), ("TTT", "Sou", 2, 45, 37), ("AAA", "Atl", 2, 41, 41), ("BBB", "Cen", 2, 41, 41),
             ("QQQ", "Sou", 3, 35, 47), ("RRR", "Sou", 4, 35, 47), ("SSS", "Sou", 5, 20, 62)]
    # AAA y BBB: 1-1 entre ellos y 2-2 en la conferencia. AAA ganó a RRR (con plaza) y perdió con SSS (sin plaza); BBB,
    # al revés. BBB tiene mejor diferencia de puntos, pero antes decide el balance contra los equipos con plaza
    games = [("BBB", "AAA", 130, 90), ("AAA", "BBB", 91, 90), ("AAA", "RRR", 91, 90), ("SSS", "AAA", 91, 90),
             ("RRR", "BBB", 91, 90), ("BBB", "SSS", 91, 90)]
    df, s = _tiebreak_season(teams, games, postseason={"PPP", "AAA", "BBB", "QQQ"})
    assert s.eligible == {"PPP", "AAA", "BBB", "QQQ", "RRR"}
    ranks = _ranks(df, s)
    assert (ranks["AAA"], ranks["BBB"]) == (3, 4)


def test_three_team_tie_head_to_head_among_the_tied():
    # ninguno campeón de división: entre los tres, AAA 4-1, BBB 3-3, CCC 1-4
    teams = [("AAA", "Atl", 2, 40, 42), ("BBB", "Cen", 2, 40, 42), ("CCC", "Sou", 2, 40, 42)]
    games = [("AAA", "BBB", 100, 90), ("AAA", "CCC", 100, 90), ("AAA", "BBB", 100, 90), ("BBB", "AAA", 100, 90),
             ("BBB", "CCC", 100, 90), ("CCC", "BBB", 100, 90), ("CCC", "AAA", 90, 100), ("BBB", "CCC", 100, 90)]
    df, s = _tiebreak_season(teams, games)
    assert _ranks(df, s) == {"AAA": 1, "BBB": 2, "CCC": 3}


def test_tie_without_any_criterion_stays_shared():
    # no se enfrentaron ni jugaron contra nadie: la NBA lo sortearía, aquí comparten puesto (1, 1, 3)
    df, s = _tiebreak_season([("AAA", "Atl", 2, 1, 0), ("BBB", "Cen", 2, 1, 0), ("CCC", "Sou", 2, 0, 1)], [])
    assert _ranks(df, s) == {"AAA": 1, "BBB": 1, "CCC": 3}


def test_net_points_as_last_criterion():
    # 1-1 entre ellos, ninguno campeón, distintas divisiones y mismo balance en todo: decide la diferencia de puntos
    df, s = _tiebreak_season([("AAA", "Atl", 2, 1, 1), ("BBB", "Cen", 2, 1, 1)],
                             [("AAA", "BBB", 120, 90), ("BBB", "AAA", 95, 90)])
    assert _ranks(df, s) == {"AAA": 1, "BBB": 2}
