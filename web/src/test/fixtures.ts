// Respuestas de la API para los tests, tipadas con el contrato (types.gen.ts): si la API cambia, no compilan.
import type {
  AwardWinner, Draft, GameDays, GameDetail, GameSummary, LeadersPage, Page, PlayerBox, PlayerCareer, PlayerDetail,
  PlayerSearchItem,
  PlayerSeason, PlayoffBracket, PlayoffOdds, Season, SeasonDetail, Series, SeriesGame, SeriesOdds, SeriesPlayer,
  SeasonSelections, SeriesPlayers, Standing, TeamBox, TeamSeasonDetail,
} from '../api/types.gen'

export const seasons: Page<Season> = {
  total: 3,
  items: [
    { season: 2027, league: 'NBA', era: 3, era_name: 'E3', season_complete: false, n_teams: 30, champion_abbr: null,
      runner_up_abbr: null, finals_result: null },
    { season: 2016, league: 'NBA', era: 3, era_name: 'E3', season_complete: true, n_teams: 30, champion_abbr: 'CLE',
      runner_up_abbr: 'GSW', finals_result: '4-3' },
    { season: 1955, league: 'NBA', era: 0, era_name: 'E0', season_complete: true, n_teams: 8, champion_abbr: 'SYR',
      runner_up_abbr: 'FTW', finals_result: '4-3' },
  ],
}

const standing = (s: Partial<Standing> & Pick<Standing, 'team_abbr' | 'team_name'>): Standing => ({
  franchise_id: 1, conference: null, division: null, conference_rank: null, division_rank: null, league_rank: null,
  g: 82, w: 41, l: 41, win_pct: 0.5, srs: 0, made_playoffs: false, played_play_in: false, ...s,
})

export const season2016: SeasonDetail = {
  ...seasons.items[1],
  standings: [
    standing({ team_abbr: 'GSW', team_name: 'Golden State Warriors', conference: 'West', division: 'Pacific',
      conference_rank: 1, league_rank: 1, w: 73, l: 9, win_pct: 0.89, srs: 10.38, made_playoffs: true }),
    standing({ team_abbr: 'CLE', team_name: 'Cleveland Cavaliers', conference: 'East', division: 'Central',
      conference_rank: 1, league_rank: 3, w: 57, l: 25, win_pct: 0.695, srs: 5.45, made_playoffs: true }),
    standing({ team_abbr: 'TOR', team_name: 'Toronto Raptors', conference: 'East', division: 'Atlantic',
      conference_rank: 2, league_rank: 4, w: 56, l: 26, win_pct: 0.683, srs: 4.08, made_playoffs: true }),
  ],
}

// antes de 1971 solo había divisiones; Baltimore desapareció tras 14 partidos y queda sin división ni balance (como
// en Gold); Syracuse y Fort Wayne empatan en el primer puesto de la liga
export const season1955: SeasonDetail = {
  ...seasons.items[2],
  standings: [
    standing({ team_abbr: 'FTW', team_name: 'Fort Wayne Pistons', division: 'Western', division_rank: 1,
      league_rank: 1, w: 43, l: 29, made_playoffs: true }),
    standing({ team_abbr: 'SYR', team_name: 'Syracuse Nationals', division: 'Eastern', division_rank: 1,
      league_rank: 1, w: 43, l: 29, made_playoffs: true }),
    standing({ team_abbr: 'NYK', team_name: 'New York Knicks', division: 'Eastern', division_rank: 2,
      league_rank: 4, w: 38, l: 34, made_playoffs: true }),
    standing({ team_abbr: 'BLB', team_name: 'Baltimore Bullets', g: null, w: null, l: null, win_pct: null,
      srs: null }),
  ],
}

export const g7: GameSummary = {
  game_id: '0041500407', season: 2016, season_type: 'playoffs', game_date: '2016-06-19',
  home: { team_abbr: 'GSW', franchise_id: 10, pts: 89 }, away: { team_abbr: 'CLE', franchise_id: 20, pts: 93 },
  series_id: '2016-R4-CLE-GSW', series_game_number: 7, game_label: 'NBA Finals',
}

