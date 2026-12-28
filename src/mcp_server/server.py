"""Servidor MCP de NBA Cortex (T-23): las consultas de la API como herramientas de solo lectura para un LLM.

Cada herramienta llama a la API (`src/api`) dentro del mismo proceso, sin red: hereda su SQL parametrizado, su lista
cerrada de estadísticas, su validación y Gold en solo lectura. Aquí no hay SQL, ni ninguna herramienta que lo reciba.
Lo que añade es lo que necesita un modelo: argumentos tipados y descritos, respuestas recortadas para que quepan en su
contexto (sin los ID internos ni la paginación, y con cuatro decimales) y errores que explican cómo corregir la
llamada. Lista de herramientas: docs/contratos_api.md.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx2
from fastmcp import Context, FastMCP
from fastmcp.exceptions import NotFoundError, ToolError, ValidationError
from fastmcp.server.lifespan import lifespan
from fastmcp.server.middleware import Middleware
from pydantic import Field
from pydantic import ValidationError as PydanticValidationError

from src.api.main import PREFIX, create_app
from src.api.routes.games import IsoDate
from src.api.routes.leaders import Stat
from src.api.schemas import AwardCode, SelectionKind

INSTRUCTIONS = """\
Estadísticas históricas de la NBA y la BAA desde la temporada 1946-47 (sin la ABA).

- `season` es siempre el año en que acaba la temporada: 2016 es la 2015-16. Con `season_complete: false` la temporada
  está en curso y sus datos son parciales: dilo.
- `null` significa que el dato no se registró en esa época o no consta, nunca cero. Robos y tapones existen desde 1974,
  las pérdidas desde 1978, los triples desde 1980 y el +/- desde 1997.
- Los porcentajes van en escala decimal (0.453 es el 45,3 %).
- Temporada regular y playoffs van siempre por separado: di de cuál hablas.
- Los equipos son abreviaturas de Basketball-Reference de esa temporada (los Lakers de Minneapolis son MNL). Un
  jugador traspasado tiene una fila `TOT` con la temporada completa y otra por equipo.
- `from_season` cuenta en algunos jugadores sus años en la ABA (1968 a 1976), de los que no hay estadísticas.
- Las herramientas de jugador piden un `player_id`: búscalo antes con `search_player`, no lo inventes. Igual con
  `series_id` (en `playoff_bracket` o `team_season`) y `game_id` (en `games_on_date` o `playoff_series`).
- Responde solo con lo que devuelvan las herramientas. Si ninguna da el dato (récords de un partido, clasificaciones
  de toda la historia, contratos…), dilo en vez de completarlo de memoria.
