"""Correcciones de las líneas de jugador de los box scores antiguos (src/silver/box_scores.py), con datos sintéticos."""
from __future__ import annotations

import pandas as pd
import pytest

from src.silver import box_scores
from src.silver.games import clean_impossible, null_unrecorded_team_zeros

STATS = ["pts", "fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "tov", "pf"]
HOME, AWAY = 1, 2


def _line(player, pts, fg, ft, *, game="g1", team=HOME, minutes=30.0, season=1980, **stats):
    home = team == HOME
    return {"game_id": game, "season": season, "season_type": "regular", "player_id": player,
            "nba_person_id": sum(map(ord, player)), "player_name": player.title(), "franchise_id": team,
            "opp_franchise_id": AWAY if home else HOME, "team_abbr": "AAA" if home else "BBB", "is_home": home,
            "win": home, "minutes": minutes, **dict.fromkeys(STATS, 1), "pts": pts, "fg": fg, "ft": ft, **stats}


def _games(home_pts=50, away_pts=10, game="g1"):
    return pd.DataFrame([{"game_id": game, "home_franchise_id": HOME, "away_franchise_id": AWAY,
                          "home_pts": home_pts, "away_pts": away_pts}])


def _season(rows, season=1980):
    """Totales oficiales: jugador, partidos, puntos, canastas y tiros libres con el equipo local."""
    return pd.DataFrame([{"player_id": p, "season": season, "season_type": "regular", "team_abbr": "AAA", "g": g,
                          "pts": pts, "fg": fg, "ft": ft} for p, g, pts, fg, ft in rows])


def _corrections(*rows):
    return pd.DataFrame([(*r, "motivo") for r in rows], columns=["game_id", "player_id", "fix", "value", "reason"])


def test_copied_line_is_dropped():
    # Magic y Clay Johnson, 0028200159: los dos con 32 puntos y el equipo, con 32 de más
    lines = pd.DataFrame([_line("magic", 32, 12, 8), _line("clay", 32, 12, 8, minutes=0.0, trb=0), _line("otro", 18, 9, 0),
                          _line("rival", 10, 5, 0, team=AWAY)])
    season = _season([("magic", 1, 32, 12, 8), ("clay", 0, 0, 0, 0), ("otro", 1, 18, 9, 0)])
    out = box_scores.drop_copied_lines(lines, _games(), season)
    assert out["player_id"].tolist() == ["magic", "otro", "rival"] and out.index.tolist() == [0, 1, 2]


@pytest.mark.parametrize(("home_pts", "clay"), [
    (82, ("clay", 0, 0, 0, 0)),    # el equipo suma lo que el marcador
    (51, ("clay", 0, 0, 0, 0)),    # le sobran 31 puntos, no 32
    (50, ("clay", 1, 32, 12, 8)),  # a él no le sobra nada en sus totales
    (50, ("clay", 0, 32, 11, 10)),  # ni las canastas
])
def test_line_stays_unless_both_accounts_agree(home_pts, clay):
    lines = pd.DataFrame([_line("magic", 32, 12, 8), _line("clay", 32, 12, 8, minutes=0.0, trb=0), _line("otro", 18, 9, 0)])
    season = _season([("magic", 1, 32, 12, 8), clay, ("otro", 1, 18, 9, 0)])
    assert len(box_scores.drop_copied_lines(lines, _games(home_pts), season)) == 3


def test_line_with_minutes_needs_a_surplus_game():
    # Meschery, 0026300102: jugó 23 minutos; los puntos le sobran por otra fecha y no le sobra ningún partido
    lines = pd.DataFrame([_line("meschery", 2, 1, 0, trb=3), _line("naulls", 2, 1, 0), _line("otro", 48, 20, 8)])
    season = [("naulls", 1, 2, 1, 0), ("otro", 1, 48, 20, 8)]
    assert len(box_scores.drop_copied_lines(lines, _games(), _season([("meschery", 1, 0, 0, 0), *season]))) == 3
    assert len(box_scores.drop_copied_lines(lines, _games(), _season([("meschery", 0, 0, 0, 0), *season]))) == 2


@pytest.mark.parametrize(("mate_ft", "official", "left"), [
    (2, [("jackson", 1, 0, 0, 0)], 2),   # sin minutos, sin rebotes y con la misma línea que un compañero: copiada
    (3, [("jackson", 1, 0, 0, 0)], 3),   # sin nadie de quien copiarla, pudo jugar (Greg Jackson, 0027400624)
    (3, [("jackson", 0, 0, 0, 0)], 2),   # salvo que además le sobre el partido
    (3, [], 2),                          # o que ni siquiera esté en los totales oficiales (Radovich, 0026000061)
])
def test_line_without_surplus_game_needs_a_mate_to_copy(mate_ft, official, left):
    lines = pd.DataFrame([_line("jackson", 8, 3, 2, minutes=0.0, trb=0), _line("perry", 8, 3, mate_ft), _line("otro", 42, 20, 2)])
    season = _season([("perry", 1, 8, 3, mate_ft), ("otro", 1, 42, 20, 2), *official])
    out = box_scores.drop_copied_lines(lines, _games(), season)
    assert len(out) == left and {"perry", "otro"} <= set(out["player_id"])


@pytest.mark.parametrize(("a", "b", "dropped"), [
    ({"minutes": 20.0}, {"minutes": None, "trb": 5}, "b"),     # primero, el que no tiene minutos
    ({"trb": 5}, {"trb": 0}, "b"),                             # después, el que no tiene rebotes
    ({}, {}, "a"),                                             # y si no, a quien le sobran más puntos
])
def test_which_of_two_copied_lines_is_dropped(a, b, dropped):
    lines = pd.DataFrame([_line("a", 20, 10, 0, **a), _line("b", 20, 10, 0, **b), _line("otro", 30, 15, 0)])
    season = _season([("a", 0, -9, 0, 0), ("b", 0, 0, 0, 0), ("otro", 1, 30, 15, 0)])
    out = box_scores.drop_copied_lines(lines, _games(), season)
    assert {"a", "b"} - set(out["player_id"]) == {dropped}


@pytest.mark.parametrize(("season", "kept"), [(1996, 1), (1997, 2)])
def test_nothing_is_dropped_since_there_is_play_by_play(season, kept):
    lines = pd.DataFrame([_line("a", 20, 10, 0, season=season, minutes=0.0, trb=0), _line("b", 50, 20, 10, season=season)])
    official = _season([("a", 0, 0, 0, 0), ("b", 1, 50, 20, 10)], season=season)
    assert len(box_scores.drop_copied_lines(lines, _games(), official)) == kept


def test_corrections_change_player_side_and_marks():
    lines = pd.DataFrame([
        _line("edgar", 12, 6, 0), _line("ozell", 4, 2, 0, game="g2"),   # en g1 jugó Ozell, no Edgar
        _line("naulls", 9, 4, 1, team=AWAY), _line("copia", 7, 3, 1), _line("hill", 6, 2, 2, fga=50), _line("hill", 8, 4, 0, game="g2"),
        _line("andy", 0, 0, 0),
    ])
    persons = pd.DataFrame({"player_id": ["ozell"], "nba_person_id": lines.loc[1, ["nba_person_id"]].astype(int).tolist()})
    out = box_scores.apply_corrections(lines, _corrections(
        ("g1", "edgar", "player", "ozell"), ("g1", "naulls", "team", "AAA"), ("g1", "copia", "drop", ""),
        ("g1", "hill", "null", "fga stl"), ("g2", "*", "null", "pf"), ("g9", "nadie", "drop", ""),
        ("g1", "andy", "set", "minutes=4 pts=18 fg=8 ft=2"), ("g1", "ozell", "set", "trb=0")), persons)
    ozell = out[out["player_id"] == "ozell"]
    assert ozell["pts"].tolist() == [12, 4] and ozell["player_name"].unique().tolist() == ["Ozell"]
    assert ozell["trb"].tolist() == [0, 1]   # `set` va después de cambiar de dueño
    assert out.loc[out["player_id"] == "andy", ["minutes", "pts", "fg", "ft", "trb"]].to_numpy().tolist() == [[4, 18, 8, 2, 1]]
    assert ozell["nba_person_id"].nunique() == 1 and not out["player_id"].isin(["edgar", "copia"]).any()
    naulls = out[out["player_id"] == "naulls"].iloc[0]
    assert naulls[["franchise_id", "opp_franchise_id", "team_abbr", "is_home", "win"]].tolist() == [HOME, AWAY, "AAA", True, True]
    hill = out[out["player_id"] == "hill"]
    assert hill["fga"].isna().tolist() == [True, False] and hill["stl"].isna().tolist() == [True, False]
    assert out.groupby("game_id")["pf"].count().to_dict() == {"g1": 4, "g2": 0}
    assert lines["fga"].notna().all() and len(out) == len(lines) - 1
    with pytest.raises(ValueError, match="player_xref.*desconocido"):
        box_scores.apply_corrections(lines, _corrections(("g1", "edgar", "player", "desconocido")), persons)


def test_team_correction_moves_a_line_once_and_only_to_the_rival():
    lines = pd.DataFrame([_line("bellamy", 20, 8, 4), _line("naulls", 9, 4, 1, team=AWAY)])
    fix = _corrections(("g1", "naulls", "team", "AAA"))
    out = box_scores.apply_corrections(lines, fix, None)
    assert out.loc[1, ["franchise_id", "team_abbr", "is_home", "win"]].tolist() == [HOME, "AAA", True, True]
    pd.testing.assert_frame_equal(box_scores.apply_corrections(out, fix, None), out)   # la fuente ya lo trae bien
    for wrong in (_corrections(("g1", "naulls", "team", "CCC")), _corrections(("g1", "naulls", "team", "AAA"), ("g1", "bellamy", "team", "CCC"))):
        with pytest.raises(ValueError, match="el rival"):
            box_scores.apply_corrections(lines, wrong, None)


def test_corrections_file_is_sound(tmp_path, monkeypatch):
    df = box_scores.load_corrections()
    assert len(df) == 198 and df["reason"].ne("").all() and df["game_id"].str.fullmatch(r"00[24]\d{7}").all()
    nulls = df[df["fix"] == "null"]
    assert set(" ".join(nulls["value"]).split()) <= set(STATS)
    assert df.loc[df["fix"] == "set", "value"].str.fullmatch(rf"(({'|'.join(['minutes', *STATS])})(=\d+)? ?)+").all()
    assert df.loc[df["fix"] == "team", "value"].str.fullmatch("[A-Z]{3}").all()
    monkeypatch.setattr(box_scores.paths, "REFERENCE_DIR", tmp_path)
    for bad, error in ((["g1,a,quitar,,x"], "arreglo desconocido"), (["g1,a,drop,,x", "g1,a,null,pf,x"], "dos para el mismo"),
                       (["g1,*,drop,,x"], "solo va con"), (["g1,a,null,,x"], "falta solo en"), (["g1,a,drop,pf,x"], "falta solo en")):
        (tmp_path / box_scores.CORRECTIONS_CSV).write_text("\n".join(["game_id,player_id,fix,value,reason", *bad]), encoding="utf-8")
        with pytest.raises(ValueError, match=error):
            box_scores.load_corrections()


def test_whole_team_zero_is_unrecorded_before_1984():
    def team(season, game, stl, blk, **kw):
        return [_line(p, 10, 5, 0, season=season, game=game, stl=s, blk=b, **kw) for p, s, b in zip("ab", stl, blk, strict=True)]

    lines = pd.DataFrame([*team(1983, "g1", [0, 0], [0, 0]), *team(1983, "g2", [2, 0], [1, 0]),
                          *team(1984, "g3", [0, 0], [0, 0]), *team(1980, "g4", [1, 1], [1, 1], trb=0, orb=0, drb=0)])
    official = pd.DataFrame({"season": [1983, 1984], "season_type": "regular", "team_abbr": "AAA",
                             **{c: [pd.NA, pd.NA] for c in box_scores.UNRECORDED_IF_WHOLE_TEAM_ZERO}, "stl": [5, 5], "blk": [1, 9]})
    players = _official_box([("a", 1983, 5), ("b", 1983, 1)])
    out = box_scores.null_unrecorded_zeros(lines, official, players).set_index("game_id")
    assert out.loc["g1", "stl"].isna().all()            # faltan 3 robos en la temporada: ese 0 no se apuntó
    assert out.loc["g1", "blk"].tolist() == [0, 0]      # los tapones suman justo el total: el 0 es real
    assert out.loc["g2", "stl"].tolist() == [2, 0]      # un compañero tiene alguno: el 0 suelto se conserva
    assert out.loc["g3", "stl"].tolist() == [0, 0]      # desde 1984 los hay de verdad
    assert out.loc["g4", ["trb", "orb", "drb"]].isna().all(axis=None) and out.loc["g4", "ast"].tolist() == [1, 1]
    # si suman más que el total oficial tampoco falta nada (MIL 1983: 534 tapones frente a 532)
    more = box_scores.null_unrecorded_zeros(lines, official.assign(stl=[1, 1]), players).set_index("game_id")
    assert more.loc["g1", "stl"].tolist() == [0, 0]
    # y a quien ya suma su total oficial no le falta ninguno: su 0 es real (Tiny Archibald, playoffs de 1981)
    own = box_scores.null_unrecorded_zeros(lines, official, _official_box([("a", 1983, 5), ("b", 1983, 0)])).set_index("game_id")
    assert own.loc["g1", "stl"].isna().tolist() == [True, False]
    # si le sobran, otro error puede tapar lo que falta (Richie Guerin, 1960: 247 faltas de 242): no se sabe
    over = box_scores.null_unrecorded_zeros(lines, official, _official_box([("a", 1983, 1), ("b", 1983, 0)])).set_index("game_id")
    assert over.loc["g1", "stl"].isna().tolist() == [True, False]


def _official_box(rows):
    """Totales oficiales de robos con el equipo local; el resto de columnas, sin dato."""
    return pd.DataFrame([{**dict.fromkeys(["mp", "fg", "fg3", "ft", *box_scores.INCOMPLETE_LINE_ZEROS], pd.NA), "player_id": p, "season": s,
                          "season_type": "regular", "team_abbr": "AAA", "stl": stl} for p, s, stl in rows])


def test_zeros_of_an_incomplete_line_are_not_trusted():
    """Eddie Johnson, 1985: sin minutos y con 0 robos en 80 partidos, y 83 robos en sus totales oficiales."""
    mates = [_line(p, 10, 5, 0, season=1985, stl=0) for p in "abcde"]
    lines = pd.DataFrame([*mates, _line("eddie", 35, 17, 1, season=1985, minutes=None, stl=0, trb=0, orb=0, drb=0, pf=0, fg3a=0),
                          *[_line(p, 10, 5, 0, season=1985, team=AWAY) for p in "wxyz"],   # cuatro con minutos no bastan
                          _line("solo", 9, 4, 1, season=1985, minutes=None, stl=0, team=AWAY)])
    official = _official_box([("eddie", 1985, 83), ("a", 1985, 9), ("solo", 1985, 9)]).assign(trb=[400, 1, 1], pf=[0, 1, 1])
    teams = pd.DataFrame({"game_id": ["g1"], "franchise_id": [HOME], **dict.fromkeys(box_scores.INCOMPLETE_LINE_ZEROS, 0)})
    out = box_scores.null_zeros_in_incomplete_lines(lines, official, teams).set_index("player_id")
    assert out.loc["eddie", ["stl", "trb", "orb", "drb", "fg3a"]].isna().all() and out.loc["eddie", ["pts", "ast"]].tolist() == [35, 1]
    assert out.loc["eddie", "pf"] == 0                            # no le falta ninguna falta
    assert out.loc["a", "stl"] == 0 and out.loc["solo", "stl"] == 0   # con minutos, o en un equipo que no los tiene
    full = box_scores.null_zeros_in_incomplete_lines(lines, official, teams.assign(trb=5, stl=5)).set_index("player_id")
    assert full.loc["eddie", "trb"] == 0 and pd.isna(full.loc["eddie", "stl"])   # sus compañeros suman ya los 5 rebotes
    # triples intentados: si no falló ningún tiro ni anotó ninguno, no intentó ninguno (Charles Jones, 3 de 3 en 0028400099)
    for fg3, kept in ((0, True), (1, False)):
        shots = box_scores.null_zeros_in_incomplete_lines(lines.assign(fga=lines["fg"], fg3=fg3), official, teams)
        assert pd.notna(shots.set_index("player_id").loc["eddie", "fg3a"]) == kept
    # y si el único que intentó es el que anotó, en un partido sin sus intentos, en los demás no hubo (George Johnson, 1985)
    made = pd.concat([lines.assign(fg3=0), pd.DataFrame([_line("eddie", 3, 1, 0, game="g2", season=1985, fg3=1, fg3a=pd.NA)])], ignore_index=True)
    for scored, attempts, kept in ((1, 1, True), (1, 2, False), (0, 1, False)):   # si le sobran triples, no demuestra nada
        one = box_scores.null_zeros_in_incomplete_lines(made, official.assign(fg3=scored, fg3a=attempts), teams)
        assert pd.notna(one.loc[(one["player_id"] == "eddie") & (one["game_id"] == "g1"), "fg3a"].item()) == kept
    before = box_scores.null_zeros_in_incomplete_lines(lines.assign(season=1979), official.assign(season=1979), teams)
    assert before.set_index("player_id").loc["eddie", "fg3a"] == 0               # no había línea de tres
    old = box_scores.null_zeros_in_incomplete_lines(lines.assign(season=1997), official.assign(season=1997), teams)
    assert old.set_index("player_id").loc["eddie", "stl"] == 0


def test_minutes_are_recovered_only_if_the_season_adds_up():
    """George Johnson, 1985: a su equipo le faltan justo los minutos que a él le faltan en la temporada."""
    def game(name, *mine, mates=5, each=44.0, season=1985):
        return [_line(f"m{i}", 0, 0, 0, game=name, season=season, minutes=each) for i in range(mates)] + [
            _line(p, 0, 0, 0, game=name, season=season, minutes=m) for p, m in mine]

    lines = pd.DataFrame([*game("g1", ("george", None)), *game("g2", ("george", 7.0)), *game("g3", ("george", None), each=48.0),
                          *game("g4", ("eddie", None)), *game("g5", ("ana", None), ("bea", None)),
                          *game("g6", ("cora", None), ("dina", None), each=53.0), *game("g7", ("eva", None)),
                          *game("g8", ("eva", None), ("bea", None)), *game("g9", ("fina", None)), *game("g10", ("gala", None), each=36.0),
                          ]).astype({"minutes": float})
    team = pd.Series({**dict.fromkeys(["g1", "g2", "g3", "g4", "g5", "g7", "g8", "g10"], 240.0), "g6": 265.0, "g9": 247.0})
    official = _official_box([(p, 1985, 0) for p in ("george", "eddie", "ana", "bea", "cora", "dina", "eva", "fina", "gala")]).assign(
        mp=[27, 21, 20, 10, 0, 3, 20, 27, 60])
    out = box_scores.recover_minutes(lines, team, official)
    got = {(g, p): m for g, p, m in zip(lines["game_id"], lines["player_id"], out, strict=True) if not p.startswith("m")}
    assert got["g1", "george"] == 20 and got["g3", "george"] == 0 and got["g2", "george"] == 7   # 20 + 7 + 0 = 27
    assert pd.isna(got["g4", "eddie"])                                                            # 20, y son 21
    assert pd.isna(got["g5", "ana"]) and pd.isna(got["g5", "bea"])                                # ¿de quién son los 20?
    assert got["g6", "cora"] == 0 and pd.isna(got["g6", "dina"])                                  # el equipo ya los suma
    assert pd.isna(got["g7", "eva"]) and pd.isna(got["g8", "eva"])     # suma sus 20, pero no se sabe cuánto jugó en g8
    assert pd.isna(got["g9", "fina"]) and pd.isna(got["g10", "gala"])  # 247 minutos de equipo; 60 en un partido de 48
    unknown = official.assign(mp=pd.array([pd.NA] * len(official), dtype="Float64"))   # sin total oficial, nada
    assert box_scores.recover_minutes(lines, team, unknown).equals(lines["minutes"])
    assert box_scores.recover_minutes(lines, team.drop("g1"), official)[lines["player_id"] == "george"].isna().any()
    assert box_scores.recover_minutes(lines.assign(season=1997), team, official.assign(season=1997)).equals(lines["minutes"])


def test_points_that_no_shots_explain_leave_the_shots_unknown():
    """Michael Adams, 0028700330: 1 punto, 0 canastas, 0 tiros libres y un triple imposible."""
    lines = pd.DataFrame([_line("adams", 1, 0, 0, fga=4, fg3=1, fg3a=3), _line("bien", 7, 2, 2, fga=4, fg3=pd.NA, fg3a=pd.NA),
                          _line("corto", 3, 2, 0, fga=4, fg3=pd.NA, fg3a=pd.NA)])
    out = clean_impossible(lines.assign(fta=5))
    assert out["fg"].isna().tolist() == out["ft"].isna().tolist() == [True, False, True] and out["pts"].tolist() == [1, 7, 3]


def test_unrecorded_player_minutes_become_null():
    """Un equipo con 0 minutos en todos sus jugadores no registró minutos (Baylor 1960, 64 puntos), ni un 0 suelto antes de
    1997; después es un redondeo legítimo (Prosper, 53 s)."""
    df = pd.DataFrame({"game_id": ["g1"] * 4 + ["g2"] * 2 + ["g3"] * 2, "franchise_id": [1, 1, 2, 2, 1, 1, 1, 1],
                       "season": [1960] * 4 + [2024] * 2 + [1996] * 2,
                       "minutes": [0.0, 0.0, 0.0, None, 30.0, 0.0, 30.0, 0.0]})
    out = box_scores.null_unrecorded_minutes(df)
    assert out[:4].isna().all() and out[4:7].tolist() == [30.0, 0.0, 30.0] and pd.isna(out[7])


def test_impossible_fouls_become_null():
    out = box_scores.null_impossible_fouls(pd.DataFrame({"pf": pd.array([6, 8, 20, pd.NA], dtype="Int64")}))
    assert out["pf"].isna().tolist() == [False, False, True, True]


def test_team_zeros_that_were_not_recorded_become_null():
    df = pd.DataFrame({"season": [1960, 1983, 1983, 1984], "trb": [0, 40, 41, 42], "ast": [20, 0, 21, 22], "pf": [20, 20, 0, 20],
                       "stl": [pd.NA, 0, 5, 0], "blk": [pd.NA, 3, 0, 0]}, dtype="Int64")
    out = null_unrecorded_team_zeros(df)
    assert out.isna().to_dict("list") == {
        "season": [False] * 4, "trb": [True, False, False, False], "ast": [False, True, False, False],
        "pf": [False, False, True, False], "stl": [True, True, False, False], "blk": [True, False, True, False]}


def test_scores_that_contradict_everything_are_corrected():
    games = pd.concat([_games(100, 80, "g1"), _games(90, 95, "g2")]).set_axis([7, 7])   # un índice cualquiera
    games["home_win"], games["source"] = games["home_pts"] > games["away_pts"], "eoin"
    out = box_scores.correct_scores(games, pd.DataFrame({"game_id": ["g2", "g9"], "home_pts": [97, 1], "away_pts": [95, 0],
                                                         "reason": "motivo"}))
    assert out[["home_pts", "away_pts", "home_win"]].to_numpy().tolist() == [[100, 80, True], [97, 95, True]]
    assert out["source"].tolist() == ["eoin", "eoin+reference_fix"]
    assert out["home_pts"].dtype.kind == "i" and out.index.tolist() == [7, 7] and games["home_pts"].tolist() == [100, 90]


def test_missing_lines_take_the_game_from_their_teammates():
    lines = pd.DataFrame([_line("eaton", 6, 3, 0, trb=9), _line("rival", 10, 5, 0, team=AWAY), _line("austin", 4, 2, 0, game="g2"),
                          _line("eaton", 8, 4, 0, game="g2")]).assign(
        game_date=pd.Timestamp("1980-01-02"), starter=pd.array([True, None, None, True], dtype="boolean"))
    persons = lines.loc[[2], ["player_id", "nba_person_id"]]
    missing = pd.DataFrame({"game_id": ["g1", "g2"], "player_id": "austin", "team_abbr": "AAA", "minutes": [3, 9], "pts": [2, 9],
                            "fg": [1, 9], "ft": [0, 9], "trb": [None, 9]})
    out = box_scores.add_missing_lines(lines, missing, persons)
    assert len(out) == 5 and out.iloc[:4]["pts"].tolist() == [6, 10, 4, 8]   # en g2 ya estaba: la línea de la fuente manda
    austin = out.iloc[4]
    assert austin[["game_id", "season", "player_name", "franchise_id", "opp_franchise_id", "is_home", "win", "minutes", "pts",
                   "fg"]].tolist() == ["g1", 1980, "Austin", HOME, AWAY, True, True, 3, 2, 1]
    assert austin[["trb", "ast", "starter"]].isna().all()                    # lo que no consta, NULL
    assert out["starter"].dtype == "boolean" and out["is_home"].dtype == bool
    assert box_scores.add_missing_lines(lines, missing[1:], persons).equals(lines)
    for wrong in ({"game_id": "g9"}, {"team_abbr": "CCC"}, {"player_id": "nadie"}):
        with pytest.raises(ValueError, match="no se encuentran"):
            box_scores.add_missing_lines(lines, missing[:1].assign(**wrong), persons)


def test_score_and_missing_line_files_are_sound(tmp_path, monkeypatch):
    scores, missing = box_scores.load_score_corrections(), box_scores.load_missing_lines()
    assert len(scores) == 9 and scores["reason"].ne("").all() and (scores["home_pts"] != scores["away_pts"]).all()
    assert len(missing) == 178 and missing["game_id"].str.fullmatch(r"00[24](8[4-9]|9[0-5])\d{5}").all()
    assert missing.columns.tolist() == ["game_id", "player_id", "team_abbr", "minutes", *STATS]
    assert missing[["pts", "fg", "fg3", "ft"]].notna().all().all()
    assert (missing["pts"] == 2 * missing["fg"] + missing["fg3"] + missing["ft"]).all()
    assert not (missing["minutes"] <= 0).any() and not (missing[STATS] < 0).any().any()
    monkeypatch.setattr(box_scores.paths, "REFERENCE_DIR", tmp_path)
    for name, load in ((box_scores.SCORES_CSV, box_scores.load_score_corrections), (box_scores.MISSING_CSV, box_scores.load_missing_lines)):
        (tmp_path / name).write_text("game_id,player_id\ng1,a\ng1,a\n", encoding="utf-8")
        with pytest.raises(ValueError, match=name):
            load()