export const regularGame: GameSummary = {
  game_id: '0020700104', season: 2008, season_type: 'regular', game_date: '2007-11-14',
  home: { team_abbr: 'TOR', franchise_id: 30, pts: 88 }, away: { team_abbr: 'UTA', franchise_id: 40, pts: 92 },
  series_id: null, series_game_number: null, game_label: null,
}

export const day20071114: Page<GameSummary> = { total: 1, items: [regularGame] }
export const days20071114: GameDays = { date: '2007-11-14', previous: '2007-11-13', next: '2007-11-15' }

const box = (p: Partial<PlayerBox> & Pick<PlayerBox, 'nba_person_id' | 'player_name' | 'franchise_id'>): PlayerBox => ({
  player_id: null, team_abbr: null, starter: null, minutes: 30, pts: 10, fg: 4, fga: 9, fg3: 1, fg3a: 3, ft: 1, fta: 2,
  orb: 1, drb: 4, trb: 5, ast: 3, stl: 1, blk: 0, tov: 2, pf: 2, plus_minus: 0, ...p,
})

export const g7Detail: GameDetail = {
  ...g7,
  attendance: 19596,
  teams: [
    { team_abbr: 'CLE', franchise_id: 20, is_home: false, win: true, pts: 93, game_minutes: 48, fg: 33, fga: 82, fg3: 6,
      fg3a: 25, ft: 21, fta: 26, orb: 9, drb: 39, trb: 48, ast: 17, stl: 7, blk: 5, tov: 10, pf: 17,
      filled_from_players: [] },
    { team_abbr: 'GSW', franchise_id: 10, is_home: true, win: false, pts: 89, game_minutes: 48, fg: 32, fga: 83,
      fg3: 15, fg3a: 41, ft: 10, fta: 15, orb: 9, drb: 30, trb: 39, ast: 22, stl: 11, blk: 5, tov: 13, pf: 21,
      filled_from_players: [] },
  ],
  players: [
    box({ nba_person_id: 2544, player_id: 'jamesle01', player_name: 'LeBron James', team_abbr: 'CLE',
      franchise_id: 20, starter: true, minutes: 46.95, pts: 27, plus_minus: 4 }),
    box({ nba_person_id: 1, player_name: 'Sin Ficha', team_abbr: 'CLE', franchise_id: 20, minutes: 2, pts: 0,
      plus_minus: -2 }),
    box({ nba_person_id: 201939, player_id: 'curryst01', player_name: 'Stephen Curry', team_abbr: 'GSW',
      franchise_id: 10, starter: true, minutes: 46, pts: 17, plus_minus: -4 }),
  ],
  absences: [
    { player_id: 'bogutan01', nba_person_id: 101106, player_name: 'Andrew Bogut', team_abbr: 'GSW', franchise_id: 10,
      status: 'inactive', category: 'injury_illness', reason: 'Left knee' },
  ],
}

// partido de 1984 en el que la fuente no trae algunos totales de equipo (como 0028300718), con dos jugadores por
// equipo (10 puntos cada uno: 4 TC, 1 triple y 1 TL; 1 + 4 rebotes; 2 pérdidas) que sí cuadran con el marcador. Así
// llega de la API: los triples intentados y los rebotes ofensivos y defensivos son la suma de los jugadores; las
// pérdidas no se completan (el total de equipo incluye las de equipo)
const oldTeam: Omit<TeamBox, 'team_abbr' | 'franchise_id' | 'is_home' | 'win'> = {
  game_minutes: 48, pts: 20, fg: 8, fga: 18, fg3: 2, fg3a: 6, ft: 2, fta: 4, orb: 2, drb: 8, trb: 10, ast: 6, stl: 2,
  blk: 0, tov: null, pf: 4, filled_from_players: ['fg3a', 'orb', 'drb'],
}
export const oldGame: GameDetail = {
  ...g7Detail, game_id: '0028300718', season: 1984, season_type: 'regular', series_id: null, series_game_number: null,
  game_label: null, attendance: null,
  teams: [
    { ...oldTeam, team_abbr: 'CLE', franchise_id: 20, is_home: false, win: false },
    { ...oldTeam, team_abbr: 'GSW', franchise_id: 10, is_home: true, win: false },
  ],
  players: [
    box({ nba_person_id: 11, player_name: 'Uno Cle', team_abbr: 'CLE', franchise_id: 20 }),
    box({ nba_person_id: 12, player_name: 'Dos Cle', team_abbr: 'CLE', franchise_id: 20 }),
    box({ nba_person_id: 13, player_name: 'Uno Gsw', team_abbr: 'GSW', franchise_id: 10 }),
    box({ nba_person_id: 14, player_name: 'Dos Gsw', team_abbr: 'GSW', franchise_id: 10 }),
  ],
  absences: [],
}

