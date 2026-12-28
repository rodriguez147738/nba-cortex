import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { SeasonDetail, SeasonSelections } from '../api/types.gen'
import { today } from '../lib/format'
import { mockApi, renderAt } from '../test/api'
import {
  allNba2016, allStar2016,
  awardWinners, day20071114, days20071114, draft2003, durant, finalsPlayers2016, g7Detail, gsw2016, odds2016,
  oldGame, playoffs1954, playoffs2016, ptsLeaders2016, search, season1955, season2016, seasons, seasonsWith2000,
  seriesOdds2016, undrafted, validationError,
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
    // y al pie, la carrera
    expect(rows.map((r) => r.children[1].textContent)).toEqual(['Total (2 eq.)', 'BRK', 'PHO', '18 temporadas'])
    expect(within(rows[0]).queryAllByRole('link').map((a) => a.textContent)).toEqual(['2022-23'])
    expect(within(rows[1]).getByRole('link', { name: 'BRK' })).toHaveAttribute('href', '/equipo/BRK/2023')
    expect(rows[1]).toHaveClass('sub-row')
    expect(screen.getByText('2007 · 1.ª ronda · n.º 2')).toBeInTheDocument()
    const palmares = screen.getByRole('region', { name: 'Palmarés' })
    // los anillos, primero y con su equipo
    expect(within(palmares).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      '2×Campeón de la NBA2016-17, 2017-18 (GSW)', '1×MVP2013-14', '2×MVP de las Finales2016-17, 2017-18',
      '2×All-Star2009-10, 2010-11', '1×Primer quinteto de la NBA2013-14'])
    expect(within(palmares).getByText(/Antes de 1997 solo constan los que los jugaron/)).toBeInTheDocument()
    // los quintetos están en el palmarés (con su número en el nombre): sin tabla aparte que los repita
    expect(screen.queryByRole('table', { name: 'Quintetos ideales' })).toBeNull()
  })

  it('cambia a playoffs', async () => {
    mockApi({ '/players/duranke01': durant })
    renderAt('/jugador/duranke01')
    const basic = within(await screen.findByRole('region', { name: 'Temporadas' }))
    await userEvent.setup().click(basic.getByRole('radio', { name: 'Playoffs' }))
    const rows = bodyRows(await screen.findByRole('table', { name: 'Playoffs' }))
    expect(rows.map((r) => r.children[1].textContent)).toEqual(['PHO', '1 temporada'])  // y su carrera en playoffs
  })

  it('la carrera, al pie: en promedios y, al cambiar, en totales, con los totales de cada temporada', async () => {
    mockApi({ '/players/duranke01': durant })
    renderAt('/jugador/duranke01')
    const user = userEvent.setup()
    const perGame = bodyRows(await screen.findByRole('table', { name: 'Temporada regular' }))
    expect(cells(perGame[perGame.length - 1])).toEqual(['Carrera', '18 temporadas', '', '', '1123', '1121', '37,0',
      '27,2', '7,0', '4,3', '1,1', '1,1', '9,4-18,8', '50,0', '1,9-4,8', '39,6', '55,1', '6,2-7,0', '87,6'])
    expect(screen.getByText(/En la carrera \(solo NBA y BAA\), cada dato cuenta solo las temporadas/)).toBeInTheDocument()
    // las avanzadas van en su tabla: aquí, los tiros y el eFG% antes de los libres
    const basic = within(screen.getByRole('region', { name: 'Temporadas' }))
    expect(basic.getAllByRole('columnheader').map((th) => th.textContent)).toEqual(['Temporada', 'Equipo', 'Edad', 'Pos',
      'PJ', 'TIT', 'MIN', 'PTS', 'REB', 'AST', 'ROB', 'TAP', 'TC', 'TC%', 'T3', 'T3%', 'eFG%', 'TL', 'TL%'])
    await user.click(basic.getByRole('radio', { name: 'Totales' }))
    const totals = bodyRows(screen.getByRole('table', { name: 'Temporada regular, totales' }))
    expect(totals.map(cells)).toEqual([
      ['2022-23', 'Total (2 eq.)', '34', 'PF', '47', '47', '1672', '483-862', '56,0', '93-230', '40,4', '307-334', '91,9',
        '313', '235', '34', '67', '156', '99', '1366'],
      ['2022-23 · BRK', 'BRK', '34', 'PF', '39', '39', '1403', '410-734', '55,9', '71-189', '37,6', '267-286', '93,4',
        '262', '207', '32', '57', '136', '92', '1158'],
      ['2022-23 · PHO', 'PHO', '34', 'PF', '8', '8', '269', '73-128', '57,0', '22-41', '53,7', '40-48', '83,3',
        '51', '28', '2', '10', '20', '7', '208'],
      ['Carrera', '18 temporadas', '', '', '1123', '1121', '41.562', '10.569-21.128', '50,0', '2156-5440', '39,6',
        '6929-7909', '87,6', '7863', '4797', '1229', '1255', '3568', '2186', '30.223'],
    ])
    expect(screen.getByText(/Totales de cada temporada/)).toBeInTheDocument()
    // sigue en totales al pasar a los playoffs, y la tabla de avanzadas no cambia: cada una tiene sus selectores
    await user.click(basic.getByRole('radio', { name: 'Playoffs' }))
    expect(screen.getByRole('table', { name: 'Temporada regular (avanzadas)' })).toBeInTheDocument()
    const playoffs = bodyRows(screen.getByRole('table', { name: 'Playoffs, totales' }))
    expect(cells(playoffs[1]).slice(0, 5)).toEqual(['Carrera', '1 temporada', '', '', '11'])
  })

  it('las avanzadas, en su tabla: las tasas en promedios y solo las que se suman en totales', async () => {
    mockApi({ '/players/duranke01': durant })
    renderAt('/jugador/duranke01')
    const user = userEvent.setup()
    const section = within(await screen.findByRole('region', { name: 'Estadísticas avanzadas' }))
    const headers = () => section.getAllByRole('columnheader').map((th) => th.textContent)
    expect(headers()).toEqual(['Temporada', 'Equipo', 'PJ', 'MIN', 'PER', 'TS%', '3PAr', 'FTr', 'ORB%', 'DRB%', 'TRB%',
      'AST%', 'STL%', 'BLK%', 'TOV%', 'USG%', 'ORtg', 'DRtg', 'WS/48', 'OBPM', 'DBPM', 'BPM', '+/-', 'On-Off'])
    const rates = bodyRows(section.getByRole('table', { name: 'Temporada regular (avanzadas)' }))
    expect(cells(rates[0])).toEqual(['2022-23', 'Total (2 eq.)', '47', '35,6', '25,9', '67,7', '0,267', '0,387', '1,2',
      '19,5', '10,5', '24,5', '1,0', '3,4', '13,4', '30,7', '123', '113', '0,194', '6,0', '1,2', '7,1', '7,8', '9,1'])
    expect(rates[1]).toHaveClass('sub-row')
    expect(section.getByText(/En la carrera, cada dato cuenta solo las temporadas en las que se registró \(el \+\/- y el On-Off, desde 1996-97\).*media de sus temporadas ponderada por minutos/)).toBeInTheDocument()
    expect(cells(rates[rates.length - 1]).slice(0, 6)).toEqual(['Carrera', '18 temporadas', '1123', '37,0', '24,6', '61,8'])
    await user.click(section.getByRole('radio', { name: 'Totales' }))
    expect(headers()).toEqual(['Temporada', 'Equipo', 'PJ', 'MIN', 'OWS', 'DWS', 'WS', 'VORP'])
    expect(section.getByText(/La carrera es la suma de sus temporadas \(solo NBA y BAA; el VORP, desde 1973-74\)/)).toBeInTheDocument()
    const totals = bodyRows(section.getByRole('table', { name: 'Temporada regular, totales (avanzadas)' }))
    expect(cells(totals[totals.length - 1])).toEqual(['Carrera', '18 temporadas', '1123', '41.562', '138,2', '72,6',
      '210,8', '89,4'])
    // en playoffs, también el +/- y el On-Off, y la nota dice de dónde salen. La tabla de arriba sigue como estaba
    await user.click(section.getByRole('radio', { name: 'Promedios' }))
    await user.click(section.getByRole('radio', { name: 'Playoffs' }))
    const playoffs = bodyRows(section.getByRole('table', { name: 'Playoffs (avanzadas)' }))
    expect(headers().slice(-3)).toEqual(['BPM', '+/-', 'On-Off'])
    expect(playoffs.map((r) => cells(r).slice(-2))).toEqual([['-1,8', '4,3'], ['-1,8', '4,3']])
    expect(section.getByText(/calculados con los quintetos de cada partido.*ponderada por minutos \(el \+\/- y el On-Off, por posesiones\)/)).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Temporada regular' })).toBeInTheDocument()
  })

  it('en unos playoffs de antes de 1996-97, ni las columnas del +/- y el On-Off ni la nota sobre ellos', async () => {
    const none = { on_court_plus_minus_per_100_poss: null, net_plus_minus_per_100_poss: null }
    mockApi({ '/players/duranke01': { ...durant, seasons: durant.seasons.map((s) => ({ ...s, ...none })),
      career: durant.career.map((c) => ({ ...c, ...none })) } })
    renderAt('/jugador/duranke01')
    const section = within(await screen.findByRole('region', { name: 'Estadísticas avanzadas' }))
    await userEvent.setup().click(section.getByRole('radio', { name: 'Playoffs' }))
    expect(section.getAllByRole('columnheader').map((th) => th.textContent).slice(-2)).toEqual(['DBPM', 'BPM'])
    expect(section.getByText(/ponderada por minutos/)).not.toHaveTextContent(/On-Off|quintetos/)
  })

  it('no drafteado y sin premios', async () => {
    mockApi({ '/players/mccontj01': undrafted })
    renderAt('/jugador/mccontj01')
    expect(await screen.findByText('No drafteado')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Palmarés' })).toBeNull()
    expect(screen.queryByRole('radio', { name: 'Playoffs' })).toBeNull()
    // sin temporadas no hay carrera: ni promedios o totales que elegir ni nota sobre ella
    expect(screen.queryByRole('radiogroup')).toBeNull()
    expect(screen.queryByRole('region', { name: 'Estadísticas avanzadas' })).toBeNull()
    expect(screen.queryByText(/En la carrera/)).toBeNull()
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
    mockApi({ '/playoffs/2016': playoffs2016, '/playoffs/2016/odds': odds2016 })
    renderAt('/playoffs/2016')
    expect(await screen.findByRole('heading', { level: 1, name: 'Playoffs 2015-16' })).toBeInTheDocument()
    const bracket = screen.getByRole('region', { name: 'Cuadro de playoffs' })
    expect(within(bracket).getAllByRole('heading', { level: 2 }).map((h) => h.textContent))
      .toEqual(['Primera ronda', 'Final de conferencia', 'Final'])
    const final = screen.getByRole('link', { name: 'Serie CLE-GSW: partidos' }).closest('li')!
    expect(final).toHaveClass('final')
    expect(final).toHaveTextContent('CLE4GSW3')
  })

  it('simulador: probabilidad de superar cada ronda, desde el inicio o desde un día', async () => {
    mockApi({
      '/playoffs/2016': playoffs2016, '/playoffs/2016/odds': odds2016,
      '/playoffs/2016/odds?from_game=0041500407': { ...odds2016, from_game: '0041500407', cutoff_date: '2016-06-19',
        teams: [{ team_abbr: 'GSW', p_win: [1, 1, 1, 0.75] }, { team_abbr: 'CLE', p_win: [null, 1, 1, 0.25] }] },
    })
    renderAt('/playoffs/2016')
    const table = await screen.findByRole('table', { name: 'Probabilidad de superar cada ronda' })
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(
      ['Equipo', 'Primera ronda', 'Semifinales de conferencia', 'Final de conferencia', 'Título'])
    const [gsw, cle] = bodyRows(table)
    expect(cells(gsw)).toEqual(['GSW', '97,6 %', '88,1 %', '63,0 %', '56,9 %'])
    // CLE entró exento en la primera ronda (sintético); el campeón se marca
    expect(cells(cle)).toEqual(['CLE · campeón', '—', '62,5 %', '44,9 %', '8,3 %'])
    // los días que se pueden elegir: el primero es lo mismo que el inicio
    const select = screen.getByRole('combobox', { name: 'Simular desde' })
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'el inicio de los playoffs', 'el 2 jun 2016, con lo jugado antes', 'el 19 jun 2016, con lo jugado antes'])
    await userEvent.selectOptions(select, '0041500407')
    await waitFor(() => expect(cells(bodyRows(screen.getByRole('table', { name: 'Probabilidad de superar cada ronda' }))[0]))
      .toEqual(['GSW', '100 %', '100 %', '100 %', '75,0 %']))
  })

  it('simulador: desde otro partido de un día, el selector marca ese día', async () => {
    mockApi({
      '/playoffs/2016': playoffs2016, '/playoffs/2016/odds': odds2016,
      '/playoffs/2016/odds?from_game=0041500408': { ...odds2016, from_game: '0041500408', cutoff_date: '2016-06-19' },
    })
    renderAt('/playoffs/2016?desde=0041500408')
    await screen.findByRole('table', { name: 'Probabilidad de superar cada ronda' })
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Simular desde' })).toHaveValue('0041500407'))
  })

  it('simulador: desde un partido sin simulación, el aviso y el selector en ese partido', async () => {
    mockApi({
      '/playoffs/2016': playoffs2016, '/playoffs/2016/odds': odds2016,
      '/playoffs/2016/odds?from_game=0041400401': {
        status: 404, body: { detail: 'No hay simulación de 2016 desde el partido 0041400401' } },
    })
    renderAt('/playoffs/2016?desde=0041400401')
    expect(await screen.findByText('No hay simulación de 2016 desde el partido 0041400401')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Simular desde' })).toHaveValue('0041400401')
    expect(screen.getByRole('option', { name: 'el partido 0041400401' })).toBeDisabled()
  })

  it('simulador: sin simulación de esa temporada, un aviso', async () => {
    mockApi({ '/playoffs/2016': playoffs2016,
      '/playoffs/2016/odds': { status: 404, body: { detail: 'No hay simulación de los playoffs de 2016' } } })
    renderAt('/playoffs/2016')
    expect(await screen.findByText('No hay simulación de los playoffs de 2016')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('simulador: sin su salida, un aviso para el lector y no para quien mantiene la API', async () => {
    mockApi({ '/playoffs/2016': playoffs2016,
      '/playoffs/2016/odds': { status: 503, body: { detail: 'Falta playoff_sim/odds.parquet: genera la simulación…' } } })
    renderAt('/playoffs/2016')
    expect(await screen.findByText('Las probabilidades del simulador no están disponibles ahora.')).toBeInTheDocument()
    expect(screen.queryByText(/odds\.parquet/)).toBeNull()
  })

  it('simulador: si deja de estar disponible al cambiar de día, el mismo aviso', async () => {
    mockApi({ '/playoffs/2016': playoffs2016, '/playoffs/2016/odds': odds2016,
      '/playoffs/2016/odds?from_game=0041500407': {
        status: 503, body: { detail: 'No se puede leer playoff_sim/odds.parquet: ¿se está generando?' } } })
    renderAt('/playoffs/2016')
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Simular desde' }), '0041500407')
    expect(await screen.findByText('Las probabilidades del simulador no están disponibles ahora.')).toBeInTheDocument()
    expect(screen.queryByText(/odds\.parquet/)).toBeNull()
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

  it('serie: promedios por jugador de cada equipo', async () => {
    mockApi({ '/playoffs/2016': playoffs2016, '/playoffs/series/2016-R4-CLE-GSW/players': finalsPlayers2016 })
    renderAt('/playoffs/2016/2016-R4-CLE-GSW')
    const cle = await screen.findByRole('table', { name: 'Promedios · CLE' })
    const gsw = screen.getByRole('table', { name: 'Promedios · GSW' })
    const headers = (table: HTMLElement) => within(table).getAllByRole('columnheader').map((h) => h.textContent)
    // los rebotes ofensivos y defensivos no constan en ningún jugador: sus columnas no salen
    expect(headers(cle)).toEqual(
      ['Jugador', 'PJ', 'MIN', 'PTS', 'TC', 'TC%', 'T3', 'T3%', 'TL', 'TL%', 'REB', 'AST', 'ROB', 'TAP', 'PÉR', 'FP', '+/-'])
    // las dos tablas, con las mismas columnas aunque de Curry solo consten minutos, puntos y +/-
    expect(headers(gsw)).toEqual(headers(cle))
    const [lebron, garbage] = bodyRows(cle)
    expect(within(lebron).getByRole('link', { name: 'LeBron James' })).toHaveAttribute('href', '/jugador/jamesle01')
    expect(cells(lebron)).toEqual(expect.arrayContaining(['7', '41,1', '29,7', '11,7-23,7', '49,4', '+3,7']))
    // 0 minutos sin intentos: sin porcentaje, y sin ficha no hay enlace
    expect(within(garbage).getByText('Sin Ficha').closest('a')).toBeNull()
    expect(cells(garbage)).toEqual(expect.arrayContaining(['0,0', '0,0-0,0', '—']))
    expect(screen.getByText(/Solo hay estadísticas de jugadores de GSW en 6 de los 7 partidos/)).toBeInTheDocument()
    expect(screen.queryByText(/Antes de 1983/)).toBeNull()
  })

  it('serie antigua con estadísticas de un solo equipo', async () => {
    // con un equipo sin ningún partido no dice «en 0 de los 7»; antes de 1983, avisa de los ceros dudosos
    const oneTeam = { ...finalsPlayers2016, season: 1976,
      teams: finalsPlayers2016.teams.map((t) => t.team_abbr === 'GSW' ? { ...t, games_with_box: 0, players: [] } : t) }
    mockApi({ '/playoffs/2016': playoffs2016, '/playoffs/series/2016-R4-CLE-GSW/players': oneTeam })
    renderAt('/playoffs/2016/2016-R4-CLE-GSW')
    expect(await screen.findByRole('table', { name: 'Promedios · CLE' })).toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Promedios · GSW' })).toBeNull()
    expect(screen.getByText(/No hay estadísticas de jugadores de GSW\./)).toBeInTheDocument()
    expect(screen.getByText(/Antes de 1983 la fuente a veces pone 0/)).toBeInTheDocument()
    expect(screen.queryByText(/Solo hay estadísticas|en 0 de los/)).toBeNull()
  })

  it('serie sin estadísticas de jugadores', async () => {
    const noBox = { ...finalsPlayers2016, teams: finalsPlayers2016.teams.map((t) => ({ ...t, games_with_box: 0, players: [] })) }
    mockApi({ '/playoffs/2016': playoffs2016, '/playoffs/series/2016-R4-CLE-GSW/players': noBox })
    renderAt('/playoffs/2016/2016-R4-CLE-GSW')
    expect(await screen.findByText('No hay estadísticas de jugadores de esta serie.')).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Partidos de la serie' })).toBeInTheDocument()
  })

  it('serie: partidos con el marcador de la serie y la probabilidad del simulador antes de cada uno', async () => {
    mockApi({ '/playoffs/2016': playoffs2016, '/playoffs/series/2016-R4-CLE-GSW/players': finalsPlayers2016,
      '/playoffs/series/2016-R4-CLE-GSW/odds': seriesOdds2016 })
    renderAt('/playoffs/2016/2016-R4-CLE-GSW')
    const table = await screen.findByRole('table', { name: 'Partidos de la serie' })
    expect(bodyRows(table).map((r) => r.children[5].textContent)).toEqual([
      'CLE 0-1', 'CLE 0-2', 'CLE 1-2', 'CLE 1-3', 'CLE 2-3', 'CLE 3-3', 'CLE 4-3',
    ])
    await waitFor(() => expect(bodyRows(table).map((r) => r.children[6]?.textContent)).toEqual([
      '16,7 %', '10,4 %', '4,5 %', '10,9 %', '1,9 %', '12,9 %', '21,7 %',
    ]))
    expect(within(table).getByRole('columnheader', { name: 'Prob. CLE' })).toBeInTheDocument()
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

  it('se salta a la página de cualquier temporada con el selector', async () => {
    mockApi({ '/seasons/2016': season2016, '/seasons/1955': season1955, '/seasons?limit=500': seasons })
    renderAt('/temporada/2016')
    const user = userEvent.setup()
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Ir a otra temporada' }), '1955')
    await user.click(screen.getByRole('button', { name: 'Ir' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Temporada 1954-55' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('1955')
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
    expect(screen.getByText(/Mínimo para entrar: 55 partidos\./)).toBeInTheDocument()
    expect(screen.getByText('30,1')).toBeInTheDocument()
    await userEvent.setup().selectOptions(screen.getByRole('combobox', { name: 'Estadística' }), 'stl')
    const urls = fetchMock.mock.calls.map(([url]) => String(url))
    expect(urls.at(-1)).toBe('/api/v1/leaders/2016?stat=stl&per=game&season_type=regular&limit=50&offset=0')
  })

  it('se salta a cualquier temporada con el selector, sin pasar de una en una y conservando los filtros', async () => {
    mockApi({ '/leaders/2016': ptsLeaders2016, '/leaders/1955': ptsLeaders2016, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016?stat=ast&tipo=playoffs')
    const picker = await screen.findByRole('combobox', { name: 'Ir a otra temporada' })
    expect(picker).toHaveValue('2016')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual(['2026-27', '2015-16', '1954-55'])
    const user = userEvent.setup()
    await user.selectOptions(picker, '1955')
    // elegir no basta: navega al pulsar «Ir» (con el teclado se recorre la lista sin cargar cada temporada)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Líderes 2015-16')
    await user.click(screen.getByRole('button', { name: 'Ir' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Líderes 1954-55' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('1955')
    expect(screen.getByRole('combobox', { name: 'Estadística' })).toHaveValue('ast')
    expect(screen.getByRole('radio', { name: 'Playoffs' })).toBeChecked()
  })

  it('al cambiar de temporada con las flechas, el selector enseña la nueva', async () => {
    const twoSeasons = { total: 2, items: [seasons.items[1], { ...seasons.items[1], season: 2015 }] }
    mockApi({ '/leaders/2016': ptsLeaders2016, '/leaders/2015': ptsLeaders2016, '/seasons?limit=500': twoSeasons })
    renderAt('/lideres/2016')
    expect(await screen.findByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('2016')
    await userEvent.setup().click(screen.getByRole('link', { name: '← 2014-15' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Líderes 2014-15' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('2015')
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

  it('todas las avanzadas, en grupos: las que son un promedio y las que son un total', async () => {
    const usage = { ...ptsLeaders2016, stat: 'usg_pct', per: null, min_minutes: 825,
      items: [{ ...ptsLeaders2016.items[0], value: 0.326 }] }
    const fetchMock = mockApi({ '/leaders/2016': usage, '/seasons?limit=500': seasons })
    renderAt('/lideres/2016')
    const select = await screen.findByRole('combobox', { name: 'Estadística' })
    const groups = within(select).getAllByRole('group').map((g) => [g.getAttribute('label'), g.children.length])
    expect(groups).toEqual([['Por partido o totales', 12], ['Avanzadas (promedio)', 21], ['Avanzadas (total)', 4]])
    await userEvent.setup().selectOptions(select, 'usg_pct')
    expect(await screen.findByText('32,6 %')).toBeInTheDocument()
    // ya es un promedio: no hay promedio o total que elegir
    expect(screen.queryByRole('radiogroup', { name: 'Promedio o total' })).toBeNull()
    expect(fetchMock.mock.calls.map((c) => String(c[0])).at(-1))
      .toBe('/api/v1/leaders/2016?stat=usg_pct&season_type=regular&limit=50&offset=0')
    expect(document.title).toMatch(/^Líderes 2015-16: USG% \(uso\)/)
  })

  it('el On-Off de playoffs dice los minutos que pide con él y sin él', async () => {
    mockApi({ '/leaders/2016': { ...ptsLeaders2016, stat: 'net_plus_minus_per_100_poss', season_type: 'playoffs', per: null,
      min_games: 4, min_minutes: 60, min_off_minutes: 60 } })
    renderAt('/lideres/2016?stat=net_plus_minus_per_100_poss&tipo=playoffs')
    expect(await screen.findByText(/Mínimo para entrar: 4 partidos y 60 minutos \(y otros 60 de su equipo sin él\)\./)).toBeInTheDocument()
  })

  it('avisa de las que se ordenan de menor a mayor', async () => {
    mockApi({ '/leaders/2016': { ...ptsLeaders2016, stat: 'def_rtg', per: null, ascending: true } })
    renderAt('/lideres/2016?stat=def_rtg')
    expect(await screen.findByText(/De menor a mayor: en esta, cuanto más bajo, mejor/)).toBeInTheDocument()
  })

  it('el aviso de que no hay datos, con las siglas y no con el código de la estadística', async () => {
    mockApi({ '/leaders/1960': validationError('No hay datos de orb_pct en 1960 (regular): no se registraba en esa época') })
    renderAt('/lideres/1960?stat=orb_pct')
    expect(await screen.findByRole('alert')).toHaveTextContent('No hay datos de ORB% en 1960')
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
    const playoffsOnly = {
      ...durant, player_id: 'vildolu01', seasons: durant.seasons.filter((s) => s.season_type === 'playoffs'),
      career: durant.career.filter((c) => c.season_type === 'playoffs'),
    }
    mockApi({ '/players/vildolu01': playoffsOnly })
    renderAt('/jugador/vildolu01')
    expect(bodyRows(await screen.findByRole('table', { name: 'Playoffs' }))).toHaveLength(2)  // la temporada y la carrera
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

const WINNERS = '/award-winners?limit=500'

describe('draft', () => {
  it('por orden; el equipo lleva a su temporada siguiente y sin ficha no hay enlace', async () => {
    mockApi({ '/draft/2003': draft2003 })
    renderAt('/draft/2003')
    expect(await screen.findByRole('heading', { level: 1, name: 'Draft de 2003' })).toBeInTheDocument()
    const rows = bodyRows(screen.getByRole('table', { name: 'Elecciones del draft de 2003' }))
    // el número va con el nombre: la cabecera de cada fila (y la columna fija en el móvil) es siempre el jugador
    expect(rows.map(cells)).toEqual([
      ['1. LeBron James', '1', 'CLE', '—'],
      ['2. Darko Miličić', '1', 'DET', '—'],
      ['34. Elegido sin ficha', '2', 'LAC', 'Duke'],
      ['— Elegido sin número', '2', 'XXX', '—'],
      ['— Elegido sin ronda', '—', 'BOS', '—'],
    ])
    expect(rows.map((r) => r.children[0].tagName)).toEqual(Array(5).fill('TH'))
    expect(within(rows[0]).getByRole('link', { name: 'CLE' })).toHaveAttribute('href', '/equipo/CLE/2004')
    expect(within(rows[0]).getByRole('link', { name: 'LeBron James' })).toHaveAttribute('href', '/jugador/jamesle01')
    // sin ficha (no ha jugado o es un novato que aún no la tiene) y equipo sin temporada en Gold: sin enlace
    expect(within(rows[2]).getAllByRole('link').map((a) => a.textContent)).toEqual(['LAC'])
    expect(within(rows[2]).getByText('Elegido sin ficha'))
      .toHaveAttribute('title', 'Sin ficha: no ha jugado en la NBA ni en la BAA o, si es novato, aún no la tiene')
    expect(within(rows[3]).queryAllByRole('link')).toEqual([])
    const order = screen.getByText(/elecciones, por orden/)
    expect(order).toHaveTextContent('5 elecciones, por orden, con los números de Basketball-Reference')
    expect(order).toHaveTextContent('no numera algunas elecciones de este draft: van al final de su ronda.')
    expect(order).toHaveTextContent('Las que no tienen ronda en Basketball-Reference van al final del draft.')
    const links = screen.getByText(/Cada equipo lleva/)
    expect(links).toHaveTextContent('o a la del draft si al año siguiente ya no existía o tenía otra abreviatura. Sin '
      + 'enlace, el que no está en los datos')
    expect(links).toHaveTextContent('Van sin enlace las 2 elecciones de jugadores sin ficha (no han jugado en la NBA ni '
      + 'en la BAA o, si son novatos, aún no la tienen).')
    const pager = screen.getByRole('navigation', { name: 'Otros drafts' })
    expect(within(pager).getAllByRole('link').map((a) => [a.textContent, a.getAttribute('href')]))
      .toEqual([['← 2002', '/draft/2002']])
    expect(screen.getByRole('link', { name: 'temporada 2002-03' })).toHaveAttribute('href', '/temporada/2003')
  })

  it('se elige cualquier año en el selector, sin pasar de uno en uno', async () => {
    mockApi({ '/draft/2003': draft2003, '/draft/1980': { ...draft2003, season: 1980, previous: null, next: 2002 } })
    renderAt('/draft/2003')
    const year = await screen.findByRole('combobox', { name: 'Ir al draft de otro año' })
    expect(year).toHaveValue('2003')
    expect(within(year).getAllByRole('option').map((o) => o.textContent)).toEqual(['2003', '2002', '1980'])
    const user = userEvent.setup()
    await user.selectOptions(year, '1980')
    // elegir no basta: navega al pulsar «Ir» (con el teclado se recorre la lista sin cargar cada año)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Draft de 2003')
    await user.click(screen.getByRole('button', { name: 'Ir' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Draft de 1980' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Ir al draft de otro año' })).toHaveValue('1980')
  })

  it('/draft lleva al de la última temporada terminada', async () => {
    mockApi({ '/seasons?limit=500': seasons, '/draft/2016': { ...draft2003, season: 2016, previous: 2015 } })
    renderAt('/draft')
    expect(await screen.findByRole('heading', { level: 1, name: 'Draft de 2016' })).toBeInTheDocument()
  })

  it('un año sin draft, con el mensaje de la API; uno fuera de rango no llega a la API', async () => {
    mockApi({ '/draft/2030': { status: 404, body: { detail: 'No hay draft de 2030' } } })
    renderAt('/draft/2030')
    expect(await screen.findByRole('alert')).toHaveTextContent('No hay draft de 2030')
    const fetchMock = mockApi({})
    renderAt('/draft/1900')
    expect(screen.getAllByRole('alert').at(-1)).toHaveTextContent('entre 1947 y 2100')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('la ficha del jugador lleva a su draft; el no drafteado, no', async () => {
    mockApi({ '/players/duranke01': durant, '/players/mccontj01': undrafted })
    renderAt('/jugador/duranke01')
    expect(await screen.findByRole('link', { name: '2007 · 1.ª ronda · n.º 2' })).toHaveAttribute('href', '/draft/2007')
    renderAt('/jugador/mccontj01')
    expect(await screen.findByText('No drafteado')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'No drafteado' })).toBeNull()
  })
})

describe('campeones y premios', () => {
  it('todo, temporada a temporada: solo las terminadas, con su campeón y los empates', async () => {
    mockApi({ '/seasons?limit=500': seasonsWith2000, [WINNERS]: awardWinners })
    renderAt('/premios')
    const table = await screen.findByRole('table', { name: 'Campeón y premios de cada temporada' })
    // sin la temporada en curso; las columnas de premios sin ningún ganador no se ven
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['Temporada', 'Campeón', 'MVP', 'MVP Finales', 'ROY'])
    expect(bodyRows(table).map(cells)).toEqual([
      ['2015-16', 'CLE', 'Stephen Curry', 'LeBron James', 'Karl-Anthony Towns'],
      ['1999-00', 'LAL', '—', '—', 'Elton Brand y Steve Francis'],
      ['1954-55', 'SYR', '—', '—', 'Bob Pettit'],
    ])
    expect(within(table).getByTitle('MVP de las Finales')).toHaveTextContent('MVP Finales')
    expect(within(table).getByRole('link', { name: 'Elton Brand' })).toHaveAttribute('href', '/jugador/brandel01')
    expect(within(table).getByRole('link', { name: 'LAL' })).toHaveAttribute('href', '/equipo/LAL/2000')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Campeones y premios')
    // Groza 1950: mejor novato de antes de que la NBA entregara el premio
    expect(screen.getByText(/Cada temporada terminada/))
      .toHaveTextContent('La NBA entrega el ROY desde 1952-53')
  })

  it('un premio, elegido en el selector: el ganador, el 2.º y el 3.º, con su equipo y sus votos al 1.º', async () => {
    const fetchMock = mockApi({ '/seasons?limit=500': seasonsWith2000, [WINNERS]: awardWinners })
    renderAt('/premios')
    await screen.findByRole('table', { name: 'Campeón y premios de cada temporada' })
    await userEvent.setup().selectOptions(screen.getByRole('combobox', { name: 'Ver' }), 'roy')
    const table = await screen.findByRole('table', { name: 'Ganadores: ROY' })
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['Temporada', 'Ganador', 'Votos al 1.º', '2.º', 'Votos al 1.º', '3.º', 'Votos al 1.º'])
    expect(within(table).getByTitle('Votos al primer puesto del 2.º')).toHaveTextContent('Votos al 1.º')
    // cada jugador con su equipo entre paréntesis; con el empate en el 1.º (2000), Lamar Odom es 3.º y no hay 2.º;
    // hasta 1963 solo consta el ganador
    expect(bodyRows(table).map(cells)).toEqual([
      ['2015-16', 'Karl-Anthony Towns (MIN)', '130', 'Kristaps Porziņģis (NYK)', '0', 'Nikola Jokić (DEN)', '0'],
      ['1999-00', 'Elton Brand (CHI)', '58', '—', '—', 'Lamar Odom (LAC)', '3'],
      ['1999-00', 'Steve Francis (HOU)', '58', '—', '—', 'Lamar Odom (LAC)', '3'],
      ['1954-55', 'Bob Pettit (MLH)', '—', '—', '—', '—', '—'],
      ['1949-50', 'Alex Groza (INO)', '—', '—', '—', '—', '—'],
    ])
    const [towns] = bodyRows(table)
    expect(within(towns).getAllByRole('link').map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
      ['2015-16', '/temporada/2016'], ['Karl-Anthony Towns', '/jugador/townska01'], ['MIN', '/equipo/MIN/2016'],
      ['Kristaps Porziņģis', '/jugador/porzikr01'], ['NYK', '/equipo/NYK/2016'],
      ['Nikola Jokić', '/jugador/jokicni01'], ['DEN', '/equipo/DEN/2016'],
    ])
    const note = screen.getByText(/El orden lo deciden los puntos/)
    expect(note).toHaveTextContent('El orden lo deciden los puntos de toda la votación, no solo los votos al 1.º')
    expect(note).toHaveTextContent('con dos ganadores no hay 2.º, y con dos 2.º no hay 3.º')
    expect(note).toHaveTextContent('si no constan los demás votados o si nadie más recibió votos')
    expect(note).toHaveTextContent('Desde la temporada 1949-50.')
    expect(note).toHaveTextContent('La NBA entrega el ROY desde 1952-53')
    // el título dice qué lista se ve
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('ROY')
    expect(screen.getByRole('link', { name: 'Campeones y premios' })).toHaveAttribute('href', '/premios')
    expect(document.title).toBe('ROY: ganadores · NBA Cortex')
    // todo sale de la misma petición (los ganadores se piden una vez)
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes('/award-winners'))).toHaveLength(1)
  })

  it('traspasado: todos sus equipos de esa temporada', async () => {
    mockApi({ [WINNERS]: awardWinners })
    renderAt('/premios?ver=dpoy')
    const table = await screen.findByRole('table', { name: 'Ganadores: DPOY' })
    const [mutombo] = bodyRows(table)
    expect(cells(mutombo).slice(0, 2)).toEqual(['2000-01', 'Dikembe Mutombo (ATL · PHI)'])
    expect(within(mutombo).getAllByRole('link').slice(0, 4).map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
      ['2000-01', '/temporada/2001'], ['Dikembe Mutombo', '/jugador/mutomdi01'],
      ['ATL', '/equipo/ATL/2001'], ['PHI', '/equipo/PHI/2001'],
    ])
    expect(screen.getByText(/El orden lo deciden los puntos/)).not.toHaveTextContent('La NBA entrega')
  })

  it('votos repartidos, con su decimal; sin equipos ni votos en los datos, solo el nombre', async () => {
    const noTeams = { ...awardWinners.items[0], season: 1957, player_id: 'sinequi01', player_name: 'Sin Equipos',
      teams: [], award_share: null, first_place_votes: null,
      runners_up: [{ rank: 2, player_id: 'otrovot01', player_name: 'Otro Votado', teams: [], first_place_votes: null }] }
    mockApi({ [WINNERS]: { ...awardWinners, items: [...awardWinners.items, noTeams] } })
    renderAt('/premios?ver=mvp')
    const table = await screen.findByRole('table', { name: 'Ganadores: MVP' })
    expect(bodyRows(table).map(cells)).toEqual([
      ['2015-16', 'Stephen Curry (GSW)', '131', 'Kawhi Leonard (SAS)', '0', 'LeBron James (CLE)', '0'],
      ['1988-89', 'Magic Johnson (LAL)', '42,5', 'Michael Jordan (CHI)', '27,5', 'Karl Malone (UTA)', '5'],
      ['1956-57', 'Sin Equipos', '—', 'Otro Votado', '—', '—', '—'],
    ])
  })

  it('empatados en un puesto: todos, uno debajo de otro y cada uno con sus votos, y sin el puesto que se saltan', async () => {
    // como en los datos: en el DPOY de 1983, cuatro 3.º; en el MIP de 2010, tres 2.º y ningún 3.º
    const ru = (rank: number, player_id: string, player_name: string, team: string, first_place_votes: number) =>
      ({ rank, player_id, player_name, teams: [team], first_place_votes })
    const moncrief = { ...awardWinners.items[3], season: 1983, player_id: 'moncrsi01', player_name: 'Sidney Moncrief',
      teams: ['MIL'], runners_up: [ru(2, 'rollitr01', 'Tree Rollins', 'ATL', 10),
        ru(3, 'jonesbo01', 'Bobby Jones', 'PHI', 6), ru(3, 'birdla01', 'Larry Bird', 'BOS', 6),
        ru(3, 'cheekma01', 'Maurice Cheeks', 'PHI', 6), ru(3, 'coopemi01', 'Michael Cooper', 'LAL', 6)] }
    // empatados en puntos, no en votos al 1.º
    const brooks = { ...awardWinners.items[3], award: 'mip' as const, season: 2010, player_id: 'brookaa01',
      player_name: 'Aaron Brooks', teams: ['HOU'], runners_up: [ru(2, 'hillge01', 'George Hill', 'SAS', 7),
        ru(2, 'duranke01', 'Kevin Durant', 'OKC', 17), ru(2, 'gasolma01', 'Marc Gasol', 'MEM', 9)] }
    mockApi({ [WINNERS]: { ...awardWinners, items: [...awardWinners.items, moncrief, brooks] } })
    renderAt('/premios?ver=dpoy')
    const dpoy = await screen.findByRole('table', { name: 'Ganadores: DPOY' })
    const stacked = (cell: Element) => [...cell.querySelectorAll('.stacked > li')].map((s) => s.textContent)
    const [, moncriefRow] = bodyRows(dpoy)
    // cada empatado en su línea (una lista), con su equipo, y sus votos en la columna de al lado, en el mismo
    // orden
    expect(stacked(moncriefRow.children[5]))
      .toEqual(['Bobby Jones (PHI)', 'Larry Bird (BOS)', 'Maurice Cheeks (PHI)', 'Michael Cooper (LAL)'])
    expect(stacked(moncriefRow.children[6])).toEqual(['6', '6', '6', '6'])
    renderAt('/premios?ver=mip')
    const mip = await screen.findByRole('table', { name: 'Ganadores: Jugador más mejorado' })
    const [row] = bodyRows(mip)
    expect(stacked(row.children[3])).toEqual(['George Hill (SAS)', 'Kevin Durant (OKC)', 'Marc Gasol (MEM)'])
    expect(stacked(row.children[4])).toEqual(['7', '17', '9'])
    // ningún 3.º: en esta lista, la única temporada es 2010, así que sus columnas ni salen (como las de votos sin votos)
    expect(within(mip).getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['Temporada', 'Ganador', 'Votos al 1.º', '2.º', 'Votos al 1.º'])
  })

  it('campeones: la final de cada temporada terminada lleva a su cuadro, con el MVP de las Finales', async () => {
    mockApi({ '/seasons?limit=500': seasons, [WINNERS]: awardWinners })
    renderAt('/premios?ver=campeones')
    const table = await screen.findByRole('table', { name: 'Campeones de cada temporada' })
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['Temporada', 'Liga', 'Campeón', 'Subcampeón', 'Final', 'MVP de las Finales'])
    // 1955: aún no se entregaba
    expect(bodyRows(table).map(cells)).toEqual([
      ['2015-16', 'NBA', 'CLE', 'GSW', '4-3', 'LeBron James'],
      ['1954-55', 'NBA', 'SYR', 'FTW', '4-3', '—'],
    ])
    // el enlace dice adónde lleva, no solo «4-3»
    expect(within(table).getByRole('link', { name: 'Cuadro de playoffs 2015-16: final 4-3' }))
      .toHaveAttribute('href', '/playoffs/2016')
    expect(within(table).getByRole('link', { name: 'LeBron James' })).toHaveAttribute('href', '/jugador/jamesle01')
    expect(screen.getByText(/temporadas terminadas/)).toHaveTextContent('El MVP de las Finales se entrega desde 1968-69')
  })

  it('MVP de las Finales del subcampeón (como Jerry West en 1968-69): con su equipo, en campeones y en todo', async () => {
    // sintético: en 1954-55 aún no se entregaba; FTW es el subcampeón de esa temporada en los datos de prueba
    const runnerUp = { ...awardWinners.items[1], season: 1955, player_id: 'subcamp01', player_name: 'Del Subcampeón',
      teams: ['FTW'] }
    mockApi({ '/seasons?limit=500': seasonsWith2000, [WINNERS]: { ...awardWinners, items: [...awardWinners.items, runnerUp] } })
    renderAt('/premios?ver=campeones')
    const champions = await screen.findByRole('table', { name: 'Campeones de cada temporada' })
    // el del campeón, sin nada más
    expect(bodyRows(champions).map((r) => cells(r).at(-1))).toEqual(['LeBron James', '—', 'Del Subcampeón (FTW, subcampeón)'])
    expect(screen.getByText(/temporadas terminadas/)).toHaveTextContent('entre paréntesis, su equipo si no era el campeón')
    renderAt('/premios')
    const all = await screen.findByRole('table', { name: 'Campeón y premios de cada temporada' })
    expect(bodyRows(all).map((r) => cells(r)[3])).toEqual(['LeBron James', '—', 'Del Subcampeón (FTW, subcampeón)'])
  })

  it('MVP de las Finales: el equipo de la final y sin columnas de votación', async () => {
    mockApi({ [WINNERS]: awardWinners })
    renderAt('/premios?ver=finals_mvp')
    const table = await screen.findByRole('table', { name: 'Ganadores: MVP de las Finales' })
    // sin votación: ni votos ni 2.º y 3.º
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Temporada', 'Ganador'])
    expect(within(table).getByTitle('Con el equipo con el que jugó la final')).toHaveTextContent('Ganador')
    expect(bodyRows(table).map(cells)).toEqual([['2015-16', 'LeBron James (CLE)']])
    const note = screen.getByText(/Basketball-Reference no recoge su votación/)
    expect(note).toHaveTextContent('Desde la temporada 2015-16.')
    expect(note).toHaveTextContent('Entre paréntesis, su equipo en la final')
    expect(note).toHaveTextContent('Jerry West')
    expect(note).not.toHaveTextContent('El orden lo deciden')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('MVP de las Finales')
  })

  it('una lista que no existe es la de todo', async () => {
    mockApi({ '/seasons?limit=500': seasons, [WINNERS]: awardWinners })
    renderAt('/premios?ver=nada')
    expect(await screen.findByRole('table', { name: 'Campeón y premios de cada temporada' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Ver' })).toHaveValue('todos')
  })

  it('la temporada terminada enseña sus premios y su draft; la que está en curso, no', async () => {
    mockApi({
      '/seasons/2016': season2016, '/seasons?limit=500': seasons, [WINNERS]: awardWinners,
      '/seasons/2027': { ...season2016, ...seasons.items[0] },
    })
    renderAt('/temporada/2016')
    const awards = await screen.findByRole('region', { name: 'Premios' })
    // lista de definiciones: cada premio y su ganador
    expect(within(awards).getAllByRole('term').map((dt) => dt.textContent))
      .toEqual(['MVP', 'MVP de las Finales', 'ROY'])
    expect(within(awards).getAllByRole('definition').map((dd) => dd.textContent))
      .toEqual(['Stephen Curry · GSW', 'LeBron James · CLE', 'Karl-Anthony Towns · MIN'])
    expect(within(awards).getByRole('link', { name: 'Todos los campeones y premios' })).toHaveAttribute('href', '/premios')
    expect(screen.getByRole('link', { name: 'Draft de 2016' })).toHaveAttribute('href', '/draft/2016')
    renderAt('/temporada/2027')
    await screen.findByRole('heading', { level: 1, name: 'Temporada 2026-27' })
    expect(screen.getAllByRole('region', { name: 'Premios' })).toHaveLength(1)
    expect(screen.getAllByRole('link', { name: /^Draft de/ })).toHaveLength(1)
  })

  it('temporada de antes de 1953: su mejor novato, con la nota de que la NBA aún no lo entregaba', async () => {
    mockApi({ '/seasons/1950': { ...season1955, season: 1950 }, '/seasons?limit=500': seasons, [WINNERS]: awardWinners })
    renderAt('/temporada/1950')
    const awards = await screen.findByRole('region', { name: 'Premios' })
    expect(within(awards).getAllByRole('term').map((dt) => dt.textContent)).toEqual(['ROY'])
    expect(within(awards).getAllByRole('definition').map((dd) => dd.textContent)).toEqual(['Alex Groza · INO'])
    expect(awards).toHaveTextContent('La NBA entrega el ROY desde 1952-53')
  })

  it('la cabecera lleva al draft y a los premios', async () => {
    mockApi({ '/seasons?limit=500': seasons })
    renderAt('/')
    const nav = screen.getByRole('navigation', { name: 'Principal' })
    expect(within(nav).getByRole('link', { name: 'Draft' })).toHaveAttribute('href', '/draft')
    expect(within(nav).getByRole('link', { name: 'Premios' })).toHaveAttribute('href', '/premios')
    const quick = await screen.findByRole('complementary', { name: 'Accesos rápidos' })
    expect(within(quick).getByRole('link', { name: /Último draft/ })).toHaveAttribute('href', '/draft/2016')
  })
})

describe('quintetos y All-Star', () => {
  const cards = () => screen.getAllByRole('region').filter((r) => r.matches('.selection-card'))
    .map((r) => [r.getAttribute('aria-label'), within(r).getAllByRole('listitem').map((li) => li.textContent)])

  it('se eligen en el mismo selector que los premios: la última temporada, con un quinteto en cada tarjeta', async () => {
    const fetchMock = mockApi({ [WINNERS]: awardWinners, '/selections/all_nba': allNba2016 })
    renderAt('/premios?ver=mvp')
    await screen.findByRole('table', { name: 'Ganadores: MVP' })
    const view = screen.getByRole('combobox', { name: 'Ver' })
    expect(within(within(view).getByRole('group', { name: 'Quintetos y All-Star' })).getAllByRole('option')
      .map((o) => o.textContent)).toEqual(['All-NBA', 'All-Defensive', 'All-Rookie', 'All-Star'])
    await userEvent.setup().selectOptions(view, 'all_nba')
    expect(await screen.findByRole('heading', { level: 2, name: 'Temporada 2015-16' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('All-NBA')
    expect(document.title).toBe('All-NBA 2015-16 · NBA Cortex')
    expect(cards()).toEqual([
      ['Primer quinteto', ['G Stephen Curry (GSW)', 'F LeBron James (CLE)']], ['Segundo quinteto', ['F Kevin Durant (OKC)']],
    ])
    expect(screen.getAllByTitle('Alero o ala-pívot').map((a) => a.textContent)).toEqual(['F', 'F'])
    expect(screen.getByRole('link', { name: 'Kevin Durant' })).toHaveAttribute('href', '/jugador/duranke01')
    expect(screen.getByRole('link', { name: 'OKC' })).toHaveAttribute('href', '/equipo/OKC/2016')
    expect(screen.getByText(/G: base o escolta/)).toHaveTextContent('Desde la temporada 1948-49.')
    expect(fetchMock.mock.calls.map(([url]) => String(url)).at(-1)).toBe('/api/v1/selections/all_nba')
  })

  it('se cambia de temporada con el selector y con las flechas, y se conserva al pasar a otra lista', async () => {
    const season = (s: SeasonSelections, year: number, next: number) => ({ ...s, season: year, previous: null, next })
    mockApi({
      '/selections/all_nba': allNba2016, '/selections/all_nba?season=1949': season(allNba2016, 1949, 2015),
      '/selections/all_nba?season=2015': season(allNba2016, 2015, 2016),
      '/selections/all_star?season=2015': season(allStar2016, 2015, 2016),
    })
    renderAt('/premios?ver=all_nba')
    const user = userEvent.setup()
    const picker = await screen.findByRole('combobox', { name: 'Ir a otra temporada' })
    expect(picker).toHaveValue('2016')
    await user.selectOptions(picker, '1949')
    await user.click(screen.getByRole('button', { name: 'Ir' }))
    expect(await screen.findByRole('heading', { level: 2, name: 'Temporada 1948-49' })).toBeInTheDocument()
    expect(screen.getByText(/quintetos de la BAA/)).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: '2014-15 →' }))
    expect(await screen.findByRole('heading', { level: 2, name: 'Temporada 2014-15' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('2015')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Ver' }), 'all_star')
    expect(await screen.findByRole('region', { name: 'Este' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Temporada 2014-15')
    expect(cards()).toEqual([['Este', ['LeBron James (CLE)']], ['Oeste', ['Stephen Curry (GSW)']]])
    expect(screen.getByText(/también los que causaron baja/)).not.toHaveTextContent('G: base')
  })

  it('equipos de capitanes, sin equipo en los datos y quintetos con empate', async () => {
    const captains = { ...allStar2016, groups: [{ team_number: null, all_star_team: 'Team LeBron',
      players: [{ player_id: 'johnsma02', player_name: 'Magic Johnson', position: null, teams: [] }] }] }
    const six = Array.from({ length: 6 }, (_, i) => ({ player_id: `rookie0${i}`, player_name: `Rookie ${i}`, position: null,
      teams: ['GSW'] }))
    const rookies: SeasonSelections = { kind: 'all_rookie', season: 1989, previous: null, next: null, years: [1989],
      groups: [{ team_number: 1, all_star_team: null, players: six }] }
    mockApi({ '/selections/all_star': captains, '/selections/all_rookie?season=1989': rookies })
    renderAt('/premios?ver=all_star')
    expect(await screen.findByRole('region', { name: 'Team LeBron' })).toHaveTextContent(/Magic Johnson$/)
    renderAt('/premios?ver=all_rookie&temporada=1989')
    const note = await screen.findByText(/más de cinco en un quinteto por empate/)
    // el único quinteto que falta en los datos
    expect(note).toHaveTextContent('Falta el segundo quinteto de esta temporada')
  })

  it('sin elegir temporada, cada lista enseña su última, aunque no sea la misma', async () => {
    mockApi({ '/selections/all_star': { ...allStar2016, season: 2017, years: [2017, 2016] }, '/selections/all_nba': allNba2016 })
    renderAt('/premios?ver=all_star')
    expect(await screen.findByRole('heading', { level: 2, name: 'Temporada 2016-17' })).toBeInTheDocument()
    await userEvent.setup().selectOptions(screen.getByRole('combobox', { name: 'Ver' }), 'all_nba')
    expect(await screen.findByRole('heading', { level: 2, name: 'Temporada 2015-16' })).toBeInTheDocument()
  })

  it('una temporada sin esa lista y sin conexión para buscar las demás: el aviso y el error', async () => {
    mockApi({ '/selections/all_star?season=1999': { status: 404, body: { detail: 'No hay All-Star de 1999' } },
      '/selections/all_star': { status: 500, body: null } })
    renderAt('/premios?ver=all_star&temporada=1999')
    expect(await screen.findByText('No hay All-Star de 1998-99')).toBeInTheDocument()
    expect(await screen.findByRole('alert')).toHaveTextContent('Error del servidor')
  })

  it('una temporada sin esa lista: lo dice, con las que hay antes y después; con una dirección no válida, la última', async () => {
    const all = { ...allStar2016, years: [2016, 2000, 1998, 1997] }
    mockApi({ '/selections/all_star?season=1999': { status: 404, body: { detail: 'No hay All-Star de 1999' } },
      '/selections/all_star?season=2000': { ...all, season: 2000 }, '/selections/all_star': all })
    renderAt('/premios?ver=all_star&temporada=1999')
    expect(await screen.findByText('No hay All-Star de 1998-99')).toBeInTheDocument()
    expect(document.title).toBe('All-Star 1998-99 · NBA Cortex')
    expect(await screen.findByRole('link', { name: '← 1997-98' }))
      .toHaveAttribute('href', '/premios?ver=all_star&temporada=1998')
    // la que no hay no está en el selector: no enseña otra en su lugar
    expect(screen.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveDisplayValue('Elegir…')
    await userEvent.setup().click(screen.getByRole('link', { name: '1999-00 →' }))
    expect(await screen.findByRole('heading', { level: 2, name: 'Temporada 1999-00' })).toBeInTheDocument()
    renderAt('/premios?ver=all_star&temporada=abc')
    expect(await screen.findAllByRole('region', { name: 'Este' })).toHaveLength(2)
  })
})
