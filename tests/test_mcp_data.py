"""Tests del servidor MCP (T-23) contra el Gold real: preguntas de verdad y tamaño de las respuestas."""
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

import pytest
from fastmcp import Client

from src.agent.evaluation import CASES
from src.api.routes.odds import ODDS_FILE
from src.common import paths
from src.mcp_server.server import TOOLS, create_server

pytestmark = pytest.mark.data
# el caso más largo que se ha encontrado de cada herramienta; el draft de 1970, con sus 19 rondas, es la excepción: por eso se
# puede pedir una sola ronda
LONGEST = {
    "search_player": {"name": "john", "limit": 25},
    "player_profile": {"player_id": "jamesle01"},
    "player_career": {"player_id": "jamesle01"},
    "player_season_stats": {"player_id": "jonesbo02", "season": 2008},
    "games_on_date": {"date": "2020-01-20"},
    "game_box_score": {"game_id": "0022100597"},
    "champions": {},
    "season_standings": {"season": 2016},
    "team_season": {"team_abbr": "BOS", "season": 2022},
    "season_leaders": {"season": 2023, "stat": "net_plus_minus_per_100_poss", "limit": 50},
    "playoff_bracket": {"season": 1984},
    "playoff_series": {"series_id": "2021-R2-LAC-UTA"},
    "award_winners": {"award": "roy"},
    "season_selections": {"kind": "all_star", "season": 1973},
    "draft": {"year": 1984, "round_number": 1},
    "career_leaders": {"stat": "pts", "limit": 50},
    "season_records": {"stat": "fg2", "limit": 50},
    "game_records": {"stat": "fg2", "limit": 50},
    "franchises": {},
    "franchise_history": {"team_abbr": "LAL"},
    "franchise_awards": {"team_abbr": "LAL", "award": "all_nba"},
    "search_notes": {"topic": "desde cuándo se registra cada estadística, premios y temporadas"},
}
MAX_CHARACTERS = 15_000  # unos 5.000 tokens


@pytest.fixture(scope="module")
def ask():
    """Varias preguntas a un mismo servidor: devuelve la función que las hace y sus respuestas, como texto y como JSON."""
    if not paths.GOLD_DB.exists():
        pytest.skip("Gold no construido: ejecuta python -m src.pipeline")
    server = create_server(paths.GOLD_DB)

    async def run(calls):
        async with Client(server) as client:
            return [await client.call_tool(tool, arguments, raise_on_error=False) for tool, arguments in calls]

    return lambda *calls: asyncio.run(run(calls))


def test_questions_of_the_product(ask):
    blocks, career, finals, draft = (r.structured_content for r in ask(
        ("season_leaders", {"season": 1994, "stat": "blk", "season_type": "playoffs"}),
        ("player_career", {"player_id": "jordami01", "season_type": "playoffs"}),
        ("playoff_series", {"series_id": "1998-R4-CHI-UTA"}),
        ("draft", {"year": 2014, "round_number": 2})))
    # «¿Quién lideró en tapones los playoffs de 1994?» (docs/producto.md, F5)
    assert (blocks["items"][0]["player_name"], blocks["items"][0]["value"]) == ("Dikembe Mutombo", 5.75)
    # Jordan: 13 temporadas de playoffs, 5.987 puntos en 179 partidos
    assert (len(career["seasons"]), career["career"]["g"], career["career"]["pts"]) == (13, 179, 5987)
    assert [g["series_game_number"] for g in finals["games"]] == [1, 2, 3, 4, 5, 6]
    assert finals["teams"][0]["players"][0]["player_name"] == "Michael Jordan"
    assert next(p["player_id"] for p in draft["picks"] if p["overall_pick"] == 41) == "jokicni01"


def test_what_a_model_could_tell_wrongly(ask):
    """Salvedades que tienen que llegar en la respuesta, no solo en la documentación."""
    west, indiana, unloaded, current, tie = ask(
        ("game_box_score", {"game_id": "0046400321"}),
        ("game_box_score", {"game_id": "0049400062"}),
        ("games_on_date", {"date": "2099-01-01"}),
        ("player_season_stats", {"player_id": "jamesle01", "season": 2027}),
        ("season_leaders", {"season": 1995, "stat": "drb_pct", "limit": 2}))
    # la fuente da a Jerry West 49 puntos en 0 minutos: no se apuntaron
    assert [(p["pts"], p["minutes"]) for p in west.structured_content["players"] if p["player_name"] == "Jerry West"] == [(49, None)]
    # Indiana, 0 robos en un partido de los playoffs de 1995: son reales
    assert {t["team_abbr"]: t["stl"] for t in indiana.structured_content["teams"]}["IND"] == 0
    assert unloaded.is_error and "último día con partidos cargados" in unloaded.content[0].text
    assert current.structured_content["season_complete"] is (2027 <= paths.LAST_COMPLETE_SEASON)
    assert [p["rank"] for p in tie.structured_content["items"]] == [1, 1]


def test_every_answer_fits_in_the_context_of_a_model(ask):
    # playoff_odds depende de la salida del simulador, que puede no estar
    assert set(LONGEST) == {t.__name__ for t in TOOLS} - {"playoff_odds"}
    answers = dict(zip(LONGEST, ask(*LONGEST.items()), strict=True))
    assert [tool for tool, r in answers.items() if r.is_error] == []
    sizes = {tool: len(r.content[0].text) for tool, r in answers.items()}
    assert {tool: size for tool, size in sizes.items() if size > MAX_CHARACTERS} == {}


def test_the_answers_of_the_agent_exam_are_in_the_data(ask):
    """Las respuestas que se esperan del agente (src/agent/evaluation.py) salen de una consulta. La del simulador, solo si
    está su salida: si falla al regenerarlo, hay que poner en el examen la probabilidad nueva."""
    simulated = (Path(os.environ.get("NBA_CORTEX_ML_DIR") or paths.DATA_DIR / "ml") / ODDS_FILE).exists()
    cases = [c for c in CASES if c.source and (simulated or c.source[0] != "playoff_odds")]
    assert len(cases) >= 15
    for case, r in zip(cases, ask(*(c.source[:2] for c in cases)), strict=True):
        assert not r.is_error and re.search(case.source[2], r.content[0].text), case.name


def test_every_traded_season_has_its_teams(gold):
    """player_career nombra los equipos de cada temporada: la fila TOT nunca va sola."""
    alone = gold.execute("""SELECT player_id, season, season_type FROM fact_player_season GROUP BY ALL
                            HAVING count(*) FILTER (WHERE team_abbr <> 'TOT') = 0""").fetchall()
    assert alone == []