type Totals = Record<
  'g' | 'mp' | 'fg' | 'fga' | 'fg3' | 'fg3a' | 'ft' | 'fta' | 'trb' | 'ast' | 'stl' | 'blk' | 'tov' | 'pf' | 'pts', number>

/** Los totales de una temporada, con sus promedios por partido y porcentajes: que cada fila cuadre consigo misma. */
const seasonTotals = (b: Totals) => ({
  ...b, gs: b.g, mp_per_g: b.mp / b.g, pts_per_g: b.pts / b.g, trb_per_g: b.trb / b.g, ast_per_g: b.ast / b.g,
  stl_per_g: b.stl / b.g, blk_per_g: b.blk / b.g, fg_per_g: b.fg / b.g, fga_per_g: b.fga / b.g, fg3_per_g: b.fg3 / b.g,
  fg3a_per_g: b.fg3a / b.g, ft_per_g: b.ft / b.g, fta_per_g: b.fta / b.g, fg_pct: b.fg / b.fga, fg3_pct: b.fg3 / b.fg3a, ft_pct: b.ft / b.fta,
})

// las de Durant en 2023, en la fila TOT
const advanced = {
  per: 25.9, ts_pct: 0.677, efg_pct: 0.614, fg3a_rate: 0.267, fta_rate: 0.387, orb_pct: 0.012, drb_pct: 0.195,
  trb_pct: 0.105, ast_pct: 0.245, stl_pct: 0.01, blk_pct: 0.034, tov_pct: 0.134, usg_pct: 0.307, off_rtg: 123,
  def_rtg: 113, ws_per_48: 0.194, obpm: 6, dbpm: 1.2, bpm: 7.1, on_court_plus_minus_per_100_poss: 7.8,
  net_plus_minus_per_100_poss: 9.1, ows: 4.7, dws: 2.1, ws: 6.8, vorp: 3.9,
}

const seasonRow = (s: Partial<PlayerSeason> & Pick<PlayerSeason, 'season' | 'team_abbr'>): PlayerSeason => ({
  season_type: 'regular', is_season_total: true, n_teams: 1, stint: 1, age: 34, pos: 'PF',
  ...seasonTotals({ g: 47, mp: 1672, fg: 483, fga: 862, fg3: 93, fg3a: 230, ft: 307, fta: 334, trb: 313, ast: 235,
    stl: 34, blk: 67, tov: 156, pf: 99, pts: 1366 }),
  ...advanced, ...s,
})

const careerRow = (c: Partial<PlayerCareer> & Pick<PlayerCareer, 'season_type' | 'n_seasons'>): PlayerCareer => ({
  g: 1123, gs: 1121, mp: 41562, fg: 10569, fga: 21128, fg3: 2156, fg3a: 5440, ft: 6929, fta: 7909, trb: 7863,
  ast: 4797, stl: 1229, blk: 1255, tov: 3568, pf: 2186, pts: 30223, mp_per_g: 37, pts_per_g: 27.2, trb_per_g: 7,
  ast_per_g: 4.3, stl_per_g: 1.1, blk_per_g: 1.1, fg_per_g: 9.41, fga_per_g: 18.81, fg3_per_g: 1.92, fg3a_per_g: 4.84,
  ft_per_g: 6.17, fta_per_g: 7.04, fg_pct: 0.5, fg3_pct: 0.396, ft_pct: 0.876, ...advanced, ts_pct: 0.618,
  efg_pct: 0.551, per: 24.6, usg_pct: 0.298, bpm: 6.1, ows: 138.2, dws: 72.6, ws: 210.8, vorp: 89.4, ...c,
})

