import { describe, expect, it } from 'vitest'

import type { FranchiseAward, FranchiseSeason } from '../api/types.gen'
import { awardedPlayers, formerNames, namesWithYears, readFranchiseQuery, seasonOutcome, seasonRank, seasonRuns, winSeasons }
  from './franchises'
import { careerNote } from './history'
import { to } from './routes'

const query = (text = '') => readFranchiseQuery(new URLSearchParams(text))

describe('dirección de un equipo', () => {
  it('se escribe y se lee igual', () => {
    expect(to.franchises()).toBe('/equipos')
    expect(to.franchise('LAL')).toBe('/equipos/LAL')
    expect(to.franchise('LAL', { view: 'premios' })).toBe('/equipos/LAL?ver=premios')
    const leaders = { view: 'lideres', phase: 'playoffs', stat: 'ast', offset: 50 } as const
    expect(to.franchise('LAL', leaders)).toBe('/equipos/LAL?ver=lideres&fase=playoffs&stat=ast&desde=50')
    expect(query('ver=lideres&fase=playoffs&stat=ast&desde=50')).toEqual(leaders)
  })

  it('lo que no vale, por defecto', () => {
    const nothing = { view: 'temporadas', phase: 'regular', stat: null, offset: 0 }
    expect(query()).toEqual(nothing)
    // el +/- no es un total de carrera
    expect(query('ver=otra&fase=play_in&stat=plus_minus&desde=-1')).toEqual(nothing)
  })
})

describe('nombres y temporadas', () => {
  const name = (team_name: string, first_season: number, last_season: number) =>
    ({ team_abbr: 'XXX', team_name, first_season, last_season })
  const hornets = { team_name: 'Charlotte Hornets', active: true, names: [name('Charlotte Hornets', 1989, 2002),
    name('Charlotte Bobcats', 2005, 2014), name('Charlotte Hornets', 2015, 2027)] }

  it('los nombres que ya no tiene, y todos con sus años', () => {
    expect(formerNames(hornets)).toEqual(['Charlotte Bobcats'])
    expect(namesWithYears(hornets)).toBe('Charlotte Hornets (1988-89 a 2001-02) · Charlotte Bobcats (2004-05 a 2013-14) · '
      + 'Charlotte Hornets (desde 2014-15)')
    expect(namesWithYears({ active: false, names: [name('Waterloo Hawks', 1950, 1950)] })).toBe('Waterloo Hawks (1949-50)')
  })

  it('junta tres o más seguidas', () => {
    expect(seasonRuns([2002, 2000, 2001, 1980, 1987, 1988])).toEqual(['1979-80', '1986-87', '1987-88', '1999-00 a 2001-02'])
    expect(seasonRuns([])).toEqual([])
  })
})

describe('cómo acabó cada temporada', () => {
  const season = (rest: Partial<FranchiseSeason>): FranchiseSeason => ({ season: 2016, team_abbr: 'GSW',
    team_name: 'Golden State Warriors', season_complete: true, conference: 'West', division: 'Pacific', conference_rank: 1,
    division_rank: 1, league_rank: 1, w: 73, l: 9, win_pct: 0.89, playoff_w: null, playoff_l: null, played_play_in: false,
    last_series: null, ...rest })
  const series = (round_name: string, won: boolean, series_result = '4-3') => ({ series_id: 'x', stage: 'knockout', round_num: 1,
    round_name, opponent_abbr: 'CLE', won, series_result })

  it('hasta dónde llegó o que no se clasificó', () => {
    expect(seasonOutcome(season({ last_series: series('Finals', true) }))).toBe('Campeón (4-3)')
    expect(seasonOutcome(season({ last_series: series('Finals', false) }))).toBe('Subcampeón (4-3)')
    expect(seasonOutcome(season({ last_series: series('First Round', false, '3-1') }))).toBe('Eliminado en la primera ronda (3-1)')
    expect(seasonOutcome(season({}))).toBe('No jugó los playoffs')
    expect(seasonOutcome(season({ played_play_in: true }))).toBe('Eliminado en el play-in')
    expect(seasonOutcome(season({ season_complete: false, played_play_in: null }))).toBe('Temporada en curso')
    expect(seasonOutcome(season({ w: null, l: null }))).toBe('Se retiró a mitad de temporada')
  })

  it('su puesto: en la conferencia o, antes de que las hubiera, en la división', () => {
    expect(seasonRank(season({ conference_rank: 3 }))).toBe('3.º de la Conferencia Oeste')
    expect(seasonRank(season({ conference: null, conference_rank: null, division: 'Western', division_rank: 2 })))
      .toBe('2.º de la División Oeste')
    // en curso no hay puestos
    expect(seasonRank(season({ conference_rank: null }))).toBeNull()
  })
})

describe('premios', () => {
  const award = (player_name: string, season: number, rest: Partial<FranchiseAward> = {}): FranchiseAward =>
    ({ season, kind: 'mvp', team_number: null, player_id: player_name.toLowerCase(), player_name, teams: ['PHI'], ...rest })

  it('por jugador: de más a menos veces y, a igualdad, el más reciente', () => {
    const awards = [award('Embiid', 2023), award('Iverson', 2001), award('Wilt', 1968), award('Wilt', 1967),
      award('Mutombo', 2001, { kind: 'dpoy' })]
    expect(awardedPlayers(awards, 'mvp').map((p) => [p.player_name, p.wins.map((w) => w.season)])).toEqual([
      ['Wilt', [1967, 1968]], ['Embiid', [2023]], ['Iverson', [2001]]])
    expect(awardedPlayers(awards, 'roy')).toEqual([])
  })

  it('las temporadas con otro equipo dicen con cuál', () => {
    const wins = [award('Mutombo', 2001, { teams: ['ATL', 'PHI'] }), award('Mutombo', 2002), award('Mutombo', 1999)]
    expect(winSeasons(wins)).toEqual(['1998-99', '2000-01 (ATL y PHI)', '2001-02'])
  })
})

describe('la nota de una lista de una franquicia', () => {
  it('no explica lo que pasaba antes de que existiera', () => {
    const since = (year: number, games_missing: number | null = null) => ({ since: year, items: [{ games_missing }] })
    expect(careerNote('stl', since(1974), 1967)).toBe('Se registran desde la temporada 1973-74.')
    expect(careerNote('stl', since(1974), 1989)).toBe('')
    expect(careerNote('wins', since(1947), 1989)).toBe('Partidos ganados de los que jugó.')
    expect(careerNote('wins', since(1947), 1967)).toContain('le puede faltar alguna victoria')
    expect(careerNote('double_doubles', since(1951, 0), 2003)).toMatch(/robos y tapones\.$/)
    expect(careerNote('double_doubles', since(1951, 2), 1967)).toMatch(/robos y tapones\. En algunos partidos antiguos/)
    expect(careerNote('double_doubles', since(1951, 2))).toContain('Se cuentan desde la temporada 1950-51')
  })
})
