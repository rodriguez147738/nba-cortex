import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CareerLeader, CareerLeadersPage, Franchise, FranchiseAward, FranchiseDetail, FranchiseSeason } from '../api/types.gen'
import { mockApi, renderAt } from '../test/api'

const bodyRows = (table: HTMLElement) => within(table).getAllByRole('row').slice(1)
const cells = (row: HTMLElement) => [...row.children].map((c) => c.textContent)

const thunder: Franchise = { franchise_id: 1610612760, team_abbr: 'OKC', team_name: 'Oklahoma City Thunder', active: true,
  names: [{ team_abbr: 'SEA', team_name: 'Seattle SuperSonics', first_season: 1968, last_season: 2008 },
    { team_abbr: 'OKC', team_name: 'Oklahoma City Thunder', first_season: 2009, last_season: 2027 }],
  first_season: 1968, last_season: 2027, n_seasons: 60, n_playoffs: 35, championships: [1979, 2025],
  conference_titles: [1978, 1979, 1996, 2012, 2025], w: 2613, l: 2178, win_pct: 0.545, playoff_w: 197, playoff_l: 182 }
const waterloo: Franchise = { franchise_id: 1610610037, team_abbr: 'WAT', team_name: 'Waterloo Hawks', active: false,
  names: [{ team_abbr: 'WAT', team_name: 'Waterloo Hawks', first_season: 1950, last_season: 1950 }], first_season: 1950,
  last_season: 1950, n_seasons: 1, n_playoffs: 0, championships: [], conference_titles: [], w: 19, l: 43, win_pct: 0.306,
  playoff_w: null, playoff_l: null }

const season = (year: number, rest: Partial<FranchiseSeason>): FranchiseSeason => ({ season: year, team_abbr: 'OKC',
  team_name: 'Oklahoma City Thunder', season_complete: true, conference: 'West', division: 'Northwest', conference_rank: 1,
  division_rank: 1, league_rank: 1, w: 68, l: 14, win_pct: 0.829, playoff_w: null, playoff_l: null, played_play_in: false,
  last_series: null, ...rest })
const seasons = [
  season(2025, { playoff_w: 16, playoff_l: 7, last_series: { series_id: '2025-R4-OKC-IND', stage: 'knockout', round_num: 4,
    round_name: 'Finals', opponent_abbr: 'IND', won: true, series_result: '4-3' } }),
  season(2008, { team_abbr: 'SEA', team_name: 'Seattle SuperSonics', conference_rank: 15, w: 20, l: 62, win_pct: 0.244 }),
]
const award = (year: number, kind: FranchiseAward['kind'], player_id: string, player_name: string,
  rest: Partial<FranchiseAward> = {}): FranchiseAward =>
  ({ season: year, kind, team_number: null, player_id, player_name, teams: ['OKC'], ...rest })
const awards = [
  award(2025, 'mvp', 'gilgesh01', 'Shai Gilgeous-Alexander'), award(2014, 'mvp', 'duranke01', 'Kevin Durant'),
  award(2025, 'all_nba', 'gilgesh01', 'Shai Gilgeous-Alexander', { team_number: 1 }),
  award(2016, 'all_nba', 'westbru01', 'Russell Westbrook', { team_number: 1 }),
  award(2013, 'all_nba', 'westbru01', 'Russell Westbrook', { team_number: 2 }),
  // traspasado: el quinteto, de los dos equipos; el All-Star, solo del que tenía ese día
  award(2003, 'all_nba', 'paytoga01', 'Gary Payton', { team_number: 3, teams: ['SEA', 'MIL'] }),
  award(2003, 'all_star', 'paytoga01', 'Gary Payton', { teams: ['SEA'] }),
]
const detail: FranchiseDetail = { ...thunder, seasons, awards }

const leader = (rank: number, player_id: string, player_name: string, value: number): CareerLeader => ({ rank, player_id,
  player_name, value, g: 821, n_seasons: 11, first_season: 2009, last_season: 2019, games_missing: null })
const page = (stat: string, items: CareerLeader[]): CareerLeadersPage =>
  ({ stat, season_type: 'regular', since: 1947, total: items.length, tied_after: 0, items })