// los de sus playoffs de 2023, distintos de los de la temporada regular
const playoffsOnOff = { on_court_plus_minus_per_100_poss: -1.8, net_plus_minus_per_100_poss: 4.3 }
const playoffs2023 = seasonTotals({ g: 11, mp: 466, fg: 107, fga: 224, fg3: 17, fg3a: 51, ft: 88, fta: 96, trb: 96,
  ast: 61, stl: 9, blk: 15, tov: 39, pf: 29, pts: 319 })

// traspasado en 2023: la fila TOT y, debajo, sus equipos en el orden de BBRef (stint), cada uno con sus totales
// (los de Gold: distintos en cada fila, para notar si la web pintase en una los de otra)
export const durant: PlayerDetail = {
  player_id: 'duranke01', player_name: 'Kevin Durant', nba_person_id: 201142, position: 'F', height_in: 83,
  weight_lb: 240, birth_date: '1988-09-29', country: 'USA', colleges: 'Texas', from_season: 2008, to_season: 2027,
  hall_of_fame: false, draft_year: 2007, draft_round: 1, draft_number: 2,
  seasons: [
    seasonRow({ season: 2023, team_abbr: 'TOT', n_teams: 2, stint: 0 }),
    seasonRow({ season: 2023, team_abbr: 'BRK', is_season_total: false, n_teams: 2, stint: 1,
      ...seasonTotals({ g: 39, mp: 1403, fg: 410, fga: 734, fg3: 71, fg3a: 189, ft: 267, fta: 286, trb: 262, ast: 207,
        stl: 32, blk: 57, tov: 136, pf: 92, pts: 1158 }) }),
    seasonRow({ season: 2023, team_abbr: 'PHO', is_season_total: false, n_teams: 2, stint: 2,
      ...seasonTotals({ g: 8, mp: 269, fg: 73, fga: 128, fg3: 22, fg3a: 41, ft: 40, fta: 48, trb: 51, ast: 28, stl: 2,
        blk: 10, tov: 20, pf: 7, pts: 208 }) }),
    seasonRow({ season: 2023, team_abbr: 'PHO', season_type: 'playoffs', ...playoffs2023, ...playoffsOnOff }),
  ],
  career: [
    careerRow({ season_type: 'regular', n_seasons: 18 }),
    careerRow({ season_type: 'playoffs', n_seasons: 1, ...playoffs2023, ...playoffsOnOff }),  // una sola temporada: la misma línea
  ],
  awards: [
    { season: 2014, award: 'mvp', award_share: 0.986, first_place_votes: 119, winner: true },
    { season: 2016, award: 'mvp', award_share: 0.112, first_place_votes: 0, winner: false },
  ],
  all_league: [{ season: 2014, selection_type: 'All-NBA', team_number: 1 }],
  all_star_seasons: [2010, 2011],
  finals_mvp_seasons: [2017, 2018],
  championships: [{ season: 2017, team_abbr: 'GSW' }, { season: 2018, team_abbr: 'GSW' }],
}

export const undrafted: PlayerDetail = {
  ...durant, player_id: 'mccontj01', player_name: 'T.J. McConnell', draft_year: null, draft_round: null,
  draft_number: null, seasons: [], career: [], awards: [], all_league: [], all_star_seasons: [],
  finals_mvp_seasons: [], championships: [],
}

const sgame = (n: number, date: string, home: string, hp: number, away: string, ap: number): SeriesGame => ({
  game_id: `004150040${n}`, game_date: date, series_game_number: n,
  home: { team_abbr: home, franchise_id: 1, pts: hp }, away: { team_abbr: away, franchise_id: 2, pts: ap },
})

