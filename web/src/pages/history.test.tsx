import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CareerLeader, CareerLeadersPage, CareerLeadersSummary, GameHigh, GameHighsPage, GameHighsSummary,
  SeasonHigh, SeasonHighsPage, SeasonHighsSummary } from '../api/types.gen'
import { mockApi, renderAt } from '../test/api'

const bodyRows = (table: HTMLElement) => within(table).getAllByRole('row').slice(1)
const cells = (row: HTMLElement) => [...row.children].map((c) => c.textContent)

const career = (rank: number, player_id: string, player_name: string, value: number,
  rest: Partial<CareerLeader> = {}): CareerLeader =>
  ({ rank, player_id, player_name, value, g: 1560, n_seasons: 20, first_season: 1970, last_season: 1989,
    games_missing: null, ...rest })
const kareem = career(1, 'abdulka01', 'Kareem Abdul-Jabbar', 38387)
const careerPage = (stat: string, items: CareerLeader[], rest: Partial<CareerLeadersPage> = {}): CareerLeadersPage =>
  ({ stat, season_type: 'regular', since: 1947, total: items.length, tied_after: 0, items, ...rest })
const careerSummary: CareerLeadersSummary = { season_type: 'regular', stats: [
  careerPage('pts', [kareem, career(2, 'malonka01', 'Karl Malone', 36928)]),
  // empatados en el primer puesto: salen los dos
  careerPage('blk', [career(1, 'olajuha01', 'Hakeem Olajuwon', 3830), career(1, 'mutomdi01', 'Dikembe Mutombo', 3830)]),
] }

const wilt1962: SeasonHigh = { rank: 1, player_id: 'chambwi01', player_name: 'Wilt Chamberlain', value: 50.3625,
  season: 1962, teams: ['PHW'], g: 80, games_missing: null }
const wilt1965: SeasonHigh = { ...wilt1962, rank: 2, value: 34.7123, season: 1965, teams: ['SFW', 'PHI'], g: 73 }
const seasonPage: SeasonHighsPage = { stat: 'pts', season_type: 'regular', since: 1947, total: 500,
  tied_after: 0, items: [wilt1962, wilt1965] }
const seasonSummary: SeasonHighsSummary = { season_type: 'regular', stats: [seasonPage] }

const wilt100: GameHigh = { rank: 1, player_id: 'chambwi01', player_name: 'Wilt Chamberlain', value: 100,
  game_id: '0026100492', season: 1962, game_date: '1962-03-02', team_abbr: 'PHW', opp_team_abbr: 'NYK', is_home: true,
  win: true, team_pts: 169, opp_pts: 147 }
const wilt78: GameHigh = { ...wilt100, rank: 2, value: 78, game_id: '0026100214', game_date: '1961-12-08',
  opp_team_abbr: 'LAL', is_home: false, win: false, team_pts: 147, opp_pts: 151 }
const gamePage: GameHighsPage = { stat: 'pts', season_type: 'regular', complete_since: 1955, total: 500,
  tied_after: 0, items: [wilt100, wilt78] }
const gameSummary: GameHighsSummary = { season_type: 'regular', stats: [gamePage] }

const urls = (fetchMock: ReturnType<typeof mockApi>) => fetchMock.mock.calls.map(([url]) => String(url))

beforeEach(() => vi.stubGlobal('scrollTo', vi.fn()))