"""

# Salvedades que van en la respuesta (`note`), solo cuando se aplican: el modelo las tiene delante al redactar.
# En el box score de un partido la fuente pone 0 en parte de lo que no se registró (T-54; playoff_series ya da null).
# Última temporada en la que pasa: en los minutos, 1996; en una estadística de todo un equipo, 1983 (desde 1984 no hay
# equipos a 0, salvo casos sueltos que son reales: Indiana, 0 robos en un partido de los playoffs de 1995)
NO_MINUTES_UNTIL, TEAM_ZEROS_UNTIL = 1996, 1983
NO_MINUTES = "Si un jugador tiene puntos y 0 minutos, es que sus minutos no se registraron."
TEAM_ZEROS = ("Si todo un equipo está a 0 en tiros intentados, rebotes, asistencias, robos, pérdidas o faltas (en tapones, "
              "si tampoco tiene robos), lo más probable es que esa estadística no se registrara en este partido: no lo "
              "des por un cero real.")
FIRST_OFFICIAL_ROOKIE = 1953
EARLY_ROOKIES = ("Los mejores novatos de antes de 1953 son los que recoge Basketball-Reference: la NBA todavía no entregaba "
                 "ese premio.")
ROUND_ROBIN = ("Round Robin fue una liguilla de dos grupos de tres: su probabilidad es la de pasar de fase (los dos primeros "
               "de cada grupo), no la de ganar el grupo.")
MISSING_ROOKIES_SEASON = 1989
MISSING_ROOKIES = "Falta el segundo quinteto de esta temporada: existió, pero no está en los datos."

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}

# ID que ninguna herramienta acepta: solo ocuparían contexto
INTERNAL_IDS = {"franchise_id", "nba_person_id"}
# lo que cabe en una línea por temporada; el detalle completo de una, en player_season_stats
CAREER_COLUMNS = ("age", "g", "mp_per_g", "pts_per_g", "trb_per_g", "ast_per_g", "stl_per_g", "blk_per_g", "fg_pct",
                  "fg3_pct", "ft_pct", "ts_pct", "per", "ws", "bpm", "vorp")

Season = Annotated[int, Field(ge=1947, le=2100, description="Año en que acaba la temporada (2016 = 2015-16)")]
PlayerId = Annotated[str, Field(pattern=r"^[a-z.'-]{1,12}\d{2}$",
                                description="ID del jugador, de search_player (jamesle01)")]
GameId = Annotated[str, Field(pattern=r"^\d{10}$",
                              description="ID del partido, de games_on_date o playoff_series (0041500407)")]
SeriesId = Annotated[str, Field(pattern=r"^\d{4}-(R\d|RR)-[A-Z0-9]{2,4}-[A-Z0-9]{2,4}$",
                                description="ID de la serie, de playoff_bracket o team_season (2016-R4-CLE-GSW)")]
TeamAbbr = Annotated[str, Field(pattern=r"^[A-Za-z]{2,4}$",
                                description="Abreviatura de Basketball-Reference en esa temporada (GSW, BRK, CHO)")]
SeasonType = Annotated[Literal["regular", "playoffs"], Field(description="Temporada regular o playoffs")]


def slim(value: Any) -> Any:
    """La respuesta de la API sin los ID internos y con los decimales justos: ocupa bastante menos contexto."""
    if isinstance(value, dict):
        return {k: slim(v) for k, v in value.items() if k not in INTERNAL_IDS}
    if isinstance(value, list):
        return [slim(v) for v in value]
    return round(value, 4) if isinstance(value, float) else value


def pick(row: dict[str, Any], *columns: str) -> dict[str, Any]:
    return {c: row[c] for c in columns}


def error_text(response: httpx2.Response) -> str:
    """El motivo del error de la API. De un 500 no se cuenta nada: no es culpa de los argumentos."""
    if response.status_code == 500:
        return "Error interno al consultar los datos"
    detail = response.json()["detail"]
    if isinstance(detail, str):
        return detail
    return "; ".join(e["msg"] for e in detail)  # sin el nombre del parámetro: aquí puede llamarse de otra forma


class ShortArgumentErrors(Middleware):
    """Una llamada mal hecha: qué argumento falla y por qué, sin repetir nada de lo que se envió. El mensaje de Pydantic
    copia nombres y valores: serviría para colar instrucciones en la respuesta de una herramienta, y crece con ellos."""

    async def on_call_tool(self, context, call_next):
        try:
            return await call_next(context)
        except NotFoundError:
            raise ToolError("No existe esa herramienta") from None
        except ValidationError as error:
            cause = error.__cause__
            errors = cause.errors(include_url=False, include_input=False, include_context=False) \
                if isinstance(cause, PydanticValidationError) else []
            known = [e for e in errors if e["type"] != "unexpected_keyword_argument"]
            reasons = [": ".join([*map(str, e["loc"][:1]), e["msg"]]) for e in known]
            if len(known) < len(errors):
                reasons.append("hay argumentos que esta herramienta no admite")
            raise ToolError(f"Argumentos no válidos. {'; '.join(reasons)}".strip()) from None


async def fetch(ctx: Context, path: str, **params: Any) -> dict[str, Any]:
    """GET a la API; los errores vuelven al modelo como ToolError, para que corrija la llamada."""
    api: httpx2.AsyncClient = ctx.lifespan_context["api"]
    response = await api.get(PREFIX + path, params={k: v for k, v in params.items() if v is not None})
    if response.status_code != 200:
        raise ToolError(error_text(response))
    return slim(response.json())


def has_early_rookie(awards: list[dict[str, Any]]) -> bool:
    return any(a["award"] == "roy" and a["season"] < FIRST_OFFICIAL_ROOKIE for a in awards)


async def is_complete(ctx: Context, season: int) -> bool:
    return (await fetch(ctx, f"/seasons/{season}"))["season_complete"]


# --- jugadores ------------------------------------------------------------------------------------------------------
async def search_player(
        ctx: Context,
        name: Annotated[str, Field(min_length=2, max_length=60, description="Nombre o parte de él (lillard, jr smith)")],
        limit: Annotated[int, Field(ge=1, le=25)] = 10) -> dict[str, Any]:
    """Busca jugadores por nombre (sin distinguir mayúsculas ni acentos) y devuelve su `player_id`, posición y primera
    y última temporada. Úsala siempre antes de las demás herramientas de jugador. Si varios coinciden, distínguelos por
    sus temporadas. `total`: cuántos coinciden en total."""
    return await fetch(ctx, "/players", q=name, limit=limit)


async def player_profile(ctx: Context, player_id: PlayerId) -> dict[str, Any]:
    """Ficha y palmarés de un jugador: nacimiento, altura (pulgadas), peso (libras), universidad, draft, votaciones de
    premios en las que recibió votos (`awards`, con su cuota de voto; `winner` si lo ganó), quintetos (`all_league`), All-Star, MVP de las
    Finales y anillos (`championships`). Puede faltar algún anillo de quien no jugó en esos playoffs: solo constan desde
    1997, y los inactivos, de 2007 a 2023. Sin estadísticas: están en player_career y player_season_stats."""
    detail = await fetch(ctx, f"/players/{player_id}")
    note = {"note": EARLY_ROOKIES} if has_early_rookie(detail["awards"]) else {}
    return {**note, **{k: v for k, v in detail.items() if k not in ("seasons", "career")}}


async def player_career(ctx: Context, player_id: PlayerId, season_type: SeasonType = "regular") -> dict[str, Any]:
    """Carrera de un jugador: sus totales, promedios y avanzadas (`career`) y una línea por temporada con los promedios
    principales (`seasons`; `teams`, sus equipos en orden). Regular y playoffs, por separado. Cada dato de `career` cuenta
    solo las temporadas en las que se registró: si en `seasons` sale null en algunas, di desde cuándo es (los tapones de
    Kareem Abdul-Jabbar, desde 1974). Con `season_complete: false`, la última temporada está en curso y cuenta lo jugado
    hasta ahora. Para todas las estadísticas de una temporada, player_season_stats."""
    detail = await fetch(ctx, f"/players/{player_id}")
    rows = [s for s in detail["seasons"] if s["season_type"] == season_type]
    if not rows:
        raise ToolError(f"{detail['player_name']} no tiene estadísticas de {season_type}")
    teams: dict[int, list[str]] = {}
    for s in rows:  # las de un traspasado: la fila TOT y luego sus equipos, en orden
        if s["team_abbr"] != "TOT":
            teams.setdefault(s["season"], []).append(s["team_abbr"])
    return {**pick(detail, "player_id", "player_name"), "season_complete": await is_complete(ctx, rows[-1]["season"]),
            "career": next(c for c in detail["career"] if c["season_type"] == season_type),
            "seasons": [{"season": s["season"], "teams": teams[s["season"]], **pick(s, *CAREER_COLUMNS)}
                        for s in rows if s["is_season_total"]]}


async def player_season_stats(ctx: Context, player_id: PlayerId, season: Season,
                              season_type: SeasonType = "regular") -> dict[str, Any]:
    """Todas las estadísticas de un jugador en una temporada: totales, promedios por partido (`_per_g`), porcentajes y
    avanzadas (PER, TS%, USG%, ratings, Win Shares, BPM, VORP, +/- en pista y On-Off por 100 posesiones). `rows` tiene
    una fila; si lo traspasaron, primero la temporada completa (`TOT`) y luego una por equipo."""
    detail = await fetch(ctx, f"/players/{player_id}")
    rows = [s for s in detail["seasons"] if s["season_type"] == season_type]
    found = [s for s in rows if s["season"] == season]
    if not found:
        played = ", ".join(str(s["season"]) for s in rows if s["is_season_total"]) or "ninguna"
        raise ToolError(f"{detail['player_name']} no tiene estadísticas de {season_type} en {season}. "
                        f"Temporadas con datos: {played}")
    return {**pick(detail, "player_id", "player_name"), "season_complete": await is_complete(ctx, season), "rows": found}


# --- partidos -------------------------------------------------------------------------------------------------------
async def games_on_date(
        ctx: Context,
        date: Annotated[IsoDate, Field(description="Día del partido en Estados Unidos, AAAA-MM-DD (2016-06-19)")],
) -> dict[str, Any]:
    """Partidos de un día con su marcador, su `game_id` y, en playoffs, su `series_id`. Si no hubo ninguno, los días con
    partidos anterior y siguiente (`nearest_days`). De un día posterior al último con datos no se sabe si hubo partidos:
    da error con la fecha de ese último día."""
    day = await fetch(ctx, "/games", date=date.isoformat(), limit=500)
    if day["items"]:
        return day
    nearest = await fetch(ctx, "/games/adjacent-days", date=date.isoformat())
    if nearest["next"] is None:
        raise ToolError(f"Todavía no hay datos del {date}: el último día con partidos cargados es el {nearest['previous']}")
    return {**day, "nearest_days": pick(nearest, "previous", "next")}


async def game_box_score(ctx: Context, game_id: GameId) -> dict[str, Any]:
    """Un partido: marcador, estadísticas de los dos equipos (`teams`) y de cada jugador (`players`), y quién no jugó
    (`absences`, desde 1997) y por qué, si consta (`reason`). `players` vacío: no constan las estadísticas individuales
    (pasa en muchos hasta 1954), aunque puede haber las de equipo. En los partidos antiguos trae un aviso (`note`) sobre
    los ceros: tenlo en cuenta."""
    game = await fetch(ctx, f"/games/{game_id}")
    notes = [text for text, until in ((NO_MINUTES, NO_MINUTES_UNTIL), (TEAM_ZEROS, TEAM_ZEROS_UNTIL))
             if game["season"] <= until]
    return {"note": " ".join(notes), **game} if notes else game


# --- temporadas y equipos -------------------------------------------------------------------------------------------
async def champions(ctx: Context) -> dict[str, Any]:
    """Campeón, subcampeón y resultado de la final de todas las temporadas, de la más reciente a la primera. Los equipos
    son la abreviatura de su época: para contar títulos de una franquicia suma las de sus nombres anteriores (Lakers:
    LAL y MNL)."""
    seasons = await fetch(ctx, "/seasons", limit=500)
    return {"seasons": [pick(s, "season", "champion_abbr", "runner_up_abbr", "finals_result", "season_complete")
                        for s in seasons["items"]]}


async def season_standings(ctx: Context, season: Season) -> dict[str, Any]:
    """Clasificación de la temporada regular: cada equipo con su nombre, conferencia, división, puestos, balance, SRS y
    si jugó los playoffs, por puesto en la liga. Sirve también para saber la abreviatura de un equipo esa temporada."""
    return await fetch(ctx, f"/seasons/{season}")


async def team_season(ctx: Context, team_abbr: TeamAbbr, season: Season) -> dict[str, Any]:
    """Un equipo en una temporada: balance y ratings en la regular y en los playoffs, plantilla con los promedios de cada
    jugador (`roster`, una fila por tipo de temporada) y sus series de playoffs con su `series_id`."""
    return await fetch(ctx, f"/teams/{team_abbr}/{season}")


async def season_leaders(
        ctx: Context, season: Season,
        stat: Annotated[Stat, Field(description="Estadística: de conteo (pts, trb, ast, stl, blk…) o avanzada (per, "
                                                "ts_pct, ws, bpm…). net_plus_minus_per_100_poss es el On-Off")],
        per: Annotated[Literal["game", "total"], Field(description="Promedio por partido o total de la temporada; solo "
                                                                   "para las de conteo")] = "game",
        season_type: SeasonType = "regular",
        limit: Annotated[int, Field(ge=1, le=50)] = 10) -> dict[str, Any]:
    """Líderes de la liga en una estadística en una temporada regular o en unos playoffs. Los promedios y las tasas
    exigen un mínimo de partidos (`min_games`) y, las tasas, también de minutos (`min_minutes`, salvo hasta 1951, cuando no
    se registraban; en el On-Off de playoffs, además `min_off_minutes`). Son criterios de NBA Cortex, que cambian con los
    partidos de cada temporada (55 en las de 82): el líder oficial puede ser otro. En def_rtg y tov_pct lidera el valor más
    bajo (`ascending`). Puede haber varios empatados con `rank` 1: nómbralos a todos, y no pidas `limit` 1 para saber
    quién lideró."""
    leaders = await fetch(ctx, f"/leaders/{season}", stat=stat.value, per=per, season_type=season_type, limit=limit)
    return {"season_complete": await is_complete(ctx, season), **leaders}


# --- playoffs -------------------------------------------------------------------------------------------------------
async def playoff_bracket(ctx: Context, season: Season) -> dict[str, Any]:
    """Cuadro de playoffs de una temporada: el campeón y todas las series, con su ronda, su resultado, sus fechas y su
    `series_id`. Los partidos y las estadísticas de una serie están en playoff_series."""
    bracket = await fetch(ctx, f"/playoffs/{season}")
    return {**bracket, "series": [{k: v for k, v in s.items() if k != "games"} for s in bracket["series"]]}


async def playoff_series(ctx: Context, series_id: SeriesId) -> dict[str, Any]:
    """Una serie de playoffs: el resultado de cada partido (`games`, con su `game_id`) y los promedios de cada jugador
    de los dos equipos en ella (`teams`, primero el ganador). `games_with_box`: de cuántos partidos hay estadísticas; en
    algunas series antiguas, de ninguno, y `players` sale vacío."""
    averages = await fetch(ctx, f"/playoffs/series/{series_id}/players")
    bracket = await fetch(ctx, f"/playoffs/{averages['season']}")
    series = next(s for s in bracket["series"] if s["series_id"] == series_id)
    return {"season": averages["season"], **series, "teams": averages["teams"]}


async def playoff_odds(
        ctx: Context, season: Season,
        from_game: Annotated[str | None, Field(
            pattern=r"^\d{10}$", description="Simular desde el día de este partido, contando lo jugado hasta el día "
                                             "anterior (un game_id de `cutoffs`). Sin él, desde el inicio de los "
                                             "playoffs")] = None) -> dict[str, Any]:
    """Probabilidades del simulador de playoffs de NBA Cortex: la de cada equipo de superar cada ronda (`p_win`, por el
    nombre de la ronda; la de la última es la de ser campeón), de más a menos favorito. `null`: entró exento en una ronda
    posterior. Son una estimación del modelo con lo que se sabía antes de jugar, no el resultado real: ese está en
    playoff_bracket."""
    odds = await fetch(ctx, f"/playoffs/{season}/odds", from_game=from_game)
    rounds = [r["round_name"] for r in odds.pop("rounds")]
    note = {"note": ROUND_ROBIN} if "Round Robin" in rounds else {}
    return {**note, **odds, "teams": [{**t, "p_win": dict(zip(rounds, t["p_win"], strict=True))} for t in odds["teams"]]}


# --- premios, selecciones y draft -----------------------------------------------------------------------------------
async def award_winners(
        ctx: Context,
        award: Annotated[AwardCode | None, Field(description="mvp, finals_mvp (MVP de las Finales), dpoy (mejor "
                                                             "defensor), roy (novato), smoy (sexto hombre), mip (más "
                                                             "mejorado) o clutch_poy")] = None,
        season: Season | None = None) -> dict[str, Any]:
    """Ganadores reales de los premios. Con `season`, los de esa temporada y, si constan, su cuota de voto y el 2.º y el
    3.º de la votación (`runners_up`; en finals_mvp no los hay y en algunos premios antiguos faltan); solo con `award`, todos los
    ganadores de ese premio en la historia. Hay que dar al menos uno de los dos. En un empate salen los dos ganadores."""
    if award is None and season is None:
        raise ToolError("Indica award, season o los dos")
    winners = await fetch(ctx, "/award-winners", award=award, season=season, limit=500)
    note = {"note": EARLY_ROOKIES} if has_early_rookie(winners["items"]) else {}
    if season is None:
        winners["items"] = [pick(w, "season", "player_id", "player_name", "teams") for w in winners["items"]]
    elif not winners["items"]:
        raise ToolError(f"No consta ningún ganador{f' de {award}' if award else ''} en {season}: el premio no existía o "
                        "la temporada no ha terminado")
    return {**note, **winners}


async def season_selections(
        ctx: Context,
        kind: Annotated[SelectionKind, Field(description="Quintetos all_nba, all_defense o all_rookie, o all_star")],
        season: Season) -> dict[str, Any]:
    """Los elegidos en una temporada para los quintetos All-NBA, defensivos o de novatos (`team_number`: 1 es el primer
    quinteto), o para el All-Star (`all_star_team`; incluye bajas y sustitutos, sin distinguirlos)."""
    selections = await fetch(ctx, f"/selections/{kind}", season=season)
    note = {"note": MISSING_ROOKIES} if (kind, season) == ("all_rookie", MISSING_ROOKIES_SEASON) else {}
    return {**note, **pick(selections, "kind", "season", "groups")}


async def draft(
        ctx: Context,
        year: Annotated[int, Field(ge=1947, le=2100, description="Año del draft (2003)")],
        round_number: Annotated[int | None, Field(ge=1, description="Solo esta ronda; sin ella, todas")] = None,
) -> dict[str, Any]:
    """Elecciones del draft de un año, por ronda y número: jugador, equipo que lo eligió y universidad. El equipo pudo
    traspasarlo después (Luka Dončić sale con ATL y debutó con DAL). Los números son los de Basketball-Reference: en algún
    draft antiguo no coinciden con el oficial de la NBA, que es el que da player_profile cuando consta. Desde 1989 son dos rondas; antes,
    hasta 21 y más de 200 elecciones, así que pide solo la ronda que interese. `player_id` es null si no llegó a jugar en
    la NBA o aún no tiene ficha."""
    picks = (await fetch(ctx, f"/draft/{year}"))["picks"]
    chosen = [p for p in picks if round_number in (None, p["round"])]
    if not chosen:
        raise ToolError(f"El draft de {year} no tuvo ronda {round_number}: hubo {max(p['round'] or 0 for p in picks)}")
    return {"season": year,
            "picks": [pick(p, "round", "overall_pick", "team_abbr", "player_id", "player_name", "college")
                      for p in chosen]}


TOOLS = (search_player, player_profile, player_career, player_season_stats, games_on_date, game_box_score, champions,
         season_standings, team_season, season_leaders, playoff_bracket, playoff_series, playoff_odds, award_winners,
         season_selections, draft)


def create_server(gold_db: Path | None = None, ml_dir: Path | None = None) -> FastMCP:
    """Sin rutas, las mismas que la API: NBA_CORTEX_GOLD_DB y NBA_CORTEX_ML_DIR o, si no están, las de `data/`."""

    @lifespan
    async def api_client(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
        app = create_app(gold_db, ml_dir)
        transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
        async with (app.router.lifespan_context(app),
                    httpx2.AsyncClient(transport=transport, base_url="http://api") as api):
            yield {"api": api}

    # mask_error_details: de un fallo inesperado, el modelo solo ve que ha fallado (ni rutas ni SQL)
    server = FastMCP("NBA Cortex", instructions=INSTRUCTIONS, lifespan=api_client, mask_error_details=True,
                     middleware=[ShortArgumentErrors()])
    for tool in TOOLS:
        server.tool(tool, annotations=READ_ONLY)
    return server