export const finals2016: Series = {
  series_id: '2016-R4-CLE-GSW', stage: 'knockout', round_num: 4, round_name: 'Finals', winner_abbr: 'CLE',
  loser_abbr: 'GSW', winner_wins: 4, loser_wins: 3, series_result: '4-3', start_date: '2016-06-02',
  end_date: '2016-06-19',
  games: [
    sgame(1, '2016-06-02', 'GSW', 104, 'CLE', 89), sgame(2, '2016-06-05', 'GSW', 110, 'CLE', 77),
    sgame(3, '2016-06-08', 'CLE', 120, 'GSW', 90), sgame(4, '2016-06-10', 'CLE', 97, 'GSW', 108),
    sgame(5, '2016-06-13', 'GSW', 97, 'CLE', 112), sgame(6, '2016-06-16', 'CLE', 115, 'GSW', 101),
    sgame(7, '2016-06-19', 'GSW', 89, 'CLE', 93),
  ],
}

const seriesPlayer = (p: Partial<SeriesPlayer> & Pick<SeriesPlayer, 'nba_person_id' | 'player_name' | 'g'>):
  SeriesPlayer => ({
  player_id: null, mp_per_g: null, pts_per_g: null, orb_per_g: null, drb_per_g: null, trb_per_g: null,
  ast_per_g: null, stl_per_g: null, blk_per_g: null, tov_per_g: null, pf_per_g: null, fg_per_g: null, fga_per_g: null,
  fg3_per_g: null, fg3a_per_g: null, ft_per_g: null, fta_per_g: null, fg_pct: null, fg3_pct: null, ft_pct: null,
  plus_minus_per_g: null, ...p,
})

// sintético: a GSW le falta el box score de un partido
export const finalsPlayers2016: SeriesPlayers = {
  series_id: '2016-R4-CLE-GSW', season: 2016, games: 7,
  teams: [
    { team_abbr: 'CLE', franchise_id: 2, won: true, games_with_box: 7, players: [
      seriesPlayer({ player_id: 'jamesle01', nba_person_id: 2544, player_name: 'LeBron James', g: 7,
        mp_per_g: 41.142857, pts_per_g: 29.714286, fg_per_g: 11.714286, fga_per_g: 23.714286, fg_pct: 0.493976,
        fg3_per_g: 1.857143, fg3a_per_g: 5, fg3_pct: 0.371429, ft_per_g: 4.428571, fta_per_g: 6.142857,
        ft_pct: 0.72093, trb_per_g: 11.285714, ast_per_g: 8.857143, stl_per_g: 2.571429, blk_per_g: 2.285714,
        tov_per_g: 4.428571, pf_per_g: 2.285714, plus_minus_per_g: 3.714286 }),
      // unos segundos en pista: 0 minutos, sin intentos (sin porcentaje) y sin ficha en Basketball-Reference
      seriesPlayer({ nba_person_id: 1, player_name: 'Sin Ficha', g: 1, mp_per_g: 0, pts_per_g: 0, fg_per_g: 0,
        fga_per_g: 0, fg3_per_g: 0, fg3a_per_g: 0, ft_per_g: 0, fta_per_g: 0, plus_minus_per_g: 0 }),
    ] },
    { team_abbr: 'GSW', franchise_id: 1, won: false, games_with_box: 6, players: [
      seriesPlayer({ player_id: 'curryst01', nba_person_id: 201939, player_name: 'Stephen Curry', g: 6,
        mp_per_g: 42.5, pts_per_g: 22.6, plus_minus_per_g: -1.5 }),
    ] },
  ],
}

const series = (s: Partial<Series> & Pick<Series, 'series_id' | 'round_num' | 'round_name' | 'winner_abbr' |
  'loser_abbr'>): Series => ({
  stage: 'knockout', winner_wins: 4, loser_wins: 1, series_result: '4-1', start_date: '2016-04-16',
  end_date: '2016-04-27', games: [], ...s,
})

export const playoffs2016: PlayoffBracket = {
  season: 2016, season_complete: true, champion_abbr: 'CLE',
  series: [
    series({ series_id: '2016-R1-GSW-HOU', round_num: 1, round_name: 'First Round', winner_abbr: 'GSW', loser_abbr: 'HOU' }),
    series({ series_id: '2016-R3-GSW-OKC', round_num: 3, round_name: 'Conference Finals', winner_abbr: 'GSW',
      loser_abbr: 'OKC', loser_wins: 3, series_result: '4-3' }),
    finals2016,
  ],
}