const points = page('pts', [leader(1, 'westbru01', 'Russell Westbrook', 18859), leader(2, 'paytoga01', 'Gary Payton', 18207)])

beforeEach(() => vi.stubGlobal('scrollTo', vi.fn()))

describe('equipos', () => {
  it('desde el menú, los actuales y los que desaparecieron', async () => {
    mockApi({ '/franchises': [thunder, waterloo], '/seasons?limit=500': { total: 0, items: [] } })
    renderAt('/')
    await userEvent.setup().click(within(screen.getByRole('navigation', { name: 'Principal' })).getByRole('link', { name: 'Equipos' }))
    const active = await screen.findByRole('table', { name: 'Equipos actuales' })
    expect(bodyRows(active).map(cells)).toEqual([['Oklahoma City Thunderantes, Seattle SuperSonics', '2', '5', '35', '60',
      '2613-2178', '54,5', '197-182', '1967-68']])
    expect(within(active).getByRole('link', { name: 'Oklahoma City Thunder' })).toHaveAttribute('href', '/equipos/OKC')
    const gone = bodyRows(screen.getByRole('table', { name: 'Equipos que desaparecieron' })).map(cells)
    // sin la columna de los playoffs: ninguno de la tabla los jugó
    expect(gone).toEqual([['Waterloo Hawks', '0', '0', '0', '1', '19-43', '30,6', '1949-50']])
    expect(document.title).toBe('Equipos · NBA Cortex')
  })

  it('un equipo: títulos y, de cada temporada, hasta dónde llegó', async () => {
    mockApi({ '/franchises/SEA': detail })
    renderAt('/equipos/sea')  // vale una abreviatura antigua, y en minúsculas
    expect(await screen.findByRole('heading', { level: 1, name: 'Oklahoma City Thunder' })).toBeInTheDocument()
    expect(screen.getByText('Seattle SuperSonics (1967-68 a 2007-08) · Oklahoma City Thunder (desde 2008-09)')).toBeInTheDocument()
    expect(screen.getByText('Campeonatos').parentElement).toHaveTextContent('Campeonatos21978-79, 2024-25')
    // todas, de después de 1970: ninguna de división
    expect(screen.getByText('Finales de conferencia ganadas').parentElement)
      .toHaveTextContent(/^Finales de conferencia ganadas51977-78, 1978-79, 1995-96, 2011-12, 2024-25$/)
    const table = screen.getByRole('table', { name: 'Temporadas' })
    expect(bodyRows(table).map(cells)).toEqual([
      ['2024-25', 'Oklahoma City Thunder', '68-14', '82,9', '1.º de la Conferencia Oeste', 'Campeón (4-3)', '16-7'],
      ['2007-08', 'Seattle SuperSonics', '20-62', '24,4', '15.º de la Conferencia Oeste', 'No jugó los playoffs', '—']])
    expect(within(table).getByRole('link', { name: '2007-08' })).toHaveAttribute('href', '/equipo/SEA/2008')
    expect(within(table).getByRole('link', { name: 'Campeón (4-3)' })).toHaveAttribute('href', '/playoffs/2025/2025-R4-OKC-IND')
  })

  it('sus líderes: solo las estadísticas con datos, y la lista de una', async () => {
    mockApi({ '/franchises/OKC': detail, '/franchises/OKC/leaders/regular': { season_type: 'regular', stats: [points, page('blk', [])] },
      '/franchises/OKC/leaders/regular/pts?limit=50&offset=0': points })
    renderAt('/equipos/OKC')
    const user = userEvent.setup()
    const views = await screen.findByRole('navigation', { name: 'Qué ver del equipo' })
    await user.click(within(views).getByRole('link', { name: 'Líderes' }))
    const card = await screen.findByRole('region', { name: 'Puntos' })
    expect(within(card).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['18.859Russell Westbrook', '18.207Gary Payton'])
    expect(screen.queryByRole('region', { name: 'Tapones' })).toBeNull()
    await user.click(within(card).getByRole('link', { name: 'Ver la lista completa de puntos' }))
    const table = await screen.findByRole('table', { name: 'Puntos en temporada regular' })
    expect(cells(bodyRows(table)[0])).toEqual(['1. Russell Westbrook', '18.859', '821', '11', '2008-09 a 2018-19'])
    expect(screen.getByRole('link', { name: '← Todas las estadísticas' })).toHaveAttribute('href', '/equipos/OKC?ver=lideres')
    expect(screen.getByRole('link', { name: 'Playoffs' })).toHaveAttribute('href', '/equipos/OKC?ver=lideres&fase=playoffs&stat=pts')
    expect(document.title).toBe('Oklahoma City Thunder: líderes · NBA Cortex')
  })

  it('sin playoffs no hay líderes de playoffs', async () => {
    mockApi({ '/franchises/WAT': { ...waterloo, seasons: [], awards: [] } })
    renderAt('/equipos/WAT?ver=lideres&fase=playoffs')
    expect(await screen.findByText('Este equipo nunca jugó los playoffs.')).toBeInTheDocument()
  })

  it('los premios de sus jugadores', async () => {
    mockApi({ '/franchises/OKC': detail })
    renderAt('/equipos/OKC?ver=premios')
    const mvp = await screen.findByRole('region', { name: 'MVP' })
    expect(within(mvp).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Shai Gilgeous-Alexander2024-25', 'Kevin Durant2013-14'])
    const lineups = screen.getByRole('table', { name: 'All-NBA' })
    expect(within(lineups).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Jugador', 'Veces', '1.º', '2.º',
      '3.º', 'Temporadas'])
    expect(bodyRows(lineups).map(cells)).toEqual([
      ['Russell Westbrook', '2', '1', '1', '', '2012-13, 2015-16'], ['Shai Gilgeous-Alexander', '1', '1', '', '', '2024-25'],
      ['Gary Payton', '1', '', '', '1', '2002-03 (SEA y MIL)']])
    expect(cells(bodyRows(screen.getByRole('table', { name: 'All-Star' }))[0])).toEqual(['Gary Payton', '1', '2002-03'])
    expect(screen.getByText(/Con dos equipos entre paréntesis/)).not.toHaveTextContent(/Magic Johnson/)
    expect(screen.queryByRole('region', { name: 'DPOY' })).toBeNull()
  })

  it('el All-Star de 1992 de Magic Johnson, ya retirado', async () => {
    mockApi({ '/franchises/LAL': { ...detail, awards: [award(1992, 'all_star', 'johnsma02', 'Magic Johnson', { teams: ['LAL'] })] } })
    renderAt('/equipos/LAL?ver=premios')
    expect(await screen.findByText(/All-Star de 1992 ya retirado, sin jugar esa temporada: cuenta para los Lakers/)).toBeInTheDocument()
  })

  it('jugó los playoffs, pero nadie hizo un triple-doble en ellos', async () => {
    mockApi({ '/franchises/OKC': detail, '/franchises/OKC/leaders/playoffs/triple_doubles?limit=50&offset=0':
      { ...page('triple_doubles', []), season_type: 'playoffs', since: 1951 } })
    renderAt('/equipos/OKC?ver=lideres&fase=playoffs&stat=triple_doubles')
    // no faltan datos: es que no hay ninguno
    expect(await screen.findByText('No consta ningún jugador con esta estadística.')).toBeInTheDocument()
  })

  it('un equipo sin premios, uno que no existe y una abreviatura que no lo es', async () => {
    const fetchMock = mockApi({ '/franchises/WAT': { ...waterloo, seasons: [], awards: [] },
      '/franchises/XXX': { status: 404, body: { detail: 'No existe la franquicia XXX' } } })
    const { unmount } = renderAt('/equipos/WAT?ver=premios')
    expect(await screen.findByText('Ningún jugador ganó un premio con este equipo.')).toBeInTheDocument()
    unmount()
    const missing = renderAt('/equipos/XXX')
    expect(await screen.findByText(/No existe la franquicia XXX/)).toBeInTheDocument()
    missing.unmount()
    const calls = fetchMock.mock.calls.length
    renderAt('/equipos/LAKERS')
    expect(await screen.findByText(/abreviatura de 2 a 4 letras/)).toBeInTheDocument()
    expect(fetchMock.mock.calls.length).toBe(calls)
  })
})
