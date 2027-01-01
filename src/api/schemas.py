"""Esquemas de respuesta (Pydantic). Son el contrato JSON de la API: cambiar uno ya publicado exige una PR revisada
por Codex (docs/contratos_api.md). Convenciones: snake_case, porcentajes en 0-1, fechas ISO, `season` = año de cierre.
"""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, model_validator


class Page[T](BaseModel):
    items: list[T]
    total: int


class ErrorMessage(BaseModel):
    detail: str  # 404; los 422 usan el formato de validación de FastAPI (lista de errores)


# --- temporadas -----------------------------------------------------------------------------------------------------
class Season(BaseModel):
    season: int
    league: str
    era: int
    era_name: str
    season_complete: bool
    n_teams: int
    champion_abbr: str | None
    runner_up_abbr: str | None
    finals_result: str | None


class Standing(BaseModel):
    team_abbr: str
    team_name: str
    franchise_id: int
    conference: str | None  # desde 1971; antes, solo división
    division: str | None
    conference_rank: int | None
    division_rank: int | None
    league_rank: int | None
    g: int | None  # balance de la temporada regular (nulo si no consta)
    w: int | None
    l: int | None  # derrotas
    win_pct: float | None
    srs: float | None
    made_playoffs: bool | None
    played_play_in: bool | None


class SeasonDetail(Season):
    standings: list[Standing]  # por puesto en la liga


# --- partidos -------------------------------------------------------------------------------------------------------
class TeamScore(BaseModel):
    team_abbr: str | None
    franchise_id: int
    pts: int | None


class GameSummary(BaseModel):
    game_id: str
    season: int
    season_type: str
    game_date: dt.date
    home: TeamScore
    away: TeamScore
    series_id: str | None
    series_game_number: int | None
    game_label: str | None


class GameDays(BaseModel):
    date: dt.date
    previous: dt.date | None  # último día con partidos antes de `date`
    next: dt.date | None  # primer día con partidos después de `date`