// simulador: 2016 desde el inicio (los datos reales de GSW; CLE, exento en la primera ronda solo en el fixture)
export const odds2016: PlayoffOdds = {
  season: 2016, scenario: 'base', from_game: null, cutoff_date: null, n_sims: 10000,
  model_version: 'playoff-sim-v2+game-logit-v4',
  rounds: [
    { round_num: 1, round_name: 'First Round', depth_from_finals: 3 },
    { round_num: 2, round_name: 'Conference Semifinals', depth_from_finals: 2 },
    { round_num: 3, round_name: 'Conference Finals', depth_from_finals: 1 },
    { round_num: 4, round_name: 'Finals', depth_from_finals: 0 },
  ],
  teams: [
    { team_abbr: 'GSW', p_win: [0.9757, 0.8805, 0.6296, 0.5691] },
    { team_abbr: 'CLE', p_win: [null, 0.6252, 0.4486, 0.0826] },
  ],
  cutoffs: [
    { game_id: '0041500111', game_date: '2016-04-16' }, { game_id: '0041500401', game_date: '2016-06-02' },
    { game_id: '0041500407', game_date: '2016-06-19' },
  ],
}

export const seriesOdds2016: SeriesOdds = {
  series_id: '2016-R4-CLE-GSW', season: 2016, winner_abbr: 'CLE', loser_abbr: 'GSW', n_sims: 10000,
  model_version: 'playoff-sim-v2+game-logit-v4',
  games: [0.167, 0.104, 0.045, 0.109, 0.019, 0.129, 0.217].map((p, i) => ({
    game_id: `004150040${i + 1}`, game_date: finals2016.games[i].game_date, series_game_number: i + 1, p_winner: p,
  })),
}

export const playoffs1954: PlayoffBracket = {
  season: 1954, season_complete: true, champion_abbr: 'MNL',
  series: [
    series({ series_id: '1954-RR-BOS-NYK', stage: 'round_robin', round_num: 1, round_name: 'Round Robin',
      winner_abbr: 'BOS', loser_abbr: 'NYK', winner_wins: 2, loser_wins: 0, series_result: '2-0' }),
    series({ series_id: '1954-R3-MNL-SYR', round_num: 3, round_name: 'Finals', winner_abbr: 'MNL', loser_abbr: 'SYR',
      loser_wins: 3, series_result: '4-3' }),
  ],
}

export const gsw2016: TeamSeasonDetail = {
  season: 2016, team_abbr: 'GSW', team_name: 'Golden State Warriors', franchise_id: 10, season_complete: true,
  conference: 'West', division: 'Pacific', conference_rank: 1, division_rank: 1, league_rank: 1, made_playoffs: true,
  played_play_in: false,
  regular: { g: 82, w: 73, l: 9, win_pct: 0.89, mov: 10.76, srs: 10.38, off_rtg: 114.5, def_rtg: 103.8, net_rtg: 10.7,
    pace: 99.3 },
  playoffs: { g: 24, w: 15, l: 9, win_pct: 0.625, mov: 4.4, srs: null, off_rtg: 110.5, def_rtg: 106.1, net_rtg: 4.5,
    pace: 97 },
  roster: [
    { player_id: 'thompkl01', player_name: 'Klay Thompson', season_type: 'regular', pos: 'SG', age: 25, g: 80, gs: 80,
      mp_per_g: 33.3, pts_per_g: 22.1, trb_per_g: 3.8, ast_per_g: 2.1, per: 18.6, ws: 8.1 },
    { player_id: 'curryst01', player_name: 'Stephen Curry', season_type: 'regular', pos: 'PG', age: 27, g: 79, gs: 79,
      mp_per_g: 34.2, pts_per_g: 30.1, trb_per_g: 5.4, ast_per_g: 6.7, per: 31.5, ws: 17.9 },
    { player_id: 'curryst01', player_name: 'Stephen Curry', season_type: 'playoffs', pos: 'PG', age: 27, g: 18, gs: 17,
      mp_per_g: 34.1, pts_per_g: 25.1, trb_per_g: 5.5, ast_per_g: 5.2, per: 21.3, ws: 2.4 },
  ],
  series: [
    { series_id: '2016-R1-GSW-HOU', stage: 'knockout', round_num: 1, round_name: 'First Round', opponent_abbr: 'HOU',
      won: true, series_result: '4-1' },
    { series_id: '2016-R4-CLE-GSW', stage: 'knockout', round_num: 4, round_name: 'Finals', opponent_abbr: 'CLE',
      won: false, series_result: '4-3' },
  ],
}