describe('históricos: la portada', () => {
  it('desde el menú, dos columnas con el número 1 de cada récord', async () => {
    mockApi({ '/career-leaders/regular': careerSummary,
      '/career-leaders/playoffs': { season_type: 'playoffs', stats: [careerPage('pts', [career(1, 'jordami01', 'Michael Jordan', 5987)])] },
      '/seasons?limit=500': { total: 0, items: [] } })
    renderAt('/')
    await userEvent.setup().click(within(screen.getByRole('navigation', { name: 'Principal' }))
      .getByRole('link', { name: 'Históricos' }))
    const regular = screen.getByRole('region', { name: 'Récords en temporada regular' })
    expect(await within(regular).findByRole('link', { name: 'Kareem Abdul-Jabbar' })).toHaveAttribute('href', '/jugador/abdulka01')
    expect(within(regular).queryByText('Karl Malone')).toBeNull()  // el segundo no es un récord
    const rows = within(regular).getAllByRole('listitem').map((li) => li.textContent)
    expect(rows).toEqual(['PuntosKareem Abdul-Jabbar38.387', 'TaponesHakeem OlajuwonDikembe Mutombo3830'])
    expect(within(regular).getByRole('link', { name: 'Puntos' })).toHaveAttribute('href', '/historicos/regular?stat=pts')
    const playoffs = screen.getByRole('region', { name: 'Récords en playoffs' })
    expect(await within(playoffs).findByText('Michael Jordan')).toBeInTheDocument()
    expect(within(playoffs).getByRole('link', { name: 'Ver todos los de playoffs' })).toHaveAttribute('href', '/historicos/playoffs')
    await waitFor(() => expect(document.title).toBe('Históricos · NBA Cortex'))
  })

  it('en un partido: la marca lleva a su partido y las pestañas conservan de qué son los récords', async () => {
    const fetchMock = mockApi({ '/game-highs/regular': gameSummary })
    renderAt('/historicos?en=partido')
    const regular = screen.getByRole('region', { name: 'Récords en temporada regular' })
    expect(await within(regular).findByRole('link', { name: '2 mar 1962, contra NYK' })).toHaveAttribute('href', '/partido/0026100492')
    expect(within(regular).getByRole('link', { name: 'Puntos' })).toHaveAttribute('href', '/historicos/regular?en=partido&stat=pts')
    const tabs = screen.getByRole('navigation', { name: 'Récords de carrera, de una temporada o de un partido' })
    expect(within(tabs).getAllByRole('link').map((a) => [a.textContent, a.getAttribute('href'), a.getAttribute('aria-current')]))
      .toEqual([['En toda la carrera', '/historicos', null], ['En una temporada', '/historicos?en=temporada', null],
        ['En un partido', '/historicos?en=partido', 'page']])
    expect(urls(fetchMock)).toEqual(expect.arrayContaining(['/api/v1/game-highs/regular', '/api/v1/game-highs/playoffs']))
    // la columna que falla lo dice sin llevarse la otra
    expect(await within(screen.getByRole('region', { name: 'Récords en playoffs' })).findByRole('alert')).toBeInTheDocument()
  })
})