# Totales de equipo que Silver puede completar con la suma de sus jugadores (games.FILL_FROM_PLAYERS_SINCE): nunca las
# pérdidas, que incluyen las de equipo
FilledStat = Literal["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "trb", "ast", "stl", "blk", "pf"]


class TeamBox(BaseModel):
    team_abbr: str | None
    franchise_id: int
    is_home: bool
    win: bool | None
    pts: int | None
    game_minutes: float | None
    fg: int | None
    fga: int | None
    fg3: int | None
    fg3a: int | None
    ft: int | None
    fta: int | None
    orb: int | None
    drb: int | None
    trb: int | None
    ast: int | None
    stl: int | None
    blk: int | None
    tov: int | None
    pf: int | None
    # totales que la fuente no trae o que sus jugadores contradicen: suma comprobada de sus jugadores
    filled_from_players: list[FilledStat]


class PlayerBox(BaseModel):
    player_id: str | None  # nulo si el jugador aún no tiene ficha en Basketball-Reference
    nba_person_id: int
    player_name: str
    team_abbr: str | None
    franchise_id: int
    starter: bool | None
    minutes: float | None
    pts: int | None
    fg: int | None
    fga: int | None
    fg3: int | None
    fg3a: int | None
    ft: int | None
    fta: int | None
    orb: int | None
    drb: int | None
    trb: int | None
    ast: int | None
    stl: int | None
    blk: int | None
    tov: int | None
    pf: int | None
    plus_minus: int | None


class Absence(BaseModel):
    player_id: str | None
    nba_person_id: int
    player_name: str
    team_abbr: str | None
    franchise_id: int
    status: str
    category: str
    reason: str | None


class GameDetail(GameSummary):
    attendance: int | None
    teams: list[TeamBox]
    players: list[PlayerBox]
    absences: list[Absence]  # desde 1997


# --- jugadores ------------------------------------------------------------------------------------------------------
class PlayerSearchItem(BaseModel):
    player_id: str
    player_name: str
    position: str | None
    from_season: int | None
    to_season: int | None
    hall_of_fame: bool | None


class StatLine(BaseModel):
    """Lo que comparten una temporada y la carrera, con los mismos nombres: totales, promedios por partido,
    porcentajes y avanzadas. Null si no se registró (los robos y tapones, antes de 1974)."""
    g: int | None
    gs: int | None
    mp: float | None
    fg: int | None
    fga: int | None
    fg3: int | None
    fg3a: int | None
    ft: int | None
    fta: int | None
    trb: int | None
    ast: int | None
    stl: int | None
    blk: int | None
    tov: int | None
    pf: int | None
    pts: int | None
    mp_per_g: float | None
    pts_per_g: float | None
    trb_per_g: float | None
    ast_per_g: float | None
    stl_per_g: float | None
    blk_per_g: float | None
    fg_per_g: float | None
    fga_per_g: float | None
    fg3_per_g: float | None
    fg3a_per_g: float | None
    ft_per_g: float | None
    fta_per_g: float | None
    fg_pct: float | None
    fg3_pct: float | None
    ft_pct: float | None
    # avanzadas de Basketball-Reference: tasas (los porcentajes, en escala decimal: 1 = 100 %, y algunos lo superan,
    # como el eFG% de quien solo mete triples)...
    per: float | None
    ts_pct: float | None
    efg_pct: float | None
    fg3a_rate: float | None  # 3PAr: triples intentados por tiro de campo intentado
    fta_rate: float | None  # FTr: tiros libres intentados por tiro de campo intentado
    orb_pct: float | None
    drb_pct: float | None
    trb_pct: float | None
    ast_pct: float | None
    stl_pct: float | None
    blk_pct: float | None
    tov_pct: float | None
    usg_pct: float | None
    off_rtg: float | None
    def_rtg: float | None
    ws_per_48: float | None
    obpm: float | None
    dbpm: float | None
    bpm: float | None
    on_court_plus_minus_per_100_poss: float | None = Field(
        description="+/- en pista: puntos por 100 posesiones de su equipo menos los del rival con él en pista. Desde 1997; "
                    "en temporada regular, de Basketball-Reference, y en playoffs, calculado con los quintetos. En la "
                    "carrera de playoffs, media de sus años ponderada por sus posesiones en pista (la de temporada "
                    "regular, por minutos)")
    net_plus_minus_per_100_poss: float | None = Field(
        description="On-Off: el +/- en pista menos lo mismo con su equipo sin él (positivo: el equipo va mejor con él). "
                    "Mismas fuentes que on_court_plus_minus_per_100_poss. En la carrera de playoffs, media de sus años "
                    "con peso n * m / (n + m), con n posesiones con él y m sin él (la de temporada regular, por "
                    "minutos). En playoffs sale a menudo de muy pocas posesiones")
    # ... y acumuladas, que se suman de temporada en temporada
    ows: float | None
    dws: float | None
    ws: float | None
    vorp: float | None


class PlayerSeason(StatLine):
    season: int
    season_type: str
    team_abbr: str  # "TOT" en la fila de temporada completa de un traspasado
    is_season_total: bool  # también true en un jugador de un solo equipo: para no enlazar "TOT", usar n_teams > 1
    n_teams: int | None
    stint: int  # orden de las filas de BBRef, cronológico: 0 en la fila "TOT", 1, 2… sus equipos (una fila por equipo)
    age: int | None
    pos: str | None


class PlayerCareer(StatLine):
    """Carrera en un tipo de temporada: la suma de la fila total de cada temporada (de un traspasado, la TOT), también
    la de la temporada en curso tal y como esté. Cada dato cuenta solo las temporadas en las que se registró: el
    promedio divide entre sus partidos, y los porcentajes de tiro, eFG%, TS%, 3PAr, FTr y TOV% salen de los totales.
    OWS, DWS, WS y VORP: la suma, a una décima. El resto de avanzadas: media de sus temporadas ponderada por minutos,
    salvo el +/- en pista y el On-Off de playoffs, ponderados por posesiones (ver cada campo)."""
    season_type: str
    n_seasons: int


class AwardVote(BaseModel):
    season: int
    award: str  # mvp, dpoy, roy, smoy, mip, clutch_poy
    award_share: float | None
    first_place_votes: float | None
    winner: bool


class Selection(BaseModel):
    season: int
    selection_type: str  # All-NBA, All-Defense, All-Rookie, All-BAA
    team_number: int | None


class Championship(BaseModel):
    """Un anillo: una temporada en la que el jugador estuvo en la plantilla del campeón en los playoffs (BAA y NBA,
    desde 1947): los jugó o consta sin jugar en alguno de sus partidos. Los que no jugaron constan desde 1997; los
    inactivos, solo de 2007 a 2023."""
    season: int
    team_abbr: str


# premios con ganador real en /award-winners (lista cerrada: la web los nombra todos); en este orden dentro de cada
# temporada. finals_mvp = MVP de las Finales (desde 1969)
AwardCode = Literal["mvp", "finals_mvp", "dpoy", "roy", "smoy", "mip", "clutch_poy"]


class RunnerUp(BaseModel):
    """El 2.º o el 3.º de una votación, con sus equipos de esa temporada regular."""
    rank: int  # 2 o 3; los empatados comparten puesto y se saltan los siguientes (dos 2.º: no hay 3.º)
    player_id: str
    player_name: str
    teams: list[str]
    first_place_votes: float | None  # como los del ganador; null si no constan


class AwardWinner(BaseModel):
    season: int
    award: AwardCode
    player_id: str
    player_name: str
    # sus equipos de esa temporada regular en orden (traspasados: todos, nunca TOT); en el MVP de las Finales, el
    # equipo con el que jugó la final
    teams: list[str]
    # puntos obtenidos / máximos (0-1); null si no consta la votación. En el MVP de las Finales, los dos siempre null:
    # Basketball-Reference no recoge su votación
    award_share: float | None
    first_place_votes: float | None
    # los siguientes de la votación de esa temporada, 2.º y 3.º (con empate en el 1.º, solo el 3.º), por puesto y
    # nombre; vacía en el MVP de las Finales (sin votación), si solo consta el ganador (mejor novato hasta 1963, sexto
    # hombre de 1983) y si fue unánime y nadie más recibió votos (mejor novato de 1970, 1984 y 1990)
    runners_up: list[RunnerUp]


# listas de /selections: quintetos All-NBA (y All-BAA, 1947-1949), All-Defensive y All-Rookie, y el All-Star
SelectionKind = Literal["all_nba", "all_defense", "all_rookie", "all_star"]


class SelectedPlayer(BaseModel):
    player_id: str
    player_name: str
    position: str | None  # G, F o C según la fuente (desde 2024 se vota sin posiciones); null si no consta
    teams: list[str]  # los de esa temporada regular, como en AwardWinner; vacía si no la jugó (Magic Johnson, 1992)


class SelectionGroup(BaseModel):
    """Un quinteto (`team_number`) o un equipo del All-Star (`all_star_team`): el otro campo es null."""
    team_number: int | None  # 1, 2 o 3
    all_star_team: str | None  # East, West o, algunos años, otros (Team LeBron en 2020, Team World en 2026)
    players: list[SelectedPlayer]


class SeasonSelections(BaseModel):
    kind: SelectionKind
    season: int
    previous: int | None  # temporada anterior y siguiente con esa lista (en 1999 no hubo All-Star)
    next: int | None
    years: list[int]  # todas las que la tienen, de la más reciente a la primera
    groups: list[SelectionGroup]


# --- draft ----------------------------------------------------------------------------------------------------------
class DraftPick(BaseModel):
    round: int | None  # null en las 17 elecciones de 1949 sin ronda en BBRef: van al final del draft
    overall_pick: int | None  # null en las que BBRef no numera (parte de 1947-1949 y 1952-1953): al final de su ronda
    team_abbr: str
    # temporada de la página del equipo: la siguiente al draft (la abreviatura de BBRef es la del equipo que recibe al
    # jugador) o, si no existe, la del draft; null si el equipo no está en ninguna de las dos
    team_season: int | None
    # null si no tiene ficha: no jugó en la NBA/BAA o es un novato que aún no la tiene (Bilodeau, draft de 2026)
    player_id: str | None
    player_name: str
    college: str | None


class Draft(BaseModel):
    season: int  # año del draft (junio): el de cierre de la temporada que acaba de terminar
    previous: int | None  # draft anterior y siguiente con datos
    next: int | None
    years: list[int]  # todos los drafts con datos, del más reciente al primero (para elegir uno sin pasar de uno en uno)
    picks: list[DraftPick]  # por ronda y número de elección; las no numeradas, al final de su ronda


class PlayerDetail(BaseModel):
    player_id: str
    player_name: str
    nba_person_id: int | None
    position: str | None
    height_in: int | None
    weight_lb: int | None
    birth_date: dt.date | None
    country: str | None
    colleges: str | None
    from_season: int | None
    to_season: int | None
    hall_of_fame: bool | None
    # oficial de la NBA; si no lo tiene, la elección de BBRef con la que llegó a la liga; null si no fue drafteado
    draft_year: int | None
    draft_round: int | None
    draft_number: int | None
    seasons: list[PlayerSeason]
    career: list[PlayerCareer]  # una línea por tipo de temporada que jugó: la regular y luego los playoffs
    awards: list[AwardVote]
    all_league: list[Selection]
    all_star_seasons: list[int]
    finals_mvp_seasons: list[int]  # temporadas en las que fue MVP de las Finales (desde 1969)
    championships: list[Championship]  # anillos: temporadas en la plantilla del campeón en los playoffs


# --- equipos --------------------------------------------------------------------------------------------------------
class TeamRecord(BaseModel):
    g: int | None
    w: int | None
    l: int | None  # derrotas
    win_pct: float | None
    mov: float | None
    srs: float | None
    off_rtg: float | None
    def_rtg: float | None
    net_rtg: float | None
    pace: float | None


class RosterPlayer(BaseModel):
    player_id: str
    player_name: str
    season_type: str
    pos: str | None
    age: int | None
    g: int | None
    gs: int | None
    mp_per_g: float | None
    pts_per_g: float | None
    trb_per_g: float | None
    ast_per_g: float | None
    per: float | None
    ws: float | None


class TeamSeries(BaseModel):
    series_id: str
    stage: str  # knockout o round_robin (liguilla de 1954)
    round_num: int
    round_name: str
    opponent_abbr: str
    won: bool
    series_result: str | None


class TeamSeasonDetail(BaseModel):
    season: int
    team_abbr: str
    team_name: str
    franchise_id: int
    season_complete: bool
    conference: str | None
    division: str | None
    conference_rank: int | None
    division_rank: int | None
    league_rank: int | None
    made_playoffs: bool | None
    played_play_in: bool | None
    regular: TeamRecord | None
    playoffs: TeamRecord | None
    roster: list[RosterPlayer]
    series: list[TeamSeries]


# --- franquicias ----------------------------------------------------------------------------------------------------
# todo lo que puede ganar un jugador en la página de una franquicia, en el orden de cada temporada: AwardCode y SelectionKind
AwardKind = Literal["mvp", "finals_mvp", "dpoy", "roy", "smoy", "mip", "clutch_poy", "all_nba", "all_defense", "all_rookie",
                    "all_star"]


class FranchiseName(BaseModel):
    """Un nombre y las temporadas seguidas en las que lo llevó."""
    team_abbr: str
    team_name: str
    first_season: int
    last_season: int


class Franchise(BaseModel):
    """Una franquicia con toda su historia, también la de antes de cambiar de ciudad o de nombre."""
    franchise_id: int
    team_abbr: str  # la actual o, si desapareció, la última
    team_name: str
    active: bool
    names: list[FranchiseName]  # los que ha tenido, del primero al actual
    first_season: int
    last_season: int
    n_seasons: int
    n_playoffs: int  # temporadas en las que jugó los playoffs
    championships: list[int]  # temporadas en las que ganó el título
    # temporadas en las que ganó la final de conferencia (hasta 1970, la ronda anterior a la final): las mismas en las que
    # jugó la final
    conference_titles: list[int]
    w: int | None  # de todas sus temporadas regulares, con la temporada en curso tal y como esté
    l: int | None
    win_pct: float | None
    playoff_w: int | None  # partidos de playoffs ganados y perdidos; null si nunca los jugó
    playoff_l: int | None


class FranchiseSeason(BaseModel):
    season: int
    team_abbr: str
    team_name: str
    season_complete: bool
    conference: str | None
    division: str | None
    conference_rank: int | None
    division_rank: int | None
    league_rank: int | None
    w: int | None
    l: int | None
    win_pct: float | None
    playoff_w: int | None
    playoff_l: int | None
    played_play_in: bool | None
    last_series: TeamSeries | None  # la última que jugó en los playoffs: hasta dónde llegó; null si no los jugó


class FranchiseAward(BaseModel):
    season: int
    kind: AwardKind
    team_number: int | None  # el quinteto: 1, 2 o 3; null en los premios y el All-Star
    player_id: str
    player_name: str
    # con quién lo ganó. Los que se votan por la temporada regular, todos sus equipos de esa temporada (Mutombo, mejor defensor
    # de 2001: ATL y PHI, y sale en las dos franquicias); el MVP de las Finales y el All-Star, el equipo con el que estaba
    teams: list[str]


class FranchiseDetail(Franchise):
    seasons: list[FranchiseSeason]  # de la más reciente a la primera, como los premios
    awards: list[FranchiseAward]


# --- playoffs -------------------------------------------------------------------------------------------------------
class SeriesGame(BaseModel):
    game_id: str
    game_date: dt.date
    series_game_number: int | None
    home: TeamScore
    away: TeamScore


class Series(BaseModel):
    series_id: str
    stage: str  # knockout o round_robin (liguilla de 1954)
    round_num: int
    round_name: str
    winner_abbr: str
    loser_abbr: str
    winner_wins: int | None
    loser_wins: int | None
    series_result: str | None
    start_date: dt.date | None
    end_date: dt.date | None
    games: list[SeriesGame]


class PlayoffBracket(BaseModel):
    season: int
    season_complete: bool
    champion_abbr: str | None
    series: list[Series]


class SeriesPlayer(BaseModel):
    """Promedios por partido de un jugador en una serie. Cada promedio es null si el dato falta en alguno de sus
    partidos: rebotes ofensivos y defensivos, robos y tapones antes de 1974, pérdidas antes de 1978, triples antes de
    1980, +/- antes de 1997 y lo que la fuente pone a 0 sin haberlo registrado: antes de 1997, un 0 en minutos; hasta
    1982, un equipo entero a 0 en un partido en tiros intentados, rebotes, asistencias, robos, pérdidas o faltas (en
    tapones, si tampoco tiene robos)."""
    player_id: str | None  # nulo si el jugador aún no tiene ficha en Basketball-Reference
    nba_person_id: int
    player_name: str
    g: int  # partidos que jugó en la serie
    mp_per_g: float | None
    pts_per_g: float | None
    orb_per_g: float | None
    drb_per_g: float | None
    trb_per_g: float | None
    ast_per_g: float | None
    stl_per_g: float | None
    blk_per_g: float | None
    tov_per_g: float | None
    pf_per_g: float | None
    fg_per_g: float | None
    fga_per_g: float | None
    fg3_per_g: float | None
    fg3a_per_g: float | None
    ft_per_g: float | None
    fta_per_g: float | None
    # sobre el total de la serie (no la media de cada partido); null sin intentos
    fg_pct: float | None
    fg3_pct: float | None
    ft_pct: float | None
    plus_minus_per_g: float | None


class SeriesTeamPlayers(BaseModel):
    team_abbr: str
    franchise_id: int
    won: bool  # ganó la serie (en la liguilla de 1954, el enfrentamiento)
    games_with_box: int  # partidos de la serie con estadísticas de sus jugadores
    players: list[SeriesPlayer]  # por minutos si constan los de todos; si no, por puntos


class SeriesPlayers(BaseModel):
    series_id: str
    season: int
    games: int  # partidos de la serie
    teams: list[SeriesTeamPlayers]  # el ganador primero


# --- simulador de playoffs (F1) -------------------------------------------------------------------------------------
class OddsRound(BaseModel):
    round_num: int
    round_name: str  # como en el cuadro: "First Round", "Conference Semifinals"…
    depth_from_finals: int  # 0 = la Final


class OddsCutoff(BaseModel):
    """Un día con partidos de playoffs: se puede simular desde él, con lo jugado los días anteriores."""
    game_id: str  # el primero del día (los del mismo día comparten corte)
    game_date: dt.date


class TeamOdds(BaseModel):
    team_abbr: str
    # probabilidad de ganar cada ronda de `rounds`, en su orden (la última es el título); null en las que no juega
    # (entró exento en una ronda posterior)
    p_win: list[float | None]


class PlayoffOdds(BaseModel):
    season: int
    scenario: str
    from_game: str | None  # null: desde el inicio de los playoffs
    cutoff_date: dt.date | None  # el día de `from_game`: cuenta lo jugado hasta el anterior
    n_sims: int
    model_version: str
    rounds: list[OddsRound]
    teams: list[TeamOdds]  # de más a menos probabilidad de título
    cutoffs: list[OddsCutoff]


class SeriesGameOdds(BaseModel):
    game_id: str
    game_date: dt.date
    series_game_number: int | None
    p_winner: float | None  # antes del partido, probabilidad de que gane la serie quien la acabó ganando


class SeriesOdds(BaseModel):
    series_id: str
    season: int
    winner_abbr: str
    loser_abbr: str
    n_sims: int
    model_version: str
    games: list[SeriesGameOdds]


# --- líderes --------------------------------------------------------------------------------------------------------
class Leader(BaseModel):
    rank: int
    player_id: str
    player_name: str
    teams: list[str]  # equipos reales en el orden en que jugó con ellos (BBRef), nunca "TOT"
    g: int | None
    mp: float | None  # minutos de la temporada (nulos antes de 1952)
    value: float


class LeadersPage(Page[Leader]):
    season: int
    season_type: str
    stat: str
    per: str | None = Field(description="game o total; null en las avanzadas, que ya son una tasa o un acumulado de la "
                                        "temporada")
    ascending: bool = Field(description="true si lidera el valor más bajo (def_rtg, tov_pct)")
    min_games: int | None = Field(description="Mínimo de partidos aplicado; null si no se aplica")
    min_minutes: int | None = Field(description="Mínimo de minutos de las tasas; null en el resto y hasta 1951, cuando "
                                                "no se registraban")
    min_off_minutes: int | None = Field(description="Mínimo de minutos de su equipo sin él, solo en el On-Off de "
                                                    "playoffs (net_plus_minus_per_100_poss). En esa y en el +/- en pista "
                                                    "de playoffs, los minutos son los de los quintetos, no el mp de la "
                                                    "fila")


# --- históricos -----------------------------------------------------------------------------------------------------
class RecordsPage[T](Page[T]):
    stat: str
    season_type: str
    tied_after: int = Field(description="Cuántos hay detrás del último de esta página empatados con él: los que el corte "
                                        "deja fuera")


class CareerLeader(BaseModel):
    rank: int
    player_id: str
    player_name: str
    value: float  # total de su carrera en ese tipo de temporada
    g: int | None
    n_seasons: int
    first_season: int
    last_season: int
    games_missing: int | None = Field(description="Solo en wins, double_doubles y los triple_doubles de playoffs: partidos "
                                                  "suyos en los que no se sabe, porque no hay box score o le faltan los "
                                                  "rebotes o las asistencias (casi todos, de antes de 1970); null en el resto")


class CareerLeadersPage(RecordsPage[CareerLeader]):
    since: int | None = Field(description="Primera temporada en la que se registra la estadística")


class CareerLeadersSummary(BaseModel):
    season_type: str
    stats: list[CareerLeadersPage]


class SeasonHigh(BaseModel):
    rank: int
    player_id: str
    player_name: str
    value: float = Field(description="Promedio por partido; en double_doubles y triple_doubles, cuántos hizo")
    season: int
    teams: list[str]  # equipos reales en el orden en que jugó con ellos (BBRef), nunca "TOT"
    g: int
    games_missing: int | None = Field(description="Como en los de carrera: partidos en los que no se sabe si lo hizo")


class SeasonHighsPage(RecordsPage[SeasonHigh]):
    since: int | None = Field(description="Primera temporada en la que se registra la estadística")


class SeasonHighsSummary(BaseModel):
    season_type: str
    stats: list[SeasonHighsPage]


class GameHigh(BaseModel):
    rank: int
    player_id: str
    player_name: str
    value: float
    game_id: str
    season: int
    game_date: dt.date
    team_abbr: str
    opp_team_abbr: str
    is_home: bool
    win: bool | None
    team_pts: int | None
    opp_pts: int | None


class GameHighsPage(RecordsPage[GameHigh]):
    complete_since: int = Field(description="Primera temporada, de esa fase, desde la que todos los años hay como mucho dos "
                                            "partidos sin la estadística y los box scores suman entre el 97 y el 102 % de "
                                            "los totales oficiales: antes puede faltar alguna marca. En blk, fg3 y fg3a solo "
                                            "cuenta lo segundo; en plus_minus, lo primero; fg2a pide también, desde 1980, "
                                            "que consten los triples intentados")


class GameHighsSummary(BaseModel):
    season_type: str
    stats: list[GameHighsPage]


# --- chat (agente LLM) ----------------------------------------------------------------------------------------------
MAX_QUESTION = 2_000   # caracteres de un mensaje del usuario
MAX_CHAT = 40_000      # de toda la conversación


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12_000, description=f"Los del usuario, hasta {MAX_QUESTION} caracteres")


