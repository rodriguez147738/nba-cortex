"""Tests de la API (T-13) contra el Gold real: casos conocidos e invariantes en todas las temporadas."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from itertools import pairwise

import duckdb
import pytest
from fastapi.testclient import TestClient

from src.api.main import create_app
from src.api.routes.odds import ODDS_FILE
from src.api.routes.players import CHAMPION_ROSTERS
from src.common import paths

pytestmark = pytest.mark.data
V1 = "/api/v1"


@pytest.fixture(scope="module")
def client():
    if not paths.GOLD_DB.exists():
        pytest.skip("Gold no construido: ejecuta python -m src.pipeline")
    with TestClient(create_app(paths.GOLD_DB)) as c:
        yield c


def get(client, url, status=200):
    r = client.get(V1 + url)
    assert r.status_code == status, r.text
    return r.json()


def test_finals_2016_game_7(client):
    day = get(client, "/games?date=2016-06-19")["items"]
    assert len(day) == 1 and day[0]["game_id"] == "0041500407"
    assert (day[0]["away"]["team_abbr"], day[0]["away"]["pts"], day[0]["home"]["pts"]) == ("CLE", 93, 89)
    game = get(client, "/games/0041500407")
    # el box score de cada jugador suma los puntos de su equipo
    for team in game["teams"]:
        assert sum(p["pts"] or 0 for p in game["players"] if p["franchise_id"] == team["franchise_id"]) == team["pts"]
    # Eoin no trae titulares en 2014-2017: o hay 10 o ninguno (nulo, no "suplente")
    assert sum(p["starter"] is True for p in game["players"]) == 0
    assert all(p["starter"] is None for p in game["players"])
    finals_2019 = get(client, "/games?date=2019-06-13")["items"][0]["game_id"]
    assert sum(p["starter"] is True for p in get(client, f"/games/{finals_2019}")["players"]) == 10


def test_every_player_id_is_accepted_by_the_route(client, gold):
    from src.api.routes.players import PLAYER_ID

    pattern = re.compile(next(m.pattern for m in PLAYER_ID.metadata if hasattr(m, "pattern")))
    ids = [r[0] for r in gold.execute("SELECT player_id FROM dim_player").fetchall()]
    assert [i for i in ids if not pattern.match(i)] == []


def test_player_search_and_traded_season(client):
    assert get(client, "/players?q=doncic")["items"][0]["player_id"] == "doncilu01"
    durant = get(client, "/players/duranke01")
    rows = [(s["team_abbr"], s["is_season_total"], s["stint"], s["n_teams"]) for s in durant["seasons"]
            if s["season"] == 2023 and s["season_type"] == "regular"]
    assert [r[:3] for r in rows] == [("TOT", True, 0), ("BRK", False, 1), ("PHO", False, 2)] and rows[0][3] == 2


@pytest.mark.parametrize(("query", "expected"), [
    ("pleiss", {"pleisti01"}), ("gudmundsson", {"gudmupe01"}), ("omer asik", {"asikom01"}),
    ("oneal", {"onealsh01", "onealje01"}), ("dangelo russell", {"russeda01"}), ("jr smith", {"smithjr01"}),
    ("obannon", {"obanned01"}),
])
def test_player_search_in_plain_ascii(client, query, expected):
    """Como lo escribe un usuario o el agente: sin ß/ð/ı, sin apóstrofos y sin puntos."""
    found = {p["player_id"] for p in get(client, f"/players?q={query}&limit=500")["items"]}
    assert expected <= found


def test_traded_players_before_box_scores_keep_bbref_order(client):
    """1951: sin box score de jugador en WSC, que desapareció el 9 de enero. Scolari y Kudelka empezaron allí."""
    for player_id, teams in [("scolafr01", ["WSC", "SYR"]), ("kudelfr01", ["WSC", "BOS"])]:
        seasons = [s["team_abbr"] for s in get(client, f"/players/{player_id}")["seasons"]
                   if s["season"] == 1951 and not s["is_season_total"]]
        assert seasons == teams
        total = get(client, "/leaders/1951?stat=pts&per=total&limit=500")["items"]
        assert next(i for i in total if i["player_id"] == player_id)["teams"] == teams


def test_draft_pages(client):
    body = get(client, "/draft/2003")
    assert (body["previous"], body["next"], len(body["picks"])) == (2002, 2004, 58)
    assert [(p["overall_pick"], p["team_abbr"], p["team_season"], p["player_id"]) for p in body["picks"][:3]] == [
        (1, "CLE", 2004, "jamesle01"), (2, "DET", 2004, "milicda01"), (3, "DEN", 2004, "anthoca01")]
    # Schortsanitis (n.º 34) nunca jugó en la NBA: sin ficha que enlazar
    assert next(p for p in body["picks"] if p["overall_pick"] == 34)["player_id"] is None
    # la página del equipo: MIL y PHO eligieron en 1968, antes de su primera temporada (1969); SEA eligió a
    # Westbrook en 2008 y se fue a Oklahoma después (su página es la de 2008)
    expansion = [(p["team_abbr"], p["team_season"]) for p in get(client, "/draft/1968")["picks"]
                 if p["team_abbr"] in ("MIL", "PHO")]
    assert set(expansion) == {("MIL", 1969), ("PHO", 1969)}
    westbrook = next(p for p in get(client, "/draft/2008")["picks"] if p["player_id"] == "westbru01")
    assert (westbrook["overall_pick"], westbrook["team_abbr"], westbrook["team_season"]) == (4, "SEA", 2008)
    # las 17 elecciones de 1949 sin ronda en BBRef van al final del draft, detrás de todas las rondas
    rounds = [p["round"] for p in get(client, "/draft/1949")["picks"]]
    assert rounds.count(None) == 17 and rounds[-17:] == [None] * 17


def test_every_draft_links_its_teams(client):
    """Todos los drafts de 1947 a la última temporada terminada, encadenados, con todas sus elecciones de Gold, ni una
    más ni una menos (los LEFT JOIN no duplican). Cada equipo enlaza a una página de la misma franquicia, salvo las 2
    elecciones de 2026 que la fuente da a «CHA» (Charlotte es CHO en BBRef desde 2015)."""
    with duckdb.connect(str(paths.GOLD_DB), read_only=True) as gold:
        expected = dict(gold.execute("SELECT season, COUNT(*) FROM fact_draft_pick GROUP BY season").fetchall())
        franchise = {(s, t): f for s, t, f in
                     gold.execute("SELECT season, team_abbr, franchise_id FROM dim_team_season").fetchall()}
    season, seen, unlinked = 1947, [], set()
    while season is not None:
        body = get(client, f"/draft/{season}")
        seen.append(season)
        assert len(body["picks"]) == expected[season], season
        for p in body["picks"]:
            if p["team_season"] is None:
                unlinked.add((season, p["team_abbr"]))
            elif (season, p["team_abbr"]) in franchise:  # existía al draftear: la página es de esa misma franquicia
                assert franchise[(p["team_season"], p["team_abbr"])] == franchise[(season, p["team_abbr"])], p
        season = body["next"]
    assert seen == list(range(1947, seen[-1] + 1)) == sorted(expected) and seen[-1] >= 2026
    assert body["years"] == seen[::-1]  # el selector de año ofrece todos, del más reciente al primero
    assert unlinked <= {(2026, "CHA")}
    # elegido dos veces en el mismo draft (BBRef): salen las dos elecciones
    voight = [(p["round"], p["overall_pick"], p["team_abbr"]) for p in get(client, "/draft/1969")["picks"]
              if p["player_name"] == "Bill Voight"]
    assert voight == [(14, 183, "CHI"), (16, 196, "MIL")]


def test_award_winners(client):
    body = get(client, "/award-winners?limit=500")
    winners = body["items"]
    assert body["total"] == len(winners) and all(w["teams"] for w in winners)
    # sus equipos reales, nunca la fila de temporada completa de un traspasado
    assert not any(t == "TOT" or t.endswith("TM") for w in winners for t in w["teams"])
    assert [w["season"] for w in winners] == sorted((w["season"] for w in winners), reverse=True)
    first = {}
    for w in winners:
        first[w["award"]] = min(first.get(w["award"], w["season"]), w["season"])
    assert first == {"mvp": 1956, "finals_mvp": 1969, "dpoy": 1983, "roy": 1948, "smoy": 1983, "mip": 1986,
                     "clutch_poy": 2023}
    curry = next(w for w in winners if (w["season"], w["award"]) == (2016, "mvp"))
    assert (curry["player_id"], curry["award_share"], curry["first_place_votes"]) == ("curryst01", 1.0, 131.0)
    # MVP de las Finales: uno por temporada, sin votación, con el equipo de la final (West 1969: LAL, que la perdió;
    # Kawhi, con SAS y con TOR). En cada temporada va detrás del MVP
    finals = get(client, "/award-winners?award=finals_mvp&limit=500")
    assert finals["total"] == paths.LAST_COMPLETE_SEASON - 1969 + 1
    assert all(w["award_share"] is None and w["first_place_votes"] is None for w in finals["items"])
    teams = {(w["season"], w["player_id"]): w["teams"] for w in finals["items"]}
    assert teams[(1969, "westje01")] == ["LAL"]
    assert (teams[(2014, "leonaka01")], teams[(2019, "leonaka01")]) == (["SAS"], ["TOR"])
    assert [w["award"] for w in get(client, "/award-winners?season=2016")["items"][:2]] == ["mvp", "finals_mvp"]
    assert get(client, "/players/jordami01")["finals_mvp_seasons"] == [1991, 1992, 1993, 1996, 1997, 1998]
    assert get(client, "/players/curryst01")["finals_mvp_seasons"] == [2022]
    # empate en el mejor novato de 2000 y un traspasado (Mutombo, mejor defensor de 2001 con ATL y PHI)
    roy = get(client, "/award-winners?award=roy&season=2000")["items"]
    assert {w["player_id"] for w in roy} == {"brandel01", "francst01"}
    mutombo = get(client, "/award-winners?award=dpoy&season=2001")["items"]
    assert [(w["player_id"], w["teams"]) for w in mutombo] == [("mutomdi01", ["ATL", "PHI"])]


def test_selections(client):
    """Quintetos y All-Star de cada temporada: nadie se pierde ni se repite, y todos con sus equipos."""
    def chosen(kind, season=None):
        return get(client, f"/selections/{kind}" + (f"?season={season}" if season else ""))

    def names(body):
        return {g["team_number"] or g["all_star_team"]: [p["player_name"] for p in g["players"]] for g in body["groups"]}
    first = {"all_nba": 1947, "all_defense": 1969, "all_rookie": 1963, "all_star": 1951}
    for kind, since in first.items():
        latest = chosen(kind)
        assert latest["season"] == latest["years"][0] == paths.LAST_COMPLETE_SEASON and latest["next"] is None
        # todas las temporadas desde la primera; en 1999 no hubo All-Star
        expected = [y for y in range(paths.LAST_COMPLETE_SEASON, since - 1, -1) if (kind, y) != ("all_star", 1999)]
        assert latest["years"] == expected
        for season in latest["years"][::6] + [since]:
            body = chosen(kind, season)
            players = [p for g in body["groups"] for p in g["players"]]
            assert len({p["player_id"] for p in players}) == len(players)
            assert all(p["player_name"] == p["player_name"].strip() for p in players)
            assert not any(t == "TOT" or t.endswith("TM") for p in players for t in p["teams"])
            if kind != "all_star":
                assert all(5 <= len(g["players"]) <= 7 for g in body["groups"])
    nba = chosen("all_nba", 2016)
    assert names(nba)[1] == ["Russell Westbrook", "Stephen Curry", "Kawhi Leonard", "LeBron James", "DeAndre Jordan"]
    assert [p["position"] for p in nba["groups"][0]["players"]] == ["G", "G", "F", "F", "C"]
    assert list(names(nba)) == [1, 2, 3] and list(names(chosen("all_nba", 1988))) == [1, 2]
    assert "George Mikan" in names(chosen("all_nba", 1949))[1]  # quinteto de la BAA
    assert len(names(chosen("all_rookie", 2012))[1]) == 7  # empate en la votación
    # en fact_all_star, con un espacio al final
    assert "Detlef Schrempf" in names(chosen("all_star", 1997))["West"]
    # el fichero de Kaggle no trae el segundo quinteto de rookies de 1989 (la web lo avisa)
    assert list(names(chosen("all_rookie", 1989))) == [1]
    assert list(names(chosen("all_star", 2016))) == ["East", "West"]
    assert list(names(chosen("all_star", 2023))) == ["Team Giannis", "Team LeBron"]
    # formato de tres equipos
    assert list(names(chosen("all_star", 2025))) == ["Team Chuck", "Team Kenny", "Team Shaq"]
    assert list(names(chosen("all_star", 2026))) == ["Team Stars", "Team Stripes", "Team World"]
    assert (chosen("all_star", 2000)["previous"], chosen("all_star", 1998)["next"]) == (1998, 2000)
    # Magic Johnson, elegido en 1992 ya retirado: sin equipo
    magic = [p for g in chosen("all_star", 1992)["groups"] for p in g["players"] if p["player_id"] == "johnsma02"]
    assert [p["teams"] for p in magic] == [[]]


def test_award_runners_up(client):
    """El 2.º y el 3.º de cada votación, con sus equipos; los empatados comparten puesto como en BBRef."""
    winners = get(client, "/award-winners?limit=500")["items"]
    won = {(w["season"], w["award"], w["player_id"]) for w in winners}
    for w in winners:
        ranks = [(r["rank"], r["player_name"]) for r in w["runners_up"]]
        assert ranks == sorted(ranks) and {r for r, _ in ranks} <= {2, 3}
        assert not any((w["season"], w["award"], r["player_id"]) in won for r in w["runners_up"])
        assert not any(t == "TOT" or t.endswith("TM") for r in w["runners_up"] for t in r["teams"])
    # sin votación en el MVP de las Finales; hasta 1963 solo consta el ganador del mejor novato
    assert not any(w["runners_up"] for w in winners if w["award"] == "finals_mvp")
    assert not any(w["runners_up"] for w in winners if w["award"] == "roy" and w["season"] <= 1963)
    # con más de dos votados (MVP desde 1956, DPOY desde 1983...), siempre hay alguno detrás del ganador
    assert all(w["runners_up"] for w in winners if w["award"] == "mvp")

    def podium(award, season):
        items = get(client, f"/award-winners?award={award}&season={season}")["items"]
        return [[(r["rank"], r["player_id"], r["teams"]) for r in w["runners_up"]] for w in items]
    assert podium("mvp", 2016) == [[(2, "leonaka01", ["SAS"]), (3, "jamesle01", ["CLE"])]]
    # con sus votos al 1.º, también repartidos (Jordan, 2.º en 1989: 27,5)
    magic = get(client, "/award-winners?award=mvp&season=1989")["items"][0]
    assert [(r["player_id"], r["first_place_votes"]) for r in magic["runners_up"]] == [
        ("jordami01", 27.5), ("malonka01", 5.0)]
    # empate en el 1.º (Brand y Francis): Lamar Odom es 3.º en los dos
    assert podium("roy", 2000) == [[(3, "odomla01", ["LAC"])]] * 2
    # cuatro empatados en el 3.º, por nombre; tres en el 2.º y ningún 3.º
    assert podium("dpoy", 1983) == [[(2, "rollitr01", ["ATL"]), (3, "jonesbo01", ["PHI"]), (3, "birdla01", ["BOS"]),
                                     (3, "cheekma01", ["PHI"]), (3, "coopemi01", ["LAL"])]]
    assert [r[0] for r in podium("mip", 2010)[0]] == [2, 2, 2]
    # ganador unánime (Kareem, 1970): nadie más recibió votos
    assert podium("roy", 1970) == [[]]


def test_player_championships(client):
    """Anillos: las temporadas en la plantilla del campeón en los playoffs, con su equipo. También sin jugarlos,
    inactivo (Looney, 2017; Anunoby, 2019)."""
    def rings(player_id):
        return [(c["season"], c["team_abbr"]) for c in get(client, f"/players/{player_id}")["championships"]]

    assert rings("parisro01") == [(1981, "BOS"), (1984, "BOS"), (1986, "BOS"), (1997, "CHI")]
    assert rings("horryro01") == [(1994, "HOU"), (1995, "HOU"), (2000, "LAL"), (2001, "LAL"), (2002, "LAL"),
                                  (2005, "SAS"), (2007, "SAS")]
    assert [len(rings(p)) for p in ("russebi01", "jonessa01", "jordami01", "jamesle01", "duranke01")] == \
        [11, 10, 6, 4, 2]
    assert rings("looneke01") == [(2017, "GSW"), (2018, "GSW"), (2022, "GSW")]
    assert rings("anunoog01") == [(2019, "TOR"), (2026, "NYK")]
    assert rings("mikange01")[0] == (1949, "MNL")   # la BAA de 1949 cuenta: la NBA la reconoce como suya
    assert rings("malonka01") == []


def test_every_champion_has_its_rings(gold):
    """La regla de la API sobre todo Gold: cada temporada completa da anillos a su campeón (de 9 a 17 jugadores, con
    la misma abreviatura en playoffs que en dim_season), uno por jugador y temporada aunque conste en las dos fuentes;
    la temporada en curso, ninguno. Las ausencias añaden anillos (Looney 2017, Anunoby 2019...)."""
    rings = gold.execute(f"SELECT player_id, season FROM ({CHAMPION_ROSTERS})").fetchall()
    assert len(rings) == len(set(rings))
    counts = Counter(season for _, season in rings)
    complete = {s for (s,) in gold.execute("SELECT season FROM dim_season WHERE season_complete").fetchall()}
    assert set(counts) == complete
    assert 9 <= min(counts.values()) and max(counts.values()) <= 17
    played = gold.execute("""SELECT count(*) FROM fact_player_season p JOIN dim_season d USING (season)
                             WHERE p.season_type = 'playoffs' AND p.team_abbr = d.champion_abbr""").fetchone()[0]
    assert len(rings) > played


def test_player_career(client):
    """La carrera, como en Basketball-Reference: Jordan, 30,1 puntos y PER 27,9 (33,4 puntos en playoffs). Kareem,
    robos y tapones por partido de las temporadas que los registraron (desde 1974: 0,9 y 2,6, no 0,7 y 2,0 entre
    todos sus partidos); Mikan, rebotes desde 1951 y minutos desde 1952. De un traspasado cuenta la fila TOT, no sus
    equipos (Mutombo, 2001). Quien solo jugó playoffs solo tiene su carrera (Vildoza). WS y VORP, a una décima."""
    def career(player_id):
        body = get(client, f"/players/{player_id}")
        return {c["season_type"]: c for c in body["career"]}, body["seasons"]

    jordan, _ = career("jordami01")
    regular, playoffs = jordan["regular"], jordan["playoffs"]
    assert (regular["g"], regular["pts"], round(regular["pts_per_g"], 1), round(regular["per"], 1)) == \
        (1072, 32292, 30.1, 27.9)
    assert (playoffs["g"], playoffs["pts"], round(playoffs["pts_per_g"], 1)) == (179, 5987, 33.4)
    kareem = career("abdulka01")[0]["regular"]
    assert (kareem["g"], round(kareem["stl_per_g"], 1), round(kareem["blk_per_g"], 1)) == (1560, 0.9, 2.6)
    mikan = career("mikange01")[0]["regular"]
    assert (mikan["g"], mikan["mp"], round(mikan["mp_per_g"], 1), round(mikan["trb_per_g"], 1)) == \
        (439, 8350, 34.4, 13.4)
    vildoza = get(client, "/players/vildolu01")["career"]
    assert [(c["season_type"], c["n_seasons"]) for c in vildoza] == [("playoffs", 1)]
    erving = career("ervinju01")[0]["regular"]   # solo su carrera en la NBA, sin la ABA
    assert (erving["g"], erving["ws"], erving["vorp"]) == (836, 106.1, 51.7)
    # la temporada en curso cuenta, tal y como esté
    lebron, seasons = career("jamesle01")
    full = [s for s in seasons if s["season_type"] == "regular" and s["is_season_total"]]
    assert paths.LAST_COMPLETE_SEASON + 1 in {s["season"] for s in full}
    assert lebron["regular"]["g"] == sum(s["g"] for s in full)
    # sin -0.0 cuando las décimas se anulan: -0.1 + 0.0 + 0.3 + 0.5 - 0.4 - 0.2 - 0.1
    assert math.copysign(1, career("korkmfu01")[0]["regular"]["vorp"]) == 1
    mutombo, seasons = career("mutomdi01")
    full = [s for s in seasons if s["season_type"] == "regular" and s["is_season_total"]]
    assert any(s["team_abbr"] == "TOT" for s in full)
    assert mutombo["regular"]["g"] == sum(s["g"] for s in full)
    assert mutombo["regular"]["n_seasons"] == len(full) == len({s["season"] for s in full})


def test_player_advanced_career(client):
    """Las avanzadas de una carrera, como en Basketball-Reference (Jordan y Kareem, en temporada regular)."""
    def career(player_id):
        return next(c for c in get(client, f"/players/{player_id}")["career"] if c["season_type"] == "regular")

    jordan = career("jordami01")
    percents = ["ts_pct", "efg_pct", "orb_pct", "drb_pct", "trb_pct", "ast_pct", "stl_pct", "blk_pct", "tov_pct",
                "usg_pct"]
    assert [round(100 * jordan[c], 1) for c in percents] == [56.9, 50.9, 4.7, 14.1, 9.4, 24.9, 3.1, 1.4, 9.3, 33.3]
    assert [round(jordan[c], 3) for c in ("fg3a_rate", "fta_rate", "ws_per_48")] == [0.072, 0.358, 0.25]
    assert [round(jordan[c]) for c in ("off_rtg", "def_rtg")] == [118, 103]
    assert (round(jordan["obpm"], 1), round(jordan["bpm"], 1), jordan["ows"], jordan["dws"]) == (7.2, 9.2, 149.9, 64.2)
    kareem = career("abdulka01")
    assert (round(kareem["efg_pct"], 3), round(kareem["ws_per_48"], 3)) == (0.559, 0.228)  # eFG% también antes de 1980


@pytest.mark.parametrize("player_id", ["abdelal01", "abdulka01", "abdulma01"])
def test_player_career_survives_the_duckdb_sum_bug(client, player_id):
    """Con ORDER BY en la consulta de la carrera, DuckDB 2.0.1 fallaba con estos jugadores (500)."""
    assert [c["season_type"] for c in get(client, f"/players/{player_id}")["career"]] == ["regular", "playoffs"]


def test_playoff_on_off(client):
    """+/- en pista y On-Off de playoffs, desde 1997. En la carrera, cada año pesa por sus posesiones con él y sin él:
    por minutos, Stephen Curry saldría en +11,8 y, sumándolas, T.J. Warren, positivo cada año, en -2,7."""
    def lines(player_id):
        body = get(client, f"/players/{player_id}")
        seasons = {s["season"]: s for s in body["seasons"] if s["season_type"] == "playoffs"}
        return seasons, next(c for c in body["career"] if c["season_type"] == "playoffs")

    def values(line):
        return tuple(None if line[c] is None else round(line[c], 1)
                     for c in ("on_court_plus_minus_per_100_poss", "net_plus_minus_per_100_poss"))

    lebron, _ = lines("jamesle01")
    assert values(lebron[2016]) == (13.3, 19.0)
    curry, career = lines("curryst01")
    assert values(curry[2017]) == (18.5, 20.6) and values(career) == (7.4, 9.0)
    warren, career = lines("warretj01")
    years = [s["net_plus_minus_per_100_poss"] for s in warren.values()]
    assert len(years) == 3 and 0 < min(years) <= career["net_plus_minus_per_100_poss"] <= max(years)
    jordan, _ = lines("jordami01")
    assert values(jordan[1998]) == (10.1, 15.6) and values(jordan[1996]) == (None, None)
    assert values(lines("abdulka01")[1]) == (None, None)


def test_playoff_on_off_leaders_need_minutes_without_the_player(client):
    """2001: con 28 posesiones de Indiana sin Reggie Miller en toda la serie, su On-Off (+49,1) sería el mejor."""
    url = "/leaders/2001?season_type=playoffs&limit=500&stat="
    net = get(client, url + "net_plus_minus_per_100_poss")
    assert (net["min_games"], net["min_minutes"], net["min_off_minutes"]) == (4, 60, 60)
    assert net["items"][0]["player_id"] == "duncati01"
    assert "millere01" not in {i["player_id"] for i in net["items"]}
    on = get(client, url + "on_court_plus_minus_per_100_poss")
    assert on["min_off_minutes"] is None and "millere01" in {i["player_id"] for i in on["items"]}
    # 2002: Ansu Sesay tiene 60 minutos en Basketball-Reference, pero 59,3 en pista: no llega al mínimo
    for stat in ("on_court_plus_minus_per_100_poss", "net_plus_minus_per_100_poss"):
        first = get(client, f"/leaders/2002?season_type=playoffs&limit=1&stat={stat}")["items"][0]
        assert first["player_id"] == "livinra01"
    detail = get(client, "/leaders/1996?season_type=playoffs&stat=net_plus_minus_per_100_poss", 422)["detail"]
    assert "no se registraba en esa época" in detail[0]["msg"]


@pytest.mark.parametrize(("player_id", "draft"), [
    ("vildolu01", (None, None, None)), ("scolafr01", (None, None, None)),  # -1 en Gold
    ("mccontj01", (None, None, None)),  # 2015, 0, -1: no drafteado
    ("norveza01", (None, None, None)),  # 2019, -22, -22
    ("higgske01", (1978, 3, 57)),       # -1 en la NBA; elegido según BBRef
    ("sabonar01", (1986, 1, 24)), ("curryst01", (2009, 1, 7)),
])
def test_draft_never_returns_sentinels(client, player_id, draft):
    body = get(client, f"/players/{player_id}")
    assert (body["draft_year"], body["draft_round"], body["draft_number"]) == draft
    curry = get(client, "/players/curryst01")
    assert {(a["season"], a["award"]) for a in curry["awards"] if a["winner"]} >= {(2015, "mvp"), (2016, "mvp")}


def test_team_2016_warriors(client):
    gsw = get(client, "/teams/GSW/2016")
    assert (gsw["regular"]["w"], gsw["regular"]["l"]) == (73, 9)
    assert [(s["round_num"], s["won"]) for s in gsw["series"]] == [(1, True), (2, True), (3, True), (4, False)]


def test_season_standings(client):
    standings = get(client, "/seasons/2016")["standings"]
    assert (standings[0]["team_abbr"], standings[0]["w"], standings[0]["l"]) == ("GSW", 73, 9)
    ranks = [t["league_rank"] for t in standings]
    assert len(ranks) == 30 and ranks[0] == 1 and ranks == sorted(ranks) and ranks[-1] <= 30
    # ATL, BOS, CHO y MIA (48-34) comparten el 7.º de la liga; en el Este, con los desempates oficiales, 3.º a 6.º
    tied = sorted(t["team_abbr"] for t in standings if t["league_rank"] == 7)
    assert tied == ["ATL", "BOS", "CHO", "MIA"]
    assert {t["team_abbr"]: t["conference_rank"] for t in standings if t["team_abbr"] in tied} == \
        {"MIA": 3, "ATL": 4, "BOS": 5, "CHO": 6}
    # antes de 1971 no había conferencias, solo divisiones
    assert all(t["conference"] is None and t["division"] for t in get(client, "/seasons/1960")["standings"])
    # temporada en curso: sin puestos definitivos, por % de victorias
    live = [t["win_pct"] for t in get(client, "/seasons/2027")["standings"]]
    assert live == sorted(live, reverse=True)


def test_every_season_lists_all_its_teams(client):
    """Tantos equipos como n_teams, salvo 1955: los Baltimore Bullets desaparecieron tras 14 partidos y siguen en la
    clasificación, sin balance."""
    for season in get(client, "/seasons?limit=500")["items"]:
        standings = get(client, f"/seasons/{season['season']}")["standings"]
        folded = [t["team_abbr"] for t in standings if t["w"] is None]
        assert len(standings) - len(folded) == season["n_teams"], season["season"]
        assert folded == (["BLB"] if season["season"] == 1955 else []), season["season"]


def test_adjacent_game_days(client):
    assert get(client, "/games/adjacent-days?date=2007-11-14") == {
        "date": "2007-11-14", "previous": "2007-11-13", "next": "2007-11-15"}
    # el verano: de la final de 2016 al primer día de la temporada siguiente
    summer = get(client, "/games/adjacent-days?date=2016-07-01")
    assert (summer["previous"], summer["next"]) == ("2016-06-19", "2016-10-25")
    assert get(client, "/games/adjacent-days?date=1946-01-01")["previous"] is None


def test_every_bracket_ends_with_the_champion(client, gold):
    """Para cada temporada cerrada: la última ronda la gana el campeón y cada serie tiene tantos partidos como
    victorias (si hay partidos de esa serie)."""
    seasons = gold.execute("SELECT season, champion_abbr FROM dim_season WHERE season_complete ORDER BY 1").fetchall()
    for season, champion in seasons:
        bracket = get(client, f"/playoffs/{season}")
        assert bracket["champion_abbr"] == champion
        last = max(bracket["series"], key=lambda s: s["round_num"])
        assert last["winner_abbr"] == champion, season
        for s in bracket["series"]:
            if s["games"] and s["stage"] == "knockout":
                assert len(s["games"]) == s["winner_wins"] + s["loser_wins"], s["series_id"]


def test_series_players_finals_2016_and_1965(client):
    final = get(client, "/playoffs/series/2016-R4-CLE-GSW/players")
    assert final["games"] == 7 and [t["team_abbr"] for t in final["teams"]] == ["CLE", "GSW"]
    lebron = next(p for p in final["teams"][0]["players"] if p["player_id"] == "jamesle01")
    assert lebron["g"] == 7
    assert [round(lebron[c], 1) for c in ("pts_per_g", "trb_per_g", "ast_per_g")] == [29.7, 11.3, 8.9]
    # 1965: sin robos (desde 1974), triples (desde 1980) ni +/-
    west = next(p for t in get(client, "/playoffs/series/1965-R3-BOS-LAL/players")["teams"] for p in t["players"]
                if p["player_name"] == "Jerry West")
    assert (west["g"], round(west["pts_per_g"], 1)) == (5, 33.8)
    assert west["stl_per_g"] is west["fg3_per_g"] is west["plus_minus_per_g"] is None
    # sin box score de la serie: los dos equipos, sin jugadores
    assert [t["players"] for t in get(client, "/playoffs/series/1950-R1-AND-TRI/players")["teams"]] == [[], []]


def test_series_players_old_zeros_are_not_data(client):
    """Antes de 1997, lo que la fuente pone a 0 sin registrarlo no se promedia: Mikan no cogió 2 rebotes por partido
    en 1951 (0, 0, 0 y 8: tres partidos sin rebotes de nadie), y la liguilla de 1954 no tiene rebotes ni asistencias.
    Sin los minutos de todos, el orden es por puntos: West (46,3) antes que Baylor (5 minutos en un partido)."""
    mikan = next(p for t in get(client, "/playoffs/series/1951-R2-ROC-MNL/players")["teams"] for p in t["players"]
                 if p["player_name"] == "George Mikan")
    assert mikan["trb_per_g"] is None and mikan["pts_per_g"] is not None
    rr = get(client, "/playoffs/series/1954-RR-MNL-ROC/players")
    assert rr["games"] == 1 and [(t["team_abbr"], t["won"]) for t in rr["teams"]] == [("MNL", True), ("ROC", False)]
    assert all(p["trb_per_g"] is None and p["ast_per_g"] is None for t in rr["teams"] for p in t["players"])
    lal = get(client, "/playoffs/series/1965-R2-LAL-BAL/players")["teams"][0]
    assert lal["team_abbr"] == "LAL" and lal["players"][0]["player_name"] == "Jerry West"


def test_series_players_keep_old_data_beside_the_zeros(client):
    """Lo que sí consta junto a los ceros sin registrar se promedia: las canastas de Joe Fulks (1947) y los tiros
    libres de los dos equipos en 1955 sin sus intentos, los robos de Indiana en la final del Este de 1995 (0 en el sexto
    partido: un dato, desde 1983) y el desglose de rebotes de Tom McMillen en 1976 (su equipo, 0 de defensa)."""
    def player(series_id, name):
        return next(p for t in get(client, f"/playoffs/series/{series_id}/players")["teams"] for p in t["players"]
                    if p["player_name"] == name)

    fulks = player("1947-R2-PHW-NYK", "Joe Fulks")
    assert (fulks["fg_per_g"], fulks["ft_per_g"], fulks["fga_per_g"], fulks["fg_pct"]) == (7.0, 6.0, None, None)
    cousy, gallatin = player("1955-R1-BOS-NYK", "Bob Cousy"), player("1955-R1-BOS-NYK", "Harry Gallatin")
    assert [round(p["ft_per_g"], 2) for p in (cousy, gallatin)] == [6.67, 5.67]
    assert cousy["ft_pct"] is gallatin["ft_pct"] is None and round(gallatin["fg_per_g"], 2) == 6.33
    ind = get(client, "/playoffs/series/1995-R3-ORL-IND/players")["teams"][1]
    assert ind["team_abbr"] == "IND" and all(p["stl_per_g"] is not None for p in ind["players"])
    assert next(p for p in ind["players"] if p["player_name"] == "Reggie Miller")["stl_per_g"] == 1.0
    mcmillen = player("1976-R1-BUF-PHI", "Tom McMillen")
    assert (mcmillen["orb_per_g"], mcmillen["drb_per_g"], mcmillen["trb_per_g"]) == (1.0, 0.0, 1.0)


def test_series_players_add_up_to_the_team_points(client, gold):
    """Desde 1997, los puntos por partido de los jugadores de cada equipo suman sus puntos en la serie."""
    team_pts = {(s, f): pts for s, f, pts in gold.execute("""
        SELECT g.series_id, t.franchise_id, sum(t.pts) FROM fact_team_game t JOIN fact_game g USING (game_id)
        WHERE g.season >= 1997 AND g.series_id IS NOT NULL GROUP BY ALL""").fetchall()}
    for series_id in sorted({s for s, _ in team_pts}):
        for team in get(client, f"/playoffs/series/{series_id}/players")["teams"]:
            assert all(p["pts_per_g"] is not None for p in team["players"]), (series_id, team["team_abbr"])
            total = sum(p["pts_per_g"] * p["g"] for p in team["players"])
            assert round(total) == team_pts[series_id, team["franchise_id"]], (series_id, team["team_abbr"])


def _odds(client, url, **params):
    """Sin la salida del simulador, se salta; si está y la API no la puede leer, falla."""
    if not (client.app.state.ml_dir / ODDS_FILE).exists():
        pytest.skip("Sin la salida del simulador: python -m src.ml.playoff_sim")
    r = client.get(V1 + url, params=params or None)
    assert r.status_code == 200, r.text
    return r.json()


def test_odds_match_the_real_bracket_in_every_simulated_season(client, gold):
    """Desde el inicio, en cada temporada simulada y en cada ronda del cuadro real (de la primera a la Final): la
    probabilidad de superarla suma, entre todos los equipos, los que la superaron (uno por serie, 4 en la liguilla de
    1954 y 1 el título), y es nula justo para quien entró exento en una ronda posterior. Ningún equipo tiene más
    probabilidad de ganar una ronda que la anterior que juega."""
    series = gold.execute("""SELECT s.season, s.depth_from_finals, s.winner_abbr, s.loser_abbr
                             FROM fact_playoff_series s JOIN dim_season d USING (season)
                             WHERE d.season_complete AND s.season > 1947""").fetchall()
    plays = defaultdict(set)   # (temporada, distancia a la Final) → equipos que juegan esa ronda
    for season, depth, winner, loser in series:
        plays[season, depth] |= {winner, loser}
    for season in sorted({s for s, *_ in series}):
        body = _odds(client, f"/playoffs/{season}/odds")
        depths = [r["depth_from_finals"] for r in body["rounds"]]
        assert depths == list(range(depths[0], -1, -1)) and depths[0] <= 3, (season, depths)
        for i, d in enumerate(depths):
            advance = 1 if d == 0 else len(plays[season, d] & plays[season, d - 1])
            assert sum(t["p_win"][i] or 0 for t in body["teams"]) == pytest.approx(advance, abs=1e-3), (season, d)
        for t in body["teams"]:
            first = max(d for d in depths if t["team_abbr"] in plays[season, d])
            assert [p is None for p in t["p_win"]] == [d > first for d in depths], (season, t)
            played = [p for p in t["p_win"] if p is not None]
            assert all(b <= a + 1e-9 for a, b in pairwise(played)), (season, t)


def test_odds_2016_and_the_2018_western_finals(client):
    start = _odds(client, "/playoffs/2016/odds")
    assert start["teams"][0]["team_abbr"] == "GSW" and start["teams"][0]["p_win"][-1] == pytest.approx(0.57, abs=0.02)
    assert start["cutoffs"][0]["game_date"] == "2016-04-16"
    # la Final de 2016: CLE, 1-3 abajo antes del partido 5
    final = _odds(client, "/playoffs/series/2016-R4-CLE-GSW/odds")
    assert len(final["games"]) == 7 and final["games"][4]["p_winner"] < 0.05
    # partido 6 de la final del Oeste de 2018 (HOU 3-2): con lo jugado hasta el día anterior
    g6 = _odds(client, "/playoffs/2018/odds", from_game="0041700316")
    assert g6["cutoff_date"] == "2018-05-26"
    p_finals = {t["team_abbr"]: t["p_win"][-2] for t in g6["teams"]}
    assert p_finals["HOU"] > 0.5 and p_finals["HOU"] + p_finals["GSW"] == pytest.approx(1, abs=1e-3)


def test_leaders_2016(client):
    pts = get(client, "/leaders/2016?stat=pts&limit=3")
    assert pts["min_games"] == 55 and pts["items"][0]["player_id"] == "curryst01"
    assert round(pts["items"][0]["value"], 1) == 30.1
    total = get(client, "/leaders/2023?stat=pts&per=total&limit=500")
    durant = next(i for i in total["items"] if i["player_id"] == "duranke01")
    assert durant["teams"] == ["BRK", "PHO"]
    assert all("TOT" not in i["teams"] for i in total["items"])
    # Harden empezó 2020-21 en Houston: el orden es cronológico, no por partidos jugados (8 HOU, 36 BRK)
    harden = get(client, "/leaders/2021?stat=pts&per=total&limit=500")["items"]
    assert next(i for i in harden if i["player_id"] == "hardeja01")["teams"] == ["HOU", "BRK"]
    stl = get(client, "/leaders/1960?stat=stl", 422)["detail"]  # no se registraban robos
    assert stl[0]["loc"] == ["query", "stat"] and "no se registraba" in stl[0]["msg"]
    get(client, "/leaders/1975?stat=fg3", 422)  # ni triples antes de 1980


def test_rate_leaders_need_minutes(client):
    """Playoffs de 2022: sin mínimo de minutos lideraba el BPM Aaron Holiday (+49,1 en 20 minutos)."""
    bpm = get(client, "/leaders/2022?stat=bpm&season_type=playoffs&limit=500")
    assert (bpm["min_games"], bpm["min_minutes"]) == (4, 60)
    assert all(i["mp"] >= 60 and i["g"] >= 4 for i in bpm["items"])
    assert "holidaa01" not in {i["player_id"] for i in bpm["items"]}
    assert get(client, "/leaders/2016?stat=per&limit=1")["min_minutes"] == 825


@pytest.mark.parametrize(("season", "minimum"), [
    (2016, 55), (2013, 55), (1968, 55),              # de 82 partidos, también si algún equipo jugó 81 (2013)
    (1999, 30), (2012, 42), (2020, 45), (2021, 45),  # cierres patronales y pandemia
    (1967, 53), (1962, 52), (1961, 52), (1947, 40),  # hasta 1967, el 65 % de 81, 80, 79 y 61
])
def test_leaders_minimum_follows_the_season_length(client, season, minimum):
    assert get(client, f"/leaders/{season}?stat=pts&limit=1")["min_games"] == minimum


@pytest.mark.parametrize(("stat", "leader", "value"), [
    ("usg_pct", "couside01", 0.354), ("ows", "curryst01", 13.8), ("dws", "millspa01", 6.0),
    ("on_court_plus_minus_per_100_poss", "greendr01", 18.5), ("efg_pct", "jordade01", 0.703),
    ("def_rtg", "whiteha01", 95.0), ("tov_pct", "morroan01", 0.046),  # aquí lidera el más bajo
])
def test_advanced_leaders_2016(client, stat, leader, value):
    first = get(client, f"/leaders/2016?stat={stat}&limit=1")["items"][0]
    assert (first["player_id"], first["value"]) == (leader, pytest.approx(value, abs=0.0005))


@pytest.mark.parametrize(("url", "order"), [
    ("/leaders/2023?stat=efg_pct&limit=2", ["poweldw01", "gaffoda01"]),                       # 73,23 % y 73,16 %
    ("/leaders/2004?stat=tov_pct&season_type=playoffs&limit=2", ["hartja01", "nowitdi01"]),   # 4,76 % y 4,82 %
])
def test_rounded_ties_do_not_change_the_leader(client, url, order):
    assert [(i["rank"], i["player_id"]) for i in get(client, url)["items"]] == list(enumerate(order, 1))


def test_no_bpm_without_minutes(client):
    """Nemanja Nedović, un partido y 0 minutos en los playoffs de 2014 (BPM de -1000 en la fuente); de Tyson Chandler en
    2020 sí vale el TS% de sus dos tiros libres."""
    def playoffs(player_id, season):
        return next(s for s in get(client, f"/players/{player_id}")["seasons"]
                    if (s["season"], s["season_type"]) == (season, "playoffs"))

    assert [playoffs("nedovne01", 2014)[c] for c in ("mp", "obpm", "dbpm", "bpm")] == [0, None, None, None]
    assert [playoffs("chandty01", 2020)[c] for c in ("mp", "bpm", "ts_pct")] == [0, None, 0]


@pytest.mark.parametrize("season", [1956, 1957])
def test_no_leaders_from_a_single_team(client, season):
    """Del TRB% de esos playoffs, la fuente solo trae a Minneapolis: Walter Dukes habría liderado a Bill Russell."""
    detail = get(client, f"/leaders/{season}?stat=trb_pct&season_type=playoffs", 422)["detail"]
    assert "de todos los jugadores" in detail[0]["msg"]


def test_rate_leaders_before_minutes_were_recorded(client):
    body = get(client, "/leaders/1950?stat=ts_pct&limit=1")
    assert body["total"] > 0 and body["min_minutes"] is None and body["min_games"] > 0


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["gold"].endswith("temporadas")


def test_leaders_work_in_every_season(client, gold):
    for (season,) in gold.execute("SELECT season FROM dim_season ORDER BY 1").fetchall():
        body = get(client, f"/leaders/{season}?stat=pts&limit=1")
        assert body["total"] > 0, season


# --- históricos (T-55) ----------------------------------------------------------------------------------------------
PHASES = ("regular", "playoffs")


@pytest.mark.parametrize(("url", "player_id", "value"), [
    # récords de jugadores retirados: no cambian con la temporada en curso
    ("regular/ast", "stockjo01", 15806), ("regular/stl", "stockjo01", 3265), ("regular/blk", "olajuha01", 3830),
    ("regular/trb", "chambwi01", 23924), ("regular/ft", "malonka01", 9787), ("regular/wins", "abdulka01", 1074),
    ("regular/double_doubles", "chambwi01", 964), ("playoffs/double_doubles", "duncati01", 164),
    ("playoffs/ast", "johnsma02", 2346), ("playoffs/trb", "russebi01", 4104), ("playoffs/blk", "duncati01", 568),
])
def test_career_records(client, url, player_id, value):
    first = get(client, f"/career-leaders/{url}?limit=1")["items"][0]
    assert (first["rank"], first["player_id"], first["value"]) == (1, player_id, value)


@pytest.mark.parametrize("season_type", PHASES)
def test_career_leaders_match_the_career_of_each_player(client, season_type):
    """La misma carrera en las dos páginas: los totales de los cinco primeros son los de la ficha del jugador."""
    careers = {}
    for stat in get(client, f"/career-leaders/{season_type}")["stats"]:
        name = stat["stat"]
        assert len(stat["items"]) == 5 and [i["rank"] for i in stat["items"]] == sorted(i["rank"] for i in stat["items"])
        # la ficha no los trae
        if name in ("wins", "fg2", "fg2a", "orb", "drb", "triple_doubles", "double_doubles"):
            continue
        for item in stat["items"]:
            player = item["player_id"]
            if player not in careers:
                careers[player] = next(c for c in get(client, f"/players/{player}")["career"]
                                       if c["season_type"] == season_type)
            assert (item["value"], item["g"]) == (careers[player][name], careers[player]["g"]), (name, player)


@pytest.mark.parametrize("season_type", PHASES)
def test_career_wins_never_exceed_the_games_with_box_score(client, season_type):
    """Con los errores de la fuente ya corregidos en Silver (T-54): Cedric Henderson salía con 10 victorias en 8 partidos, y
    a Marques Johnson le sobraban 10 en 1982 que tapaban 10 de los 12 que le faltan en 1985."""
    first = get(client, f"/career-leaders/{season_type}/wins?limit=500")
    wins = {i["player_id"]: i for i in first["items"]}
    for offset in range(500, first["total"], 500):
        page = get(client, f"/career-leaders/{season_type}/wins?limit=500&offset={offset}")
        wins.update({i["player_id"]: i for i in page["items"]})
    assert len(wins) == first["total"]
    assert [i for i in wins.values() if i["value"] + i["games_missing"] > i["g"]] == []
    # a los tres que más han ganado no les falta ninguno: el orden de arriba no depende de los partidos que no están
    assert [i["games_missing"] for i in first["items"][:3]] == [0, 0, 0]
    if season_type == "regular":
        # Dwight Jones y Ollie Johnson: una línea copiada que cabía en sus partidos; Don Henriksen: los 14 partidos anulados
        # de Baltimore en 1955, que tapaban los que sobran de Rochester. Clemon Johnson: la copia era la de George. Mychal y
        # Bernard Thompson, Ozell Jones: partidos apuntados a un compañero (y uno de Dwight Jones, al rival). Bobby Lewis: 78
        # partidos en 1970, los que cuadran con sus minutos, y no los 73 de sus totales. Marques Johnson: 12 partidos de
        # 1985 que no estaban en la fuente
        known = {"hendece01": (8, 0), "johnsma01": (376, 0), "jonesdw01": (344, 2), "johnsol01": (287, 1),
                 "henrido01": (25, 82), "johnscl01": (415, 1), "thompmy01": (562, 0), "thompbe01": (100, 0),
                 "jonesoz01": (35, 0), "lewisbo01": (96, 0)}
        assert {p: (wins[p]["value"], wins[p]["games_missing"]) for p in known} == known


def test_box_score_counts_fit_the_season_and_the_official_triple_doubles(gold):
    """Lo contado y lo dudoso nunca pasan de los partidos jugados, desde 1997 no hay dudas y hasta 1950, sin rebotes, no se
    cuentan dobles-dobles ni triples-dobles (tres constan con puntos y asistencias). Los triples-dobles contados son los oficiales desde 1962, menos uno arriba o abajo en 17 casos (Magic Johnson, 1988: 13 en los box scores y 12
    oficiales)."""
    from src.api.box_counts import COUNTS, box_counts_by

    for season_type in PHASES:
        too_many = " OR ".join(f"b.{c} + b.{c}_missing > s.g" for c in COUNTS)
        doubt = " OR ".join(f"b.{c}_missing > 0" for c in COUNTS)
        assert gold.execute(f"""
            SELECT s.player_id, s.season FROM ({box_counts_by('player_id, season')}) b
            JOIN fact_player_season s USING (player_id, season)
            WHERE s.season_type = ? AND s.is_season_total AND ({too_many} OR (s.season >= 1997 AND ({doubt})))""",
            [season_type] * 3).fetchall() == [], season_type
        early = gold.execute(f"""
            SELECT sum(wins) > 0, sum(double_doubles), sum(triple_doubles), sum(double_doubles_missing + triple_doubles_missing)
            FROM ({box_counts_by('season', 'season < 1951')})""", [season_type] * 2).fetchall()
        assert early == [(True, 0, 0, 0)], season_type
    differences = gold.execute(f"""
        SELECT b.triple_doubles - s.triple_doubles FROM ({box_counts_by('player_id, season')}) b
        JOIN fact_player_season s USING (player_id, season)
        WHERE s.season_type = ? AND s.is_season_total AND s.season >= 1962 AND b.triple_doubles <> s.triple_doubles""",
        ["regular"] * 3).fetchall()
    assert len(differences) <= 17 and {abs(d) for d, in differences} == {1}


def test_tiebreakers_are_not_in_the_season_totals(gold):
    """Sin los desempates de `TIEBREAKERS`, los equipos que los jugaron tienen justo los partidos que cuentan los totales."""
    from src.api.box_counts import TIEBREAKERS

    teams = gold.execute(f"""
        WITH teams AS (SELECT season, game_id, unnest([home_team_abbr, away_team_abbr]) AS team FROM fact_game
                       WHERE season_type = 'regular')
        SELECT t.season, t.team, count(*) - count(*) FILTER (WHERE t.game_id IN ({TIEBREAKERS})),
               (SELECT max(s.g) FROM fact_player_season s WHERE s.season = t.season AND s.team_abbr = t.team
                AND s.season_type = 'regular' AND s.stint > 0)
        FROM teams t GROUP BY t.season, t.team HAVING bool_or(t.game_id IN ({TIEBREAKERS}))""").fetchall()
    assert teams
    for season, team, games, most in teams:
        assert games == most, (season, team)


def test_the_aba_does_not_count(client):
    erving = next(i for i in get(client, "/career-leaders/regular/pts?limit=500")["items"] if i["player_id"] == "ervinju01")
    assert (erving["value"], erving["first_season"], erving["n_seasons"]) == (18364, 1977, 11)  # 30.026 con la ABA


@pytest.mark.parametrize(("url", "player_id", "season", "value"), [
    ("regular/pts", "chambwi01", 1962, 50.36), ("regular/ast", "stockjo01", 1990, 14.54),
    ("regular/stl", "roberal01", 1986, 3.67), ("regular/blk", "eatonma01", 1985, 5.56),
    ("regular/triple_doubles", "westbru01", 2017, 42), ("playoffs/triple_doubles", "jokicni01", 2023, 10),
    ("playoffs/pts", "westje01", 1965, 40.64),  # y no Jordan en 1986: 43,7 en solo 3 partidos
])
def test_season_records(client, url, player_id, season, value):
    first = get(client, f"/season-highs/{url}?limit=1")["items"][0]
    assert (first["rank"], first["player_id"], first["season"]) == (1, player_id, season)
    assert first["value"] == pytest.approx(value, abs=0.005)


@pytest.mark.parametrize("season_type", PHASES)
def test_season_highs_follow_the_leaders_of_each_season(client, season_type):
    """Mismo mínimo y mismo promedio que en /leaders: el mejor de cada temporada en la lista es su líder."""
    best = {}
    page = get(client, f"/season-highs/{season_type}/pts?limit=500")
    assert len(page["items"]) == page["total"] == 500
    for item in page["items"]:
        assert "TOT" not in item["teams"] and item["season"] < 2027
        best.setdefault(item["season"], item)
    assert len(best) > 60
    for season, item in best.items():
        leaders = get(client, f"/leaders/{season}?stat=pts&season_type={season_type}&limit=1")
        leader = leaders["items"][0]
        assert item["g"] >= leaders["min_games"]
        assert (item["player_id"], item["teams"]) == (leader["player_id"], leader["teams"]), season
        assert item["value"] == pytest.approx(leader["value"])


@pytest.mark.parametrize(("url", "expected"), [
    ("regular/pts", ("chambwi01", 100, "1962-03-02", "NYK", 169, 147)),
    ("regular/trb", ("chambwi01", 55, "1960-11-24", "BOS", 129, 132)),
    ("regular/ast", ("skilesc01", 30, "1990-12-30", "DEN", 155, 116)),
    ("regular/blk", ("smithel01", 17, "1973-10-28", "POR", 111, 98)),
    ("playoffs/pts", ("jordami01", 63, "1986-04-20", "BOS", 131, 135)),
])
def test_game_records(client, url, expected):
    first = get(client, f"/game-highs/{url}?limit=1")["items"][0]
    assert tuple(first[f] for f in ("player_id", "value", "game_date", "opp_team_abbr", "team_pts", "opp_pts")) == expected
    game = get(client, f"/games/{first['game_id']}")
    assert game["game_date"][:10] == expected[2]


@pytest.mark.parametrize("season_type", PHASES)
def test_game_highs_are_whole_lists_and_never_exceed_the_season(client, gold, season_type):
    names = ("pts", "fg", "fg3", "ft", "trb", "ast", "stl", "blk")
    totals = {(p, s): dict(zip(names, v, strict=True)) for p, s, *v in gold.execute(
        f"SELECT player_id, season, {', '.join(names)} FROM fact_player_season WHERE season_type = ? AND is_season_total",
        [season_type]).fetchall()}
    for name in names:
        page = get(client, f"/game-highs/{season_type}/{name}?limit=500")
        assert len(page["items"]) == page["total"] == 500
        last = page["items"][-1]["value"]  # con las que empatan y no caben, están todas las de ese valor
        same = gold.execute(f"SELECT game_id, player_id FROM fact_player_game WHERE season_type = ? "
                            f"AND player_id IS NOT NULL AND {name} = ?", [season_type, last]).fetchall()
        assert sum(i["value"] == last for i in page["items"]) + page["tied_after"] == len(same)
        assert all(i["win"] == (i["team_pts"] > i["opp_pts"]) for i in page["items"])
        for i in page["items"]:
            total = totals.get((i["player_id"], i["season"]), {}).get(name)
            assert i["season"] == 2027 or total is None or i["value"] <= total, i  # los totales de 2027, por detrás


def test_no_wrong_marks_in_the_game_highs(client, gold):
    """Una marca es falsa si al jugador le sobra algo sobre su total oficial de la temporada y solo cabe en ese partido (sin
    quedarse con menos intentos que aciertos). No sale ninguna: Silver las anula (box_score_corrections.csv)."""
    from src.api.routes.career_leaders import TOTALS
    from src.api.routes.game_highs import STATS

    made = {"fga": "b.fg", "fg2a": "b.fg - coalesce(b.fg3, 0)", "fg3a": "b.fg3", "fta": "b.ft"}
    for stat, (value, *_) in STATS.items():
        if stat == "plus_minus":
            continue
        for season_type in PHASES:
            wrong = {tuple(r) for r in gold.execute(f"""
                WITH marks AS (
                    SELECT b.game_id, b.player_id, b.season, {value} AS value, {made.get(stat, 0)} AS least,
                           sum({value}) OVER w AS total, count(*) OVER w AS g
                    FROM fact_player_game b WHERE b.season_type = ? WINDOW w AS (PARTITION BY b.player_id, b.season)
                ), fits AS (
                    SELECT m.game_id, m.player_id, count(*) OVER (PARTITION BY m.player_id, m.season) AS games
                    FROM marks m JOIN fact_player_season s USING (player_id, season) JOIN dim_season d USING (season)
                    WHERE s.season_type = ? AND s.is_season_total AND d.season_complete AND m.g <= s.g
                      AND m.total - ({TOTALS[stat]}) >= 2 AND m.value - (m.total - ({TOTALS[stat]})) >= m.least)
                SELECT game_id, player_id FROM fits WHERE games = 1""", [season_type, season_type]).fetchall()}
            listed = {(i["game_id"], i["player_id"])
                      for i in get(client, f"/game-highs/{season_type}/{stat}?limit=500")["items"]}
            assert not listed & wrong, stat


def test_game_highs_complete_since(gold):
    """`complete_since` es la primera temporada de cada fase desde la que todos los años hay como mucho dos partidos sin la
    estadística (de los que hay en Gold, tengan o no box score) y los box scores suman entre el 97 y el 102 % de los totales.
    Los tiros de dos intentados, además, desde 1980 solo se saben si constan los triples intentados."""
    from src.api.routes.career_leaders import TOTALS
    from src.api.routes.game_highs import STATS

    can_be_zero = {"blk", "fg3", "fg3a"}  # hay partidos sin un solo tapón o, al principio, sin triples
    threes_since = dict(zip(PHASES, STATS["fg3a"][1:], strict=True))
    for stat, (value, *expected) in STATS.items():
        for season_type, since in zip(PHASES, expected, strict=True):
            empty = dict(gold.execute(f"""
                SELECT g.season, count(*) FILTER (WHERE coalesce(b.best, 0) = 0)
                FROM fact_game g JOIN dim_season d USING (season) LEFT JOIN (
                    SELECT b.game_id, max(abs({value})) AS best FROM fact_player_game b GROUP BY b.game_id) b USING (game_id)
                WHERE d.season_complete AND g.season_type = ? GROUP BY g.season""", [season_type]).fetchall())
            shares = dict.fromkeys(empty, 1.0) if stat == "plus_minus" else dict(gold.execute(f"""
                SELECT season, played / total FROM (
                    SELECT b.season, sum({value}) AS played FROM fact_player_game b WHERE b.season_type = ? GROUP BY b.season)
                JOIN (SELECT s.season, sum({TOTALS[stat]}) AS total FROM fact_player_season s
                      WHERE s.is_season_total AND s.season_type = ? GROUP BY s.season) USING (season)
                WHERE total > 0""", [season_type, season_type]).fetchall())
            first = None
            for season in sorted(empty, reverse=True):
                if (stat not in can_be_zero and empty[season] > 2) or not 0.97 <= (shares.get(season) or 0) <= 1.02:
                    break
                first = season
            if stat == "fg2a" and threes_since[season_type] > 1980:
                first = max(first, threes_since[season_type])
            assert first == since, (stat, season_type)


# --- franquicias ----------------------------------------------------------------------------------------------------
def test_franchises_share_every_title(client, gold):
    franchises = get(client, "/franchises")
    assert [f["active"] for f in franchises] == [True] * 30 + [False] * 15
    for key, depth in (("championships", 0), ("conference_titles", 1)):
        winners = gold.execute("SELECT season FROM fact_playoff_series WHERE depth_from_finals = ? ORDER BY 1", [depth]).fetchall()
        assert sorted(s for f in franchises for s in f[key]) == [s for s, in winners], key
    titles = {f["team_abbr"]: len(f["championships"]) for f in franchises}
    assert {a: titles[a] for a in ("BOS", "LAL", "GSW", "CHI", "SAS", "DET", "PHI", "OKC", "ATL", "SAC", "BLB")} == {
        "BOS": 18, "LAL": 17, "GSW": 7, "CHI": 6, "SAS": 5, "DET": 3, "PHI": 3, "OKC": 2, "ATL": 1, "SAC": 1, "BLB": 1}
    names = {f["team_abbr"]: [n["team_name"] for n in f["names"]] for f in franchises}
    assert names["GSW"] == ["Philadelphia Warriors", "San Francisco Warriors", "Golden State Warriors"]
    assert names["CHO"] == ["Charlotte Hornets", "Charlotte Bobcats", "Charlotte Hornets"]      # sin equipo en 2003 y 2004


def test_franchise_seasons_agree_with_each_team_page(client):
    thunder = get(client, "/franchises/SEA")
    assert (thunder["team_abbr"], len(thunder["seasons"])) == ("OKC", thunder["n_seasons"])
    for season, abbr in ((2025, "OKC"), (2005, "SEA"), (1979, "SEA"), (1968, "SEA")):
        line = next(s for s in thunder["seasons"] if s["season"] == season)
        team = get(client, f"/teams/{abbr}/{season}")
        assert (line["team_abbr"], line["w"], line["l"]) == (abbr, team["regular"]["w"], team["regular"]["l"])
        assert line["last_series"] == (team["series"][-1] if team["series"] else None)


def test_every_award_is_in_the_franchises_of_its_teams(client, gold):
    """Cada premio, quinteto y All-Star sale en todas las franquicias de sus equipos, y en ninguna otra."""
    found: dict[tuple, set[str]] = {}
    teams: dict[tuple, list[str]] = {}
    franchise_of = dict(gold.execute("""SELECT DISTINCT t.team_abbr, f.current_abbr
                                        FROM dim_team_season t JOIN dim_franchise f USING (franchise_id)""").fetchall())
    for f in get(client, "/franchises"):
        for a in get(client, f"/franchises/{f['team_abbr']}")["awards"]:
            key = (a["season"], a["kind"], a["team_number"], a["player_id"])
            assert f["team_abbr"] not in found.setdefault(key, set()), key
            found[key].add(f["team_abbr"])
            teams[key] = a["teams"]
    assert all(found[k] == {franchise_of[t] for t in teams[k]} for k in found)
    total = gold.execute("""SELECT (SELECT count(*) FROM fact_award_vote WHERE winner) + (SELECT count(*) FROM fact_finals_mvp)
                            + (SELECT count(*) FROM fact_all_league) + (SELECT count(*) FROM fact_all_star)""").fetchone()[0]
    assert len(found) == total
    assert found[2001, "dpoy", None, "mutomdi01"] == {"ATL", "PHI"} and found[2001, "all_star", None, "mutomdi01"] == {"ATL"}


@pytest.mark.parametrize(("url", "expected"), [
    ("LAL/leaders/regular/pts", [("Kobe Bryant", 33643), ("Jerry West", 25192), ("Kareem Abdul-Jabbar", 24176)]),
    ("CHI/leaders/regular/pts", [("Michael Jordan", 29277), ("Scottie Pippen", 15123), ("Bob Love", 12623)]),
    ("OKC/leaders/regular/ast", [("Gary Payton", 7384), ("Russell Westbrook", 6897), ("Nate McMillan", 4893)]),
    ("LAL/leaders/playoffs/ast", [("Magic Johnson", 2346), ("Kobe Bryant", 1040), ("Jerry West", 970)]),
    ("SAS/leaders/regular/wins", [("Tim Duncan", 1001)]),
])
def test_franchise_leaders(client, url, expected):
    items = get(client, f"/franchises/{url}?limit={len(expected)}")["items"]
    assert [(i["player_name"], i["value"]) for i in items] == expected


@pytest.mark.parametrize("season_type", PHASES)
def test_franchise_totals_add_up_to_the_career(gold, season_type):
    """Lo que hizo cada jugador con cada franquicia suma su carrera, en los totales y en lo que se cuenta en los box scores."""
    from src.api.routes.career_leaders import STATS, leaders

    everyone = 10_000
    added: dict[tuple[str, str], float] = {}
    for key, in gold.execute("SELECT franchise_id FROM dim_franchise").fetchall():
        for page in leaders(gold, STATS, season_type, everyone, franchise_id=key):
            for i in page["items"]:
                added[page["stat"], i["player_id"]] = added.get((page["stat"], i["player_id"]), 0) + i["value"]
    career = {(p["stat"], i["player_id"]): i["value"] for p in leaders(gold, STATS, season_type, everyone) for i in p["items"]}
    assert {k: (v, career.get(k)) for k, v in added.items() if v != career.get(k)} == {}
    assert added.keys() == career.keys()
