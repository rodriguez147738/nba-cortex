import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { SeasonDetail } from '../api/types.gen'
import { today } from '../lib/format'
import { mockApi, renderAt } from '../test/api'
import {
  day20071114, days20071114, durant, g7Detail, gsw2016, oldGame, playoffs1954, playoffs2016, ptsLeaders2016, search,
  season1955, season2016, seasons, undrafted, validationError,
} from '../test/fixtures'

const bodyRows = (table: HTMLElement) => within(table).getAllByRole('row').slice(1)
const cells = (row: HTMLElement) => [...row.children].map((c) => c.textContent)

describe('partido', () => {
  it('marcador, box score de cada equipo, totales y bajas', async () => {
    mockApi({ '/games/0041500407': g7Detail })
    renderAt('/partido/0041500407')
    const cle = await screen.findByRole('table', { name: 'Box score · CLE' })
    expect(screen.getByRole('table', { name: 'Box score · GSW' })).toBeInTheDocument()
    expect(within(cle).getByRole('link', { name: 'LeBron James' })).toHaveAttribute('href', '/jugador/jamesle01')
    // un jugador sin ficha en Basketball-Reference no se enlaza
    expect(within(cle).getByText('Sin Ficha').closest('a')).toBeNull()
    expect(cells(bodyRows(cle)[0])).toContain('46:57')
    expect(cells(bodyRows(cle)[0])).toContain('+4')
    // fila de totales del equipo
    expect(cells(within(cle).getAllByRole('row').at(-1)!)).toEqual(expect.arrayContaining(['Total del equipo', '93', '33-82']))
    expect(screen.getByText('Inactivo · Lesión o enfermedad')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Partido 7 de la serie' })).toHaveAttribute('href', '/playoffs/2016/2016-R4-CLE-GSW')
    expect(screen.getByText(/19\.596 espectadores/)).toBeInTheDocument()
    // el título se pone en un efecto: se espera a que llegue
    await waitFor(() => expect(document.title).toBe('CLE 93 - 89 GSW, 19 jun 2016 · NBA Cortex'))
  })

  it('un partido que no existe', async () => {
    mockApi({})
    renderAt('/partido/0000000000')
    expect(await screen.findByRole('alert')).toHaveTextContent('No existe /games/0000000000')
  })

  it('bajas sin equipo conocido: sin enlace', async () => {
    mockApi({ '/games/0041500407': { ...g7Detail, absences: [{ ...g7Detail.absences[0], team_abbr: null }] } })
    renderAt('/partido/0041500407')
    const absences = await screen.findByRole('region', { name: 'Bajas' })
    expect(within(absences).getByRole('heading', { level: 3 })).toHaveTextContent('—')
    expect(within(absences).queryAllByRole('link').map((a) => a.getAttribute('href')))
      .not.toContainEqual(expect.stringContaining('/equipo/'))
  })
})

describe('identificadores de la dirección', () => {
  it.each([
    ['/partido/123', '10 cifras'],
    ['/jugador/LeBron', 'jamesle01'],
    ['/equipo/GOLDEN/2016', 'GSW'],
  ])('%s: mal formado, no llega a la API', (path, message) => {
    const fetchMock = mockApi({})
    renderAt(path)
    expect(screen.getByRole('alert')).toHaveTextContent(message)
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('jugador', () => {
  it('traspasado: la fila TOT es el total (sin enlace) y debajo cada equipo', async () => {
    mockApi({ '/players/duranke01': durant })
    renderAt('/jugador/duranke01')
    expect(await screen.findByRole('heading', { level: 1, name: 'Kevin Durant' })).toBeInTheDocument()
    const rows = bodyRows(screen.getByRole('table', { name: 'Temporada regular' }))
    expect(rows.map((r) => r.children[1].textContent)).toEqual(['Total (2 eq.)', 'BRK', 'PHO'])
    expect(within(rows[0]).queryAllByRole('link').map((a) => a.textContent)).toEqual(['2022-23'])
    expect(within(rows[1]).getByRole('link', { name: 'BRK' })).toHaveAttribute('href', '/equipo/BRK/2023')
    expect(rows[1]).toHaveClass('sub-row')
    expect(screen.getByText('2007 · 1.ª ronda · n.º 2')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Palmarés' })).getByText('MVP')).toBeInTheDocument()
  })

  it('cambia a playoffs', async () => {
    mockApi({ '/players/duranke01': durant })
    renderAt('/jugador/duranke01')
    await userEvent.setup().click(await screen.findByRole('radio', { name: 'Playoffs' }))
    const rows = bodyRows(screen.getByRole('table', { name: 'Playoffs' }))
    expect(rows).toHaveLength(1)
    expect(rows[0].children[1].textContent).toBe('PHO')
  })

  it('no drafteado y sin premios', async () => {
    mockApi({ '/players/mccontj01': undrafted })
    renderAt('/jugador/mccontj01')
    expect(await screen.findByText('No drafteado')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Palmarés' })).toBeNull()
    expect(screen.queryByRole('radio', { name: 'Playoffs' })).toBeNull()
  })
})

describe('día', () => {
  it('partidos del día y saltos a los días con partidos', async () => {
    mockApi({ '/games?date=2007-11-14&limit=500': day20071114, '/games/adjacent-days?date=2007-11-14': days20071114 })
    renderAt('/dia/2007-11-14')
    expect(screen.getByRole('heading', { level: 1, name: 'Miércoles, 14 de noviembre de 2007' })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Box score: UTA en TOR' })).toHaveAttribute('href', '/partido/0020700104')
    expect(await screen.findByRole('link', { name: '← 13 nov 2007' })).toHaveAttribute('href', '/dia/2007-11-13')
    expect(screen.getByRole('link', { name: '15 nov 2007 →' })).toHaveAttribute('href', '/dia/2007-11-15')
    expect(screen.getByRole('link', { name: 'UTA' }).closest('.score-row')).toHaveClass('winner')
    expect(screen.getByRole('link', { name: '2007-08' })).toHaveAttribute('href', '/temporada/2008')
  })

  it('un día sin partidos', async () => {
    mockApi({ '/games': { items: [], total: 0 }, '/games/adjacent-days': { date: '2016-07-01', previous: '2016-06-19',
      next: '2016-10-25' } })
    renderAt('/dia/2016-07-01')
    expect(await screen.findByText(/No hay partidos registrados este día/)).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: '25 oct 2016 →' })).toBeInTheDocument()
  })

  it('el selector de fecha navega al enviarlo, no mientras se escribe', async () => {
    mockApi({ '/games': { items: [], total: 0 }, '/games/adjacent-days': days20071114 })
    renderAt('/dia/2007-11-14')
    const user = userEvent.setup()
    const input = screen.getByLabelText('Ir a otro día')
    await user.clear(input)
    await user.type(input, '2007-11-20')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('14 de noviembre de 2007')
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('heading', { level: 1, name: 'Martes, 20 de noviembre de 2007' })).toBeInTheDocument()
    expect(screen.getByLabelText('Ir a otro día')).toHaveValue('2007-11-20')
  })

  it('una fecha imposible no llega a la API', () => {
    const fetchMock = mockApi({})
    renderAt('/dia/2015-02-29')
    expect(screen.getByRole('alert')).toHaveTextContent('AAAA-MM-DD')
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('playoffs', () => {
  it('cuadro por rondas con el campeón', async () => {
    mockApi({ '/playoffs/2016': playoffs2016 })
    renderAt('/playoffs/2016')
    expect(await screen.findByRole('heading', { level: 1, name: 'Playoffs 2015-16' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent))
      .toEqual(['Primera ronda', 'Final de conferencia', 'Final'])
    const final = screen.getByRole('link', { name: 'Serie CLE-GSW: partidos' }).closest('li')!
    expect(final).toHaveClass('final')
    expect(final).toHaveTextContent('CLE4GSW3')
  })

  it('la liguilla de 1954 se explica', async () => {
    mockApi({ '/playoffs/1954': playoffs1954 })
    renderAt('/playoffs/1954')
    expect(await screen.findByText(/liguilla de tres equipos/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Liguilla' })).toBeInTheDocument()
  })

  it('temporada en curso, sin series todavía', async () => {
    mockApi({ '/playoffs/2027': { season: 2027, season_complete: false, champion_abbr: null, series: [] } })
    renderAt('/playoffs/2027')
    expect(await screen.findByText('Los playoffs de esta temporada aún no han empezado.')).toBeInTheDocument()
  })

  it('serie: partidos con el marcador de la serie', async () => {
    mockApi({ '/playoffs/2016': playoffs2016 })
    renderAt('/playoffs/2016/2016-R4-CLE-GSW')
    const table = await screen.findByRole('table', { name: 'Partidos de la serie' })
    expect(bodyRows(table).map((r) => r.children[5].textContent)).toEqual([
      'CLE 0-1', 'CLE 0-2', 'CLE 1-2', 'CLE 1-3', 'CLE 2-3', 'CLE 3-3', 'CLE 4-3',
    ])
    expect(within(bodyRows(table)[6]).getByRole('link', { name: '93 - 89' })).toHaveAttribute('href', '/partido/0041500407')
  })

  it('una serie que no existe en esa temporada', async () => {
    mockApi({ '/playoffs/2016': playoffs2016 })
    renderAt('/playoffs/2016/2016-R9-XXX-YYY')
    expect(await screen.findByRole('alert')).toHaveTextContent('No existe la serie 2016-R9-XXX-YYY')
  })
})

describe('temporada', () => {
  it('clasificación por conferencias y líderes; sin tarjeta para lo que no se registraba', async () => {
    mockApi({
      '/seasons/2016': season2016, '/seasons?limit=500': seasons,
      '/leaders/2016?stat=pts&limit=5': ptsLeaders2016,
      '/leaders/2016?stat=trb&limit=5': validationError('Los rebotes no se registraban'),
      '/leaders/2016?stat=ast&limit=5': { ...ptsLeaders2016, stat: 'ast' },
    })
    renderAt('/temporada/2016')
    const east = await screen.findByRole('table', { name: 'Conferencia Este' })
    expect(bodyRows(east).map((r) => r.children[0].textContent)).toEqual(['Cleveland Cavaliers', 'Toronto Raptors'])
    expect(screen.getByRole('table', { name: 'Conferencia Oeste' })).toBeInTheDocument()
    expect(await screen.findByRole('region', { name: 'Líderes en puntos' })).toBeInTheDocument()
    expect(await screen.findByRole('region', { name: 'Líderes en asistencias' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Líderes en rebotes' })).toBeNull()
    expect(screen.getByText(/Campeón:/)).toHaveTextContent('Campeón: CLE · final 4-3 contra GSW')
  })

  it('antes de 1971, por divisiones; el equipo desaparecido, en una nota', async () => {
    mockApi({ '/seasons/1955': season1955, '/seasons?limit=500': seasons })
    renderAt('/temporada/1955')
    const east = await screen.findByRole('table', { name: 'División Este' })
    const [syr, nyk] = bodyRows(east)
    expect(cells(syr)).toEqual(expect.arrayContaining(['Syracuse Nationals', '1.º', '43', '29']))
    expect(cells(nyk)).toEqual(expect.arrayContaining(['New York Knicks', '2.º']))
    expect(screen.getAllByRole('table')).toHaveLength(2)
    expect(screen.getByText(/Sin balance en los datos/)).toHaveTextContent('Sin balance en los datos: Baltimore Bullets.')
    expect(screen.getByRole('link', { name: 'Baltimore Bullets' })).toHaveAttribute('href', '/equipo/BLB/1955')
  })

  it('en curso: sin puestos todavía y en el orden de la API (por % de victorias)', async () => {
    const [, cle, tor] = season2016.standings
    const unranked = { conference_rank: null, division_rank: null, league_rank: null, made_playoffs: false }
    const live: SeasonDetail = {
      ...seasons.items[0],
      standings: [{ ...tor, ...unranked, w: 20, l: 5, win_pct: 0.8 }, { ...cle, ...unranked, w: 18, l: 7, win_pct: 0.72 }],
    }
    mockApi({ '/seasons/2027': live, '/seasons?limit=500': seasons })
    renderAt('/temporada/2027')
    const east = await screen.findByRole('table', { name: 'Conferencia Este' })
    expect(bodyRows(east).map((r) => r.children[0].textContent)).toEqual(['Toronto Raptors', 'Cleveland Cavaliers'])
    const headers = within(east).getAllByRole('columnheader').map((h) => h.textContent ?? '')
    expect(headers.some((h) => h.startsWith('Pto.') || h.startsWith('Liga') || h.startsWith('PO'))).toBe(false)
    expect(screen.getByText('En curso')).toBeInTheDocument()
    expect(screen.queryByText(/Campeón:/)).toBeNull()
  })

  it('un año fuera de rango no llega a la API', () => {
    const fetchMock = mockApi({})
    renderAt('/temporada/1900')
    expect(screen.getByRole('alert')).toHaveTextContent('entre 1947 y 2100')
    expect(fetchMock.mock.calls.map(([url]) => String(url))).not.toContain('/api/v1/seasons/1900')
  })
})

describe('equipo', () => {
  it('balance, cómo acabó, series y plantilla ordenable', async () => {
    mockApi({ '/teams/GSW/2016': gsw2016 })
    renderAt('/equipo/gsw/2016')
    expect(await screen.findByRole('heading', { level: 1, name: 'Golden State Warriors' })).toBeInTheDocument()
    expect(screen.getByText('73-9', { selector: '.stat-value' })).toBeInTheDocument()
    expect(cells(bodyRows(screen.getByRole('table', { name: 'Rendimiento' }))[0]))
      .toEqual(['Temporada regular', '82', '73-9', '89,0', '+10,8', '+10,38', '114,5', '103,8', '+10,7', '99,3'])
    expect(screen.getByText('Subcampeón (4-3)')).toBeInTheDocument()
    expect(screen.getByText('1.º de la Conferencia Oeste')).toBeInTheDocument()
    const roster = screen.getByRole('table', { name: 'Plantilla' })
    expect(bodyRows(roster).map((r) => r.children[0].textContent)).toEqual(['Klay Thompson', 'Stephen Curry'])
    const user = userEvent.setup()
    await user.click(within(roster).getByRole('button', { name: 'Ordenar por Puntos por partido' }))
    expect(bodyRows(roster).map((r) => r.children[0].textContent)).toEqual(['Stephen Curry', 'Klay Thompson'])
    await user.click(screen.getByRole('radio', { name: 'Playoffs' }))
    expect(bodyRows(screen.getByRole('table', { name: 'Plantilla' }))).toHaveLength(1)
  })
})

describe('líderes', () => {
  it('cambiar de estadística pide la nueva a la API', async () => {
    const fetchMock = mockApi({ '/leaders/2016': ptsLeaders2016, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016')
    expect(await screen.findByRole('link', { name: 'Stephen Curry' })).toBeInTheDocument()
    expect(screen.getByText(/Mínimo para entrar: 58 partidos\./)).toBeInTheDocument()
    expect(screen.getByText('30,1')).toBeInTheDocument()
    await userEvent.setup().selectOptions(screen.getByRole('combobox', { name: 'Estadística' }), 'stl')
    const urls = fetchMock.mock.calls.map(([url]) => String(url))
    expect(urls.at(-1)).toBe('/api/v1/leaders/2016?stat=stl&per=game&season_type=regular&limit=50&offset=0')
  })

  it('paginación de 50 en 50, conservando los filtros', async () => {
    const fetchMock = mockApi({ '/leaders/2016': { ...ptsLeaders2016, total: 120 }, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016?stat=ast&tipo=playoffs&desde=50')
    const pager = await screen.findByRole('navigation', { name: 'Más resultados' })
    expect(within(pager).getByText('51-100 de 120')).toBeInTheDocument()
    expect(within(pager).getByRole('link', { name: '← Anteriores' }))
      .toHaveAttribute('href', '/lideres/2016?stat=ast&tipo=playoffs')
    expect(within(pager).getByRole('link', { name: 'Siguientes →' }))
      .toHaveAttribute('href', '/lideres/2016?stat=ast&tipo=playoffs&desde=100')
    expect(fetchMock.mock.calls.map(([url]) => String(url)))
      .toContain('/api/v1/leaders/2016?stat=ast&per=game&season_type=playoffs&limit=50&offset=50')
  })

  it('las avanzadas no tienen promedio ni total', async () => {
    mockApi({ '/leaders/2016': { ...ptsLeaders2016, stat: 'per', per: null } })
    renderAt('/lideres/2016?stat=per&per=total')
    await screen.findByRole('link', { name: 'Stephen Curry' })
    expect(screen.queryByRole('radiogroup', { name: 'Promedio o total' })).toBeNull()
  })

  it('una estadística que no se registraba esa temporada', async () => {
    mockApi({ '/leaders/1960': validationError('Los robos no se registraban antes de 1974') })
    renderAt('/lideres/1960?stat=stl')
    expect(await screen.findByRole('alert')).toHaveTextContent('Los robos no se registraban antes de 1974')
    // los filtros siguen ahí para elegir otra
    expect(screen.getByRole('combobox', { name: 'Estadística' })).toHaveValue('stl')
  })
})

describe('buscador', () => {
  it('sugiere jugadores al escribir y se maneja con el teclado', async () => {
    const fetchMock = mockApi({
      '/players?q=cu&limit=8&offset=0': search,
      '/players/curryst01': { ...durant, player_id: 'curryst01', player_name: 'Stephen Curry' },
      '/seasons?limit=500': seasons,
    })
    renderAt('/temporada/abc')
    const user = userEvent.setup()
    const input = screen.getByRole('combobox', { name: 'Buscar jugador' })
    await user.type(input, 'c')
    await new Promise((r) => setTimeout(r, 300))
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/players?'))).toBe(false)  // 1 letra: nada
    await user.type(input, 'u')
    expect(await screen.findByRole('option', { name: /Stephen Curry/ })).toBeInTheDocument()
    await user.keyboard('{ArrowDown}{Enter}')
    expect(await screen.findByRole('heading', { level: 1, name: 'Stephen Curry' })).toBeInTheDocument()
  })

  it('Enter sin elegir lleva a la página de resultados', async () => {
    mockApi({ '/players': search })
    renderAt('/buscar')
    expect(screen.getByText('Escribe al menos 2 letras o números del nombre.')).toBeInTheDocument()
    const user = userEvent.setup()
    expect(screen.getByRole('search', { name: 'Buscador de la cabecera' })).toBeInTheDocument()
    await user.type(screen.getByRole('combobox', { name: 'Nombre del jugador' }), 'curry{Enter}')
    expect(await screen.findByText('2 jugadores coinciden con «curry».')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Dell Curry' })).toHaveAttribute('href', '/jugador/curryde01')
  })

  it('muchos resultados: paginación de 50 en 50', async () => {
    const many = { items: search.items, total: 120 }
    const fetchMock = mockApi({ '/players': many })
    renderAt('/buscar?q=smith&desde=50')
    const pager = await screen.findByRole('navigation', { name: 'Más resultados' })
    expect(within(pager).getByRole('link', { name: '← Anteriores' })).toHaveAttribute('href', '/buscar?q=smith')
    expect(within(pager).getByRole('link', { name: 'Siguientes →' })).toHaveAttribute('href', '/buscar?q=smith&desde=100')
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/v1/players?q=smith&limit=50&offset=50')
  })

  it('un desplazamiento absurdo en la dirección vuelve al principio', async () => {
    const fetchMock = mockApi({ '/players': search })
    renderAt('/buscar?q=curry&desde=99999999999')
    await screen.findByText('2 jugadores coinciden con «curry».')
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/v1/players?q=curry&limit=50&offset=0')
  })
})

describe('navegación', () => {
  it('/lideres lleva a la última temporada terminada', async () => {
    mockApi({ '/seasons?limit=500': seasons, '/leaders/2016': ptsLeaders2016 })
    renderAt('/lideres')
    expect(await screen.findByRole('heading', { level: 1, name: 'Líderes 2015-16' })).toBeInTheDocument()
  })

  it('/dia lleva al último día con partidos si hoy no hay datos', async () => {
    const date = today()
    mockApi({
      [`/games?date=${date}&limit=500`]: { items: [], total: 0 },
      [`/games/adjacent-days?date=${date}`]: { date, previous: '2007-11-14', next: null },
      '/games?date=2007-11-14&limit=500': day20071114, '/games/adjacent-days?date=2007-11-14': days20071114,
    })
    renderAt('/dia')
    expect(await screen.findByRole('heading', { level: 1, name: 'Miércoles, 14 de noviembre de 2007' })).toBeInTheDocument()
  })

  it('portada: temporadas por décadas con su campeón', async () => {
    mockApi({ '/seasons?limit=500': seasons })
    renderAt('/')
    const decade = await screen.findByRole('region', { name: 'Años 2010' })
    expect(within(decade).getByRole('link', { name: /2015-16/ })).toHaveTextContent('2015-16CLE')
    expect(within(screen.getByRole('region', { name: 'Años 2020' })).getByText('En curso')).toBeInTheDocument()
    const quick = screen.getByRole('complementary', { name: 'Accesos rápidos' })
    expect(within(quick).getByRole('link', { name: /Último campeón/ })).toHaveAttribute('href', '/playoffs/2016')
    expect(within(quick).getByRole('link', { name: /Temporada en curso/ })).toHaveAttribute('href', '/temporada/2027')
  })

  it('una dirección que no existe', () => {
    mockApi({})
    renderAt('/no-existe')
    expect(screen.getByRole('alert')).toHaveTextContent('Esta página no existe')
  })

  it('sin conexión con la API se dice cómo arrancarla', async () => {
    // así responde el proxy de Vite si uvicorn está parado
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 502 })))
    renderAt('/temporada/2016')
    expect(await screen.findByRole('alert')).toHaveTextContent('Sin conexión con la API')
    expect(screen.getByRole('alert')).toHaveTextContent('uvicorn')
  })
})

describe('partido: totales y accesibilidad', () => {
  it('los totales de equipo completados con los jugadores llevan una nota', async () => {
    mockApi({ '/games/0028300718': oldGame })
    renderAt('/partido/0028300718')
    const cle = await screen.findByRole('table', { name: 'Box score · CLE' })
    // CLE: triples intentados (3 + 3) y rebotes ofensivos y defensivos (1 + 1, 4 + 4) completados; pérdidas, no
    expect(cells(within(cle).getAllByRole('row').at(-1)!)).toEqual(
      ['Total del equipo', '', '20', '8-18', '2-6', '2-4', '2', '8', '10', '6', '2', '0', '—', '4', ''])
    expect(screen.getByText(/la suma de sus jugadores/)).toHaveTextContent(
      'Algunos totales de equipo faltan en la fuente o no son fiables (triples intentados, rebotes ofensivos, '
      + 'rebotes defensivos): son la suma de sus jugadores, comprobada con el marcador o con sus totales de la temporada.')
  })

  it('la web no suma nada por su cuenta: lo que no completan los datos se queda en raya', async () => {
    // jugadores completos, pero sin totales completados: la web no los inventa
    const teams = oldGame.teams.map((t) => ({ ...t, fg3a: null, orb: null, drb: null, filled_from_players: [] }))
    mockApi({ '/games/0028300718': { ...oldGame, teams } })
    renderAt('/partido/0028300718')
    const cle = await screen.findByRole('table', { name: 'Box score · CLE' })
    expect(cells(within(cle).getAllByRole('row').at(-1)!).slice(3, 8)).toEqual(['8-18', '2-—', '2-4', '—', '—'])
    expect(screen.queryByText(/la suma de sus jugadores/)).toBeNull()
  })

  it('titular anunciado y tablas que se desplazan enfocables con el teclado', async () => {
    mockApi({ '/games/0041500407': g7Detail })
    renderAt('/partido/0041500407')
    const cle = await screen.findByRole('table', { name: 'Box score · CLE' })
    expect(within(bodyRows(cle)[0]).getByText('(titular)')).toHaveClass('visually-hidden')
    expect(screen.getByRole('region', { name: 'Box score · CLE' })).toHaveAttribute('tabindex', '0')
    expect(screen.queryByText(/la suma de sus jugadores/)).toBeNull()  // con todos los totales, sin nota
  })
})

describe('jugador: filas y temporadas', () => {
  it('las filas de cada equipo de un traspasado llevan la temporada y el equipo (sin enlace)', async () => {
    mockApi({ '/players/duranke01': durant })
    renderAt('/jugador/duranke01')
    await screen.findByRole('heading', { level: 1, name: 'Kevin Durant' })
    const [, brk, pho] = bodyRows(screen.getByRole('table', { name: 'Temporada regular' }))
    expect(brk.children[0]).toHaveTextContent('2022-23 · BRK')
    expect(pho.children[0]).toHaveTextContent('2022-23 · PHO')
    expect(within(brk.children[0] as HTMLElement).queryByRole('link')).toBeNull()
  })

  it('solo jugó playoffs: empieza por los playoffs, sin conmutador', async () => {
    const playoffsOnly = { ...durant, player_id: 'vildolu01', seasons: durant.seasons.filter((s) => s.season_type === 'playoffs') }
    mockApi({ '/players/vildolu01': playoffsOnly })
    renderAt('/jugador/vildolu01')
    expect(bodyRows(await screen.findByRole('table', { name: 'Playoffs' }))).toHaveLength(1)
    expect(screen.queryByRole('radiogroup', { name: 'Tipo de temporada' })).toBeNull()
  })
})

describe('día: sin los días vecinos', () => {
  it('si fallan el día anterior y el siguiente, se avisa y queda el selector', async () => {
    mockApi({ '/games': { items: [], total: 0 } })  // /games/adjacent-days: 404
    renderAt('/dia/2016-07-01')
    expect(await screen.findByText(/No se han podido cargar el día anterior/)).toBeInTheDocument()
    expect(screen.getByLabelText('Ir a otro día')).toBeInTheDocument()
    expect(await screen.findByText('No hay partidos registrados este día.')).toBeInTheDocument()
  })
})

describe('temporada: tarjetas de líderes', () => {
  const season1950: SeasonDetail = { ...season1955, season: 1950 }
  const tied = { ...ptsLeaders2016, items: ptsLeaders2016.items.map((l) => ({ ...l, rank: 1 })) }

  it('con el puesto de la API (empatados), sin rebotes antes de 1951 y avisando de otros errores', async () => {
    const fetchMock = mockApi({
      '/seasons/1950': season1950, '/seasons?limit=500': seasons, '/leaders/1950?stat=pts&limit=5': tied,
      '/leaders/1950?stat=ast&limit=5': { status: 500, body: null },
    })
    renderAt('/temporada/1950')
    const points = await screen.findByRole('region', { name: 'Líderes en puntos' })
    expect((await within(points).findAllByRole('listitem')).map((li) => li.getAttribute('value'))).toEqual(['1', '1'])
    const assists = await screen.findByRole('region', { name: 'Líderes en asistencias' })
    expect(await within(assists).findByRole('status')).toHaveTextContent('No se han podido cargar los líderes.')
    expect(fetchMock.mock.calls.map(([url]) => String(url)).some((u) => u.includes('stat=trb'))).toBe(false)
  })

  it('la nota de los puestos explica los desempates', async () => {
    mockApi({ '/seasons/2016': season2016, '/seasons?limit=500': seasons })
    renderAt('/temporada/2016')
    await screen.findByRole('table', { name: 'Conferencia Este' })
    const note = screen.getByText(/desempates oficiales de la NBA/)
    expect(note).toHaveTextContent('el campeón de división es el de cada temporada.')
    expect(note).toHaveTextContent('En la liga, los empatados comparten puesto.')
  })
})

describe('listas paginadas', () => {
  it('líderes: una página más allá del final ofrece volver al principio', async () => {
    mockApi({ '/leaders/2016': { ...ptsLeaders2016, items: [], total: 271 }, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016?desde=500')
    expect(await screen.findByText(/no llega hasta el puesto 501/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Volver al principio' })).toHaveAttribute('href', '/lideres/2016?stat=pts')
    expect(screen.queryByRole('navigation', { name: 'Más resultados' })).toBeNull()
  })

  it('líderes: el puesto va con el nombre y el valor justo después', async () => {
    mockApi({ '/leaders/2016': ptsLeaders2016, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016')
    const [first] = bodyRows(await screen.findByRole('table'))
    expect(cells(first).slice(0, 2)).toEqual(['1. Stephen Curry', '30,1'])
  })

  it('pasar de página sube al principio', async () => {
    mockApi({ '/leaders/2016': { ...ptsLeaders2016, total: 120 }, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016')
    const next = await screen.findByRole('link', { name: 'Siguientes →' })
    const before = vi.mocked(window.scrollTo).mock.calls.length
    await userEvent.setup().click(next)
    expect(await screen.findByText('51-100 de 120')).toBeInTheDocument()
    expect(vi.mocked(window.scrollTo).mock.calls.length).toBeGreaterThan(before)
  })

  it('búsqueda: el cuadro muestra la búsqueda actual; el paginador, el rango', async () => {
    mockApi({ '/players': { items: search.items, total: 120 } })
    renderAt('/buscar?q=smith&desde=50')
    expect(screen.getByRole('combobox', { name: 'Nombre del jugador' })).toHaveValue('smith')
    expect(await screen.findByText('51-100 de 120')).toBeInTheDocument()
  })

  it('búsqueda: repetir la misma búsqueda no vacía el cuadro', async () => {
    mockApi({ '/players': { items: search.items, total: 120 } })
    renderAt('/buscar?q=smith&desde=50')
    const box = screen.getByRole('combobox', { name: 'Nombre del jugador' })
    await userEvent.setup().type(box, '{Enter}')
    expect(await screen.findByText('1-50 de 120')).toBeInTheDocument()
    expect(box).toHaveValue('smith')
  })

  it('sin resultados más allá del principio: no se ofrece volver al principio', async () => {
    mockApi({ '/players': { items: [], total: 0 } })
    renderAt('/buscar?q=zzzzzz&desde=50')
    expect(await screen.findByText('Ningún jugador coincide con «zzzzzz».')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Ver desde el primero' })).toBeNull()
  })

  it('líderes vacíos más allá del principio: nadie llega al mínimo', async () => {
    mockApi({ '/leaders/2016': { ...ptsLeaders2016, items: [], total: 0 }, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016?desde=50')
    expect(await screen.findByText('Nadie llega al mínimo todavía.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Volver al principio' })).toBeNull()
  })

  it('búsqueda con menos de 2 letras: la página explica el mínimo', async () => {
    mockApi({ '/seasons?limit=500': seasons })
    renderAt('/')
    await userEvent.setup().type(screen.getByRole('combobox', { name: 'Buscar jugador' }), 'a{Enter}')
    expect(await screen.findByText('Escribe al menos 2 letras o números del nombre.')).toBeInTheDocument()
  })
})