export const ptsLeaders2016: LeadersPage = {
  season: 2016, season_type: 'regular', stat: 'pts', per: 'game', ascending: false, min_games: 58, min_minutes: null,
  min_off_minutes: null,
  total: 2,
  items: [
    { rank: 1, player_id: 'curryst01', player_name: 'Stephen Curry', teams: ['GSW'], g: 79, mp: 2700, value: 30.06 },
    { rank: 2, player_id: 'hardeja01', player_name: 'James Harden', teams: ['HOU'], g: 82, mp: 3125, value: 29.02 },
  ],
}

export const search: Page<PlayerSearchItem> = {
  total: 2,
  items: [
    { player_id: 'curryst01', player_name: 'Stephen Curry', position: 'G', from_season: 2010, to_season: 2027,
      hall_of_fame: false },
    { player_id: 'curryde01', player_name: 'Dell Curry', position: 'G', from_season: 1987, to_season: 2002,
      hall_of_fame: false },
  ],
}

// el n.º 1 y el 2 con su equipo de la temporada siguiente; uno que nunca jugó (sin ficha); al final de su ronda,
// una elección sin número de un equipo sin temporada en Gold (como 'CHA' en el draft de 2026) y, al final del draft,
// una sin ronda (como las 17 de 1949)
export const draft2003: Draft = {
  season: 2003, previous: 2002, next: null, years: [2003, 2002, 1980],
  picks: [
    { round: 1, overall_pick: 1, team_abbr: 'CLE', team_season: 2004, player_id: 'jamesle01',
      player_name: 'LeBron James', college: null },
    { round: 1, overall_pick: 2, team_abbr: 'DET', team_season: 2004, player_id: 'milicda01',
      player_name: 'Darko Miličić', college: null },
    { round: 2, overall_pick: 34, team_abbr: 'LAC', team_season: 2004, player_id: null,
      player_name: 'Elegido sin ficha', college: 'Duke' },
    { round: 2, overall_pick: null, team_abbr: 'XXX', team_season: null, player_id: null,
      player_name: 'Elegido sin número', college: null },
    { round: null, overall_pick: null, team_abbr: 'BOS', team_season: 2004, player_id: 'sinronda01',
      player_name: 'Elegido sin ronda', college: null },
  ],
}

export const season2000: Season = {
  season: 2000, league: 'NBA', era: 3, era_name: 'E3', season_complete: true, n_teams: 29, champion_abbr: 'LAL',
  runner_up_abbr: 'IND', finals_result: '4-2',
}

/** El listado de temporadas con 1999-00 (la del empate en mejor novato), en el orden de la API. */
export const seasonsWith2000: Page<Season> = {
  total: 4, items: [seasons.items[0], seasons.items[1], season2000, seasons.items[2]],
}

const winner = (w: Partial<AwardWinner> & Pick<AwardWinner, 'season' | 'award' | 'player_id' | 'player_name'>):
  AwardWinner => ({ teams: [], award_share: null, first_place_votes: null, runners_up: [], ...w })

/** El 2.º o el 3.º de una votación. */
const runnerUp = (rank: number, player_id: string, player_name: string, teams: string[], first_place_votes = 0) =>
  ({ rank, player_id, player_name, teams, first_place_votes })