describe('históricos: los empates que no caben', () => {
  const twenties = [wilt100, { ...wilt100, game_id: '0040200001' }].map((r) => ({ ...r, value: 20 }))
  const rebounds: GameHighsPage = { ...gamePage, stat: 'trb', items: twenties, tied_after: 5 }

  it('en la portada, si empatan todos los del resumen, dice cuántos más hay', async () => {
    mockApi({ '/game-highs/regular': { season_type: 'regular', stats: [rebounds, { ...gamePage, tied_after: 3 }] } })
    renderAt('/historicos?en=partido')
    const regular = screen.getByRole('region', { name: 'Récords en temporada regular' })
    expect(await within(regular).findByText('y 5 más')).toBeInTheDocument()
    // en puntos el récord es uno solo: los que empatan son los del final
    expect(within(regular).queryByText('y 3 más')).toBeNull()
  })

  it('en su tarjeta y en la última página de la lista', async () => {
    mockApi({ '/game-highs/regular': { season_type: 'regular', stats: [rebounds, gamePage] },
      '/game-highs/regular/trb': { ...rebounds, total: 52 } })
    renderAt('/historicos/regular?en=partido')
    expect(within(await screen.findByRole('region', { name: 'Rebotes' })).getByText('Otras 5 marcas igualan la última.')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Puntos' })).queryByText(/igualan/)).toBeNull()
    await userEvent.setup().click(screen.getByRole('link', { name: 'Ver la lista completa de rebotes' }))
    // la primera página no es el final de la lista
    expect(await screen.findByRole('table')).toBeInTheDocument()
    expect(screen.queryByText(/No caben en la lista/)).toBeNull()
    await userEvent.setup().click(screen.getByRole('link', { name: 'Siguientes →' }))
    expect(await screen.findByText('Otras 5 marcas igualan la última. No caben en la lista: a igualdad, entra lo más antiguo.')).toBeInTheDocument()
  })
})

describe('históricos: sin datos', () => {
  const empty: GameHighsPage = { ...gamePage, total: 0, items: [] }

  it('la portada, también si solo hay récords de estadísticas que no enseña', async () => {
    mockApi({ '/game-highs/regular': { season_type: 'regular', stats: [empty, { ...gamePage, stat: 'fga' }] } })
    renderAt('/historicos?en=partido')
    const regular = screen.getByRole('region', { name: 'Récords en temporada regular' })
    expect(await within(regular).findByText('Aún no hay récords en temporada regular.')).toBeInTheDocument()
  })

  it('la portada, cada tarjeta y la lista lo dicen', async () => {
    mockApi({ '/game-highs/regular': { season_type: 'regular', stats: [empty] }, '/game-highs/regular/pts': empty })
    renderAt('/historicos?en=partido')
    const regular = screen.getByRole('region', { name: 'Récords en temporada regular' })
    expect(await within(regular).findByText('Aún no hay récords en temporada regular.')).toBeInTheDocument()
    expect(within(regular).queryByRole('list')).toBeNull()
    await userEvent.setup().click(within(regular).getByRole('link', { name: 'Ver todos los de temporada regular' }))
    const points = await screen.findByRole('region', { name: 'Puntos' })
    expect(within(points).getByText('No consta ningún jugador con esta estadística.')).toBeInTheDocument()
    await userEvent.setup().click(within(points).getByRole('link', { name: 'Ver la lista completa de puntos' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Puntos en un partido de temporada regular' })).toBeInTheDocument()
    expect(await screen.findByText('No consta ningún jugador con esta estadística.')).toBeInTheDocument()
    expect(screen.queryByText(/La lista no llega/)).toBeNull()
  })
})

describe('históricos: los récords de una fase', () => {
  it('los cinco primeros de cada estadística, por grupos, con los empatados en el mismo puesto', async () => {
    mockApi({ '/career-leaders/regular': careerSummary })
    renderAt('/historicos/regular')
    const blocks = await screen.findByRole('region', { name: 'Tapones' })
    expect(within(blocks).getAllByRole('listitem').map((li) => (li as HTMLLIElement).value)).toEqual([1, 1])
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(
      ['Puntos y partidos', 'Tiro', 'Rebotes y asistencias', 'Triples-dobles y dobles-dobles',
        'Robos, tapones, pérdidas y faltas'])
    expect(within(blocks).getByRole('link', { name: 'Ver la lista completa de tapones' })).toHaveAttribute('href', '/historicos/regular?stat=blk')
    const phases = screen.getByRole('navigation', { name: 'Temporada regular o playoffs' })
    expect(within(phases).getByRole('link', { name: 'Temporada regular' })).toHaveAttribute('aria-current', 'page')
    expect(within(phases).getByRole('link', { name: 'Playoffs' })).toHaveAttribute('href', '/historicos/playoffs')
  })

  it('en una temporada: promedios con dos decimales, con su temporada y sus equipos', async () => {
    mockApi({ '/season-highs/regular': seasonSummary })
    renderAt('/historicos/regular?en=temporada')
    const points = await screen.findByRole('region', { name: 'Puntos' })
    expect(within(points).getAllByRole('listitem').map((li) => li.textContent)).toEqual(
      ['50,36Wilt Chamberlain1961-62, PHW', '34,71Wilt Chamberlain1964-65, SFW y PHI'])
    expect(within(points).getByRole('link', { name: '1961-62, PHW' })).toHaveAttribute('href', '/temporada/1962')
  })

  it('una fase que no existe no llega a la API ni deja el título de la página anterior', async () => {
    const fetchMock = mockApi({})
    document.title = 'Históricos: récords en temporada regular · NBA Cortex'
    renderAt('/historicos/play_in')
    expect(screen.getByRole('alert')).toHaveTextContent('Los históricos son de temporada regular o de playoffs.')
    expect(fetchMock).not.toHaveBeenCalled()
    await waitFor(() => expect(document.title).toBe('NBA Cortex'))
  })
})

describe('históricos: la lista de una estadística', () => {
  it('las victorias, con los partidos de los que no consta el resultado', async () => {
    const wins = careerPage('wins', [career(1, 'abdulka01', 'Kareem Abdul-Jabbar', 1074, { games_missing: 0 }),
      career(2, 'russebi01', 'Bill Russell', 706, { g: 963, n_seasons: 13, first_season: 1957, last_season: 1969, games_missing: 5 })],
    { total: 120 })
    const fetchMock = mockApi({ '/career-leaders/regular/wins': wins })
    renderAt('/historicos/regular?stat=wins')
    const rows = bodyRows(await screen.findByRole('table', { name: 'Victorias en temporada regular' }))
    expect(cells(rows[0])).toEqual(['1. Kareem Abdul-Jabbar', '1074', '1560', '', '20', '1969-70 a 1988-89'])
    expect(cells(rows[1])).toEqual(['2. Bill Russell', '706', '963', '5', '13', '1956-57 a 1968-69'])
    expect(screen.getByText(/a quien jugó entonces le puede faltar alguna victoria/)).toBeInTheDocument()
    expect(urls(fetchMock)).toEqual(['/api/v1/career-leaders/regular/wins?limit=50&offset=0'])
    expect(within(screen.getByRole('navigation', { name: 'Más resultados' })).getByRole('link', { name: 'Siguientes →' }))
      .toHaveAttribute('href', '/historicos/regular?stat=wins&desde=50')
    // las victorias solo existen de carrera: las otras pestañas van a todos los récords; la de playoffs las conserva
    expect(screen.getByRole('link', { name: 'En una temporada' })).toHaveAttribute('href', '/historicos/regular?en=temporada')
    expect(screen.getByRole('link', { name: 'Playoffs' })).toHaveAttribute('href', '/historicos/playoffs?stat=wins')
  })

  it('los partidos jugados no repiten la columna, ni salen los partidos sin datos', async () => {
    mockApi({ '/career-leaders/regular/g': careerPage('g', [career(1, 'parisro01', 'Robert Parish', 1611, { g: 1611 })]) })
    renderAt('/historicos/regular?stat=g')
    const table = await screen.findByRole('table', { name: 'Partidos jugados en temporada regular' })
    expect(within(table).getAllByRole('columnheader').map((th) => th.textContent)).toEqual(['Jugador', 'Total', 'Temp.', 'Años'])
  })

  it('en una temporada: el mínimo de partidos y los equipos del traspasado, cada uno con su enlace', async () => {
    mockApi({ '/season-highs/regular/pts': seasonPage })
    renderAt('/historicos/regular?en=temporada&stat=pts')
    const table = await screen.findByRole('table', { name: 'Puntos por partido en una temporada regular' })
    expect(bodyRows(table).map(cells)).toEqual([
      ['1. Wilt Chamberlain', '50,36', '1961-62', 'PHW', '80'], ['2. Wilt Chamberlain', '34,71', '1964-65', 'SFW · PHI', '73']])
    expect(within(table).getByRole('link', { name: 'PHI' })).toHaveAttribute('href', '/equipo/PHI/1965')
    expect(screen.getByText(/Los 500 mejores promedios de una temporada\. Mínimo para entrar: 55 partidos/)).toBeInTheDocument()
  })

  it('los dobles-dobles de una temporada: cuántos, no un promedio, y los partidos en duda', async () => {
    mockApi({ '/season-highs/regular/double_doubles': { ...seasonPage, stat: 'double_doubles', since: 1951, items: [
      { ...wilt1962, value: 80, games_missing: 0 }, { ...wilt1965, player_id: 'bellawa01', player_name: 'Walt Bellamy', value: 73, games_missing: 3 }] } })
    renderAt('/historicos/regular?en=temporada&stat=double_doubles')
    const table = await screen.findByRole('table', { name: 'Dobles-dobles en una temporada regular' })
    expect(within(table).getAllByRole('columnheader').map((th) => th.textContent)).toEqual(
      ['Jugador', 'Total', 'Temporada', 'Equipos', 'PJ', 'Sin datos'])
    expect(bodyRows(table).map(cells)).toEqual([['1. Wilt Chamberlain', '80', '1961-62', 'PHW', '80', ''],
      ['2. Walt Bellamy', '73', '1964-65', 'SFW · PHI', '73', '3']])
    expect(screen.getByText(/^Las 500 temporadas con más dobles-dobles\. Un doble-doble es llegar a 10 o más en dos/)).toBeInTheDocument()
  })

  it('en un partido: fecha, rival (@ si jugó fuera) y resultado', async () => {
    const fetchMock = mockApi({ '/game-highs/regular/pts': gamePage, '/game-highs/regular/ast': { ...gamePage, stat: 'ast' } })
    renderAt('/historicos/regular?en=partido&stat=pts')
    const table = await screen.findByRole('table', { name: 'Puntos en un partido de temporada regular' })
    expect(bodyRows(table).map(cells)).toEqual([
      ['1. Wilt Chamberlain', '100', '2 mar 1962', 'PHW', 'NYK', 'V 169-147'],
      ['2. Wilt Chamberlain', '78', '8 dic 1961', 'PHW', '@ LAL', 'D 147-151']])
    expect(screen.getByText(/como los 63 puntos de Joe Fulks en 1949/)).toBeInTheDocument()
    // otra estadística: la misma página, desde el principio
    await userEvent.setup().selectOptions(screen.getByRole('combobox', { name: 'Estadística' }), 'ast')
    expect(await screen.findByRole('heading', { level: 1, name: 'Asistencias en un partido de temporada regular' })).toBeInTheDocument()
    expect(urls(fetchMock).at(-1)).toBe('/api/v1/game-highs/regular/ast?limit=50&offset=0')
  })

  it('más allá del final, lo dice y ofrece volver', async () => {
    mockApi({ '/game-highs/regular/pts': { ...gamePage, items: [] } })
    renderAt('/historicos/regular?en=partido&stat=pts&desde=600')
    expect(await screen.findByText(/La lista no llega hasta el puesto 601: tiene 500\./)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Volver al principio' })).toHaveAttribute('href', '/historicos/regular?en=partido&stat=pts')
  })
})