class ChatRequest(BaseModel):
    """La conversación entera: el servidor no la guarda. El último mensaje es la pregunta que se responde."""
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.messages[-1].role != "user" or not self.messages[-1].content.strip():
            raise ValueError("El último mensaje tiene que ser una pregunta del usuario")
        if any(len(m.content) > MAX_QUESTION for m in self.messages if m.role == "user"):
            raise ValueError(f"Cada mensaje del usuario puede tener hasta {MAX_QUESTION} caracteres")
        if sum(len(m.content) for m in self.messages) > MAX_CHAT:
            raise ValueError(f"La conversación puede tener hasta {MAX_CHAT} caracteres: empieza otra o quita los mensajes "
                             "más antiguos")
        return self


class ChatText(BaseModel):
    """Un trozo de texto. El de antes de un `tool_call` es lo que cuenta mientras busca; la respuesta es el de después
    del último."""
    type: Literal["text"]
    delta: str


class ChatToolCall(BaseModel):
    """El agente consulta una herramienta MCP."""
    type: Literal["tool_call"]
    id: str
    name: str
    arguments: dict[str, Any]


class ChatToolResult(BaseModel):
    """La consulta ha acabado. Con `ok` falso no dio el dato (no existe, argumentos no válidos…) y el agente decide cómo
    seguir."""
    type: Literal["tool_result"]
    id: str
    ok: bool


class ChatDone(BaseModel):
    """Respuesta completa, con los tokens que ha gastado (los de entrada incluyen los que estaban en caché)."""
    type: Literal["done"]
    model: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int


ChatErrorCode = Literal["busy", "unavailable", "incomplete"]


class ChatError(BaseModel):
    """No hay respuesta, o está a medias. `busy`: vale la pena volver a intentarlo. `message` se puede enseñar tal
    cual."""
    type: Literal["error"]
    code: ChatErrorCode
    message: str


type ChatEvent = Annotated[ChatText | ChatToolCall | ChatToolResult | ChatDone | ChatError, Field(discriminator="type")]