// de la más reciente a la más antigua y, en cada temporada, en el orden de los premios (como la API); el MVP de las
// Finales, sin votación y con el equipo de la final; mejor novato de 2000 empatado; Mutombo traspasado en 2001 y Magic
// Johnson en 1989, con votos repartidos (42,5): no están en el listado de temporadas, así que no salen en «todos».
// Los 2.º y 3.º, los reales; con el empate de 2000 en el 1.º, Lamar Odom es 3.º y no hay 2.º; hasta 1963 no constan
export const awardWinners: Page<AwardWinner> = {
  total: 9,
  items: [
    winner({ season: 2016, award: 'mvp', player_id: 'curryst01', player_name: 'Stephen Curry', teams: ['GSW'],
      award_share: 1, first_place_votes: 131,
      runners_up: [runnerUp(2, 'leonaka01', 'Kawhi Leonard', ['SAS']),
        runnerUp(3, 'jamesle01', 'LeBron James', ['CLE'])] }),
    winner({ season: 2016, award: 'finals_mvp', player_id: 'jamesle01', player_name: 'LeBron James', teams: ['CLE'] }),
    winner({ season: 2016, award: 'roy', player_id: 'townska01', player_name: 'Karl-Anthony Towns', teams: ['MIN'],
      award_share: 1, first_place_votes: 130, runners_up: [runnerUp(2, 'porzikr01', 'Kristaps Porziņģis', ['NYK']),
        runnerUp(3, 'jokicni01', 'Nikola Jokić', ['DEN'])] }),
    winner({ season: 2001, award: 'dpoy', player_id: 'mutomdi01', player_name: 'Dikembe Mutombo',
      teams: ['ATL', 'PHI'], award_share: 0.39, first_place_votes: 48,
      runners_up: [runnerUp(2, 'garneke01', 'Kevin Garnett', ['MIN'], 26),
        runnerUp(3, 'duncati01', 'Tim Duncan', ['SAS'], 14)] }),
    winner({ season: 2000, award: 'roy', player_id: 'brandel01', player_name: 'Elton Brand', teams: ['CHI'],
      award_share: 0.479, first_place_votes: 58, runners_up: [runnerUp(3, 'odomla01', 'Lamar Odom', ['LAC'], 3)] }),
    winner({ season: 2000, award: 'roy', player_id: 'francst01', player_name: 'Steve Francis', teams: ['HOU'],
      award_share: 0.479, first_place_votes: 58, runners_up: [runnerUp(3, 'odomla01', 'Lamar Odom', ['LAC'], 3)] }),
    winner({ season: 1989, award: 'mvp', player_id: 'johnsma02', player_name: 'Magic Johnson', teams: ['LAL'],
      award_share: 0.782, first_place_votes: 42.5,
      runners_up: [runnerUp(2, 'jordami01', 'Michael Jordan', ['CHI'], 27.5),
        runnerUp(3, 'malonka01', 'Karl Malone', ['UTA'], 5)] }),
    winner({ season: 1955, award: 'roy', player_id: 'pettibo01', player_name: 'Bob Pettit', teams: ['MLH'] }),
    winner({ season: 1950, award: 'roy', player_id: 'grozaal01', player_name: 'Alex Groza', teams: ['INO'] }),
  ],
}

const chosen = (player_id: string, player_name: string, teams: string[], position: string | null = null) =>
  ({ player_id, player_name, position, teams })

/** All-NBA de 2015-16 (la última en estos datos), con parte de los dos primeros quintetos. */
export const allNba2016: SeasonSelections = {
  kind: 'all_nba', season: 2016, previous: 2015, next: null, years: [2016, 2015, 1949],
  groups: [
    { team_number: 1, all_star_team: null, players: [
      chosen('curryst01', 'Stephen Curry', ['GSW'], 'G'), chosen('jamesle01', 'LeBron James', ['CLE'], 'F')] },
    { team_number: 2, all_star_team: null, players: [chosen('duranke01', 'Kevin Durant', ['OKC'], 'F')] },
  ],
}

/** All-Star de 2015-16. */
export const allStar2016: SeasonSelections = {
  kind: 'all_star', season: 2016, previous: 2015, next: null, years: [2016, 2015],
  groups: [
    { team_number: null, all_star_team: 'East', players: [chosen('jamesle01', 'LeBron James', ['CLE'])] },
    { team_number: null, all_star_team: 'West', players: [chosen('curryst01', 'Stephen Curry', ['GSW'])] },
  ],
}

/** 422 con el formato de validación de FastAPI (el de toda la API). */
export const validationError = (msg: string, field = 'stat') => ({
  status: 422,
  body: { detail: [{ type: 'value_error', loc: ['query', field], msg, input: null }] },
})
