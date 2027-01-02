import { expect, test, type Page } from '@playwright/test'

// Recorrido por las páginas con los datos reales: casos conocidos de Gold (los mismos que tests/test_api_data.py).

/** Falla si la página escribe errores en la consola (excepciones de React, peticiones rotas…). */
function watchConsole(page: Page): string[] {
  const errors: string[] = []
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(msg.text())
  })
  page.on('pageerror', (error) => errors.push(error.message))
  return errors
}

test('portada: temporadas con su campeón', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/')
  await expect(page.getByRole('link', { name: /^2015-16/ })).toContainText('CLE')
  await expect(page.getByRole('link', { name: /^1946-47/ })).toContainText('PHW')
  expect(errors).toEqual([])
})

test('día: la jornada del 14-11-2007 y su box score', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/dia/2007-11-14')
  await expect(page.getByText(/^13 partidos/)).toBeVisible()
  await page.getByRole('link', { name: 'Box score: UTA en TOR' }).click()
  await expect(page).toHaveURL(/\/partido\/0020700104$/)
  await expect(page.getByRole('table', { name: 'Box score · UTA' })).toBeVisible()
  // la fecha del partido vuelve a la jornada, y de ahí se pasa al día anterior con partidos
  await page.getByRole('link', { name: 'Miércoles, 14 de noviembre de 2007' }).click()
  await page.getByRole('link', { name: /13 nov 2007/ }).click()
  await expect(page).toHaveURL(/\/dia\/2007-11-13$/)
  expect(errors).toEqual([])
})

test('partido: séptimo de la final de 2016', async ({ page }) => {
  await page.goto('/partido/0041500407')
  const cle = page.getByRole('table', { name: 'Box score · CLE' })
  await expect(cle.getByRole('row', { name: /LeBron James/ })).toContainText('27')
  await expect(page.getByRole('link', { name: 'Partido 7 de la serie' })).toBeVisible()
})

test('jugador traspasado: Durant 2023 con su total y sus dos equipos', async ({ page }) => {
  await page.goto('/jugador/duranke01')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Kevin Durant')
  const table = page.getByRole('table', { name: 'Temporada regular', exact: true })
  const season = table.getByRole('row').filter({ has: page.getByRole('link', { name: '2022-23' }) })
  await expect(season).toContainText('Total (2 eq.)')
  await expect(table.locator('a[href="/equipo/BRK/2023"]')).toHaveText('BRK')
  await expect(table.locator('a[href="/equipo/PHO/2023"]')).toHaveText('PHO')
})

test('jugador: la carrera de Jordan al pie, en promedios y en totales', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/jugador/jordami01')
  const basic = page.getByRole('region', { name: 'Temporadas', exact: true })
  const perGame = basic.locator('tfoot tr')
  await expect(perGame).toContainText('Carrera15 temporadas')
  await expect(perGame).toContainText('30,1')  // puntos por partido
  // se pulsa la etiqueta, como una persona: el círculo de la opción está oculto
  await basic.getByText('Totales', { exact: true }).click()
  await expect(basic.getByRole('table', { name: 'Temporada regular, totales' }).locator('tfoot tr')).toContainText('32.292')
  await basic.getByText('Playoffs', { exact: true }).click()
  const playoffs = basic.getByRole('table', { name: 'Playoffs, totales' }).locator('tfoot tr')
  await expect(playoffs).toContainText('13 temporadas')
  await expect(playoffs).toContainText('5987')
  expect(errors).toEqual([])
})

test('jugador: las avanzadas de Kareem en su tabla, sin desplazarla, en promedios y en totales', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/jugador/abdulka01')
  const advanced = page.getByRole('region', { name: 'Estadísticas avanzadas', exact: true })
  const career = advanced.locator('tfoot tr')
  await expect(career).toContainText('Carrera20 temporadas')
  await expect(career).toContainText('24,6')  // PER
  await expect(career).toContainText('0,228')  // WS/48
  expect(await advanced.locator('.table-scroll').evaluate((e) => e.scrollWidth - e.clientWidth)).toBe(0)
  await advanced.getByText('Totales', { exact: true }).click()
  await expect(advanced.getByRole('columnheader')).toHaveText(['Temporada', 'Equipo', 'PJ', 'MIN', 'OWS', 'DWS', 'WS', 'VORP'])
  expect(errors).toEqual([])
})

test('el +/- y el On-Off de los playoffs, en la ficha y en los líderes', async ({ page }) => {
  await page.goto('/jugador/jamesle01')
  const advanced = page.getByRole('region', { name: 'Estadísticas avanzadas', exact: true })
  await advanced.getByText('Playoffs', { exact: true }).click()
  const row2016 = advanced.getByRole('row', { name: /^2015-16/ })
  await expect(row2016.getByRole('cell').nth(-2)).toHaveText('13,3')
  await expect(row2016.getByRole('cell').last()).toHaveText('19,0')
  await expect(advanced.getByText(/calculados con los quintetos/)).toBeVisible()
  await page.goto('/lideres/2016?stat=net_plus_minus_per_100_poss&tipo=playoffs')
  await expect(page.getByText(/y otros 60 de su equipo sin él/)).toBeVisible()
  await expect(page.getByRole('row').nth(1)).toContainText('Paul George')
})

test('líderes: una avanzada de promedio, otra de total y una que lidera el valor más bajo', async ({ page }) => {
  await page.goto('/lideres/2016')
  const stat = page.getByRole('combobox', { name: 'Estadística' })
  const first = page.getByRole('table').locator('tbody tr').first()
  await stat.selectOption('usg_pct')
  await expect(first).toContainText('DeMarcus Cousins')
  await expect(first).toContainText('35,4')
  await stat.selectOption('ows')
  await expect(first).toContainText('Stephen Curry')
  await stat.selectOption('def_rtg')
  await expect(first).toContainText('Hassan Whiteside')
  await expect(page.getByText(/De menor a mayor/)).toBeVisible()
})

test('equipo: los Warriors del 73-9', async ({ page }) => {
  await page.goto('/equipo/GSW/2016')
  await expect(page.getByText('73-9').first()).toBeVisible()
  await expect(page.getByText('Subcampeón (4-3)')).toBeVisible()
})

test('playoffs: cuadro de 2016 y la serie de la final', async ({ page }) => {
  await page.goto('/playoffs/2016')
  await expect(page.getByRole('region', { name: 'Cuadro de playoffs' }).getByRole('heading', { level: 2 })).toHaveText([
    'Primera ronda', 'Semifinales de conferencia', 'Final de conferencia', 'Final',
  ])
  // simulador: los Warriors del 73-9, favoritos al empezar; antes del séptimo de la Final, solo quedan dos
  const odds = page.getByRole('table', { name: 'Probabilidad de superar cada ronda' })
  await expect(odds.getByRole('row').nth(1)).toContainText('GSW')
  await page.getByRole('combobox', { name: 'Simular desde' }).selectOption({ label: 'el 19 jun 2016, con lo jugado antes' })
  await expect(page).toHaveURL(/desde=0041500407/)
  await expect(odds.getByRole('row').nth(3).getByRole('cell').last()).toHaveText(/^0\s%$/)
  await page.getByRole('link', { name: 'Serie CLE-GSW: partidos' }).click()
  const rows = page.getByRole('table', { name: 'Partidos de la serie' }).getByRole('row')
  await expect(rows).toHaveCount(8)
  await expect(rows.last()).toContainText('CLE 4-3')
  await expect(page.getByRole('columnheader', { name: 'Prob. CLE' })).toBeVisible()
  await expect(rows.nth(5)).toContainText('%')
  // promedios de la serie: LeBron, el que más minutos jugó de CLE (29,7 puntos en 7 partidos)
  const lebron = page.getByRole('table', { name: 'Promedios · CLE' }).getByRole('row').nth(1)
  await expect(lebron).toContainText('LeBron James')
  await expect(lebron).toContainText('29,7')
  await expect(page.getByRole('table', { name: 'Promedios · GSW' })).toContainText('Stephen Curry')
})

test('temporada 1954-55: divisiones y Baltimore sin balance', async ({ page }) => {
  await page.goto('/temporada/1955')
  await expect(page.getByRole('table', { name: 'División Este' })).toContainText('Syracuse Nationals')
  await expect(page.getByRole('table')).toHaveCount(2)
  await expect(page.getByText(/^Sin balance en los datos/)).toContainText('Baltimore Bullets')
  await expect(page.getByRole('link', { name: 'Cuadro de playoffs' })).toBeVisible()
})

test('quintetos y All-Star: desde el selector de premios, el último año y luego otro', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/premios')
  await page.getByRole('combobox', { name: 'Ver' }).selectOption('all_nba')
  await expect(page.getByRole('region', { name: 'Tercer quinteto' }).getByRole('listitem')).toHaveCount(5)
  await page.getByRole('combobox', { name: 'Ir a otra temporada' }).selectOption('2016')
  await page.getByRole('button', { name: 'Ir', exact: true }).click()
  await expect(page).toHaveURL('/premios?ver=all_nba&temporada=2016')
  await expect(page.getByRole('region', { name: 'Primer quinteto' }).getByRole('listitem'))
    .toHaveText([/Russell Westbrook \(OKC\)/, /Stephen Curry/, /Kawhi Leonard/, /LeBron James/, /DeAndre Jordan/])
  await page.getByRole('combobox', { name: 'Ver' }).selectOption('all_star')
  await expect(page.getByRole('region', { name: 'Este', exact: true })).toContainText('LeBron James (CLE)')
  await expect(page.getByRole('region', { name: 'Oeste' })).toContainText('Kobe Bryant (LAL)')
  // «Atrás»: primero la lista de antes y luego la temporada de antes
  await page.goBack()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('All-NBA')
  await expect(page.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('2016')
  await page.goBack()
  await expect(page).toHaveURL('/premios?ver=all_nba')
  await expect(page.getByRole('combobox', { name: 'Ir a otra temporada' })).not.toHaveValue('2016')
  expect(errors).toEqual([])
})

test('quintetos: al cambiar de lista, el selector enseña la temporada que se ve, aunque se eligiera otra sin ir', async ({ page }) => {
  await page.goto('/premios?ver=all_nba&temporada=2016')
  const view = page.getByRole('combobox', { name: 'Ver' })
  const picker = page.getByRole('combobox', { name: 'Ir a otra temporada' })
  const shows = (name: string) => expect(page.getByRole('region', { name, exact: true })).toBeVisible()
  await shows('Primer quinteto')
  // las dos listas, ya en la caché: al cambiar no se pasa por «Cargando…» y el selector no se vuelve a crear solo
  await view.selectOption('all_star')
  await shows('Este')
  await view.selectOption('all_nba')
  await shows('Primer quinteto')
  await picker.selectOption('1948') // de la BAA: el All-Star no la tiene
  await view.selectOption('all_star')
  await shows('Este')
  await expect(picker).toHaveValue('2016')
})

test('móvil estrecho: con las flechas y el selector, la página no se desborda a lo ancho', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  for (const path of ['/lideres/2016', '/temporada/2016', '/draft/2003', '/premios?ver=all_star&temporada=2016']) {
    await page.goto(path)
    await expect(page.getByRole('button', { name: 'Ir', exact: true })).toBeVisible()
    await expect(page.locator('table, .selection-card').first()).toBeVisible()
    expect(await page.evaluate<number>('document.documentElement.scrollWidth'), path).toBeLessThanOrEqual(360)
  }
})

test('líderes: de 2025-26 a 1985-86 con el selector, sin perder la estadística', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/lideres/2026?stat=fg3&per=total')
  await page.getByRole('combobox', { name: 'Ir a otra temporada' }).selectOption('1986')
  await page.getByRole('button', { name: 'Ir' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Líderes 1985-86')
  await expect(page).toHaveURL('/lideres/1986?stat=fg3&per=total')
  await expect(page.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('1986')
  // «Atrás» vuelve a la temporada de antes, con su selector y sus filtros
  await page.goBack()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Líderes 2025-26')
  await expect(page.getByRole('combobox', { name: 'Ir a otra temporada' })).toHaveValue('2026')
  await expect(page.getByRole('combobox', { name: 'Estadística' })).toHaveValue('fg3')
  expect(errors).toEqual([])
})

test('draft de 2003: por orden, con su equipo de la temporada siguiente', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/draft/2003')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Draft de 2003')
  const rows = page.getByRole('table', { name: 'Elecciones del draft de 2003' }).getByRole('row')
  await expect(rows).toHaveCount(59)
  await expect(rows.nth(1)).toContainText('LeBron James')
  await expect(rows.nth(1).getByRole('link', { name: 'CLE' })).toHaveAttribute('href', '/equipo/CLE/2004')
  await page.getByRole('link', { name: '2004 →' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Draft de 2004')
  // cualquier año desde el selector, sin pasar de uno en uno
  await page.getByRole('combobox', { name: 'Ir al draft de otro año' }).selectOption('1980')
  await page.getByRole('button', { name: 'Ir' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Draft de 1980')
  expect(errors).toEqual([])
})

test('palmarés: Alvin Robertson, segundo quinteto de la NBA en 1986 (no el primero)', async ({ page }) => {
  await page.goto('/jugador/roberal01')
  const palmares = page.getByRole('region', { name: 'Palmarés' })
  await expect(palmares.getByRole('listitem').filter({ hasText: 'Segundo quinteto de la NBA' })).toContainText('1985-86')
  await expect(palmares).not.toContainText('Primer quinteto de la NBA')
  await expect(palmares.getByRole('listitem').filter({ hasText: 'Primer quinteto defensivo' })).toContainText('2×')
})

test('palmarés: los cuatro anillos de Robert Parish, tres con BOS y uno con CHI', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/jugador/parisro01')
  const rings = page.getByRole('region', { name: 'Palmarés' }).getByRole('listitem').first()
  await expect(rings).toHaveText('4×Campeón de la NBA1980-81, 1983-84, 1985-86 (BOS) · 1996-97 (CHI)')
  expect(errors).toEqual([])
})

test('premios: el MVP unánime de Curry con el 2.º y el 3.º, y el empate del mejor novato de 2000', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/premios')
  const all = page.getByRole('table', { name: 'Campeón y premios de cada temporada' })
  const season2016 = all.getByRole('row').filter({ has: page.getByRole('link', { name: '2015-16' }) })
  await expect(season2016).toContainText('CLE')
  await expect(season2016).toContainText('Stephen Curry')
  await page.getByRole('combobox', { name: 'Ver' }).selectOption('roy')
  const roy = page.getByRole('table', { name: 'Ganadores: ROY' })
  await expect(roy.getByRole('row').filter({ has: page.getByRole('link', { name: '1999-00' }) }))
    .toHaveText([/Elton Brand/, /Steve Francis/])
  await page.goto('/premios?ver=mvp')
  const curry = page.getByRole('table', { name: 'Ganadores: MVP' }).getByRole('row')
    .filter({ has: page.getByRole('link', { name: '2015-16' }) })
  await expect(curry).toContainText('131')
  // el 2.º y el 3.º, con su equipo y, al lado, sus votos al 1.º
  const cellsOf = async (row: typeof curry) => row.locator('td, th').allTextContents()
  expect((await cellsOf(curry)).slice(3)).toEqual(['Kawhi Leonard (SAS)', '0', 'LeBron James (CLE)', '0'])
  const magic = page.getByRole('table', { name: 'Ganadores: MVP' }).getByRole('row')
    .filter({ has: page.getByRole('link', { name: '1988-89' }) })
  expect((await cellsOf(magic)).slice(1)).toEqual(['Magic Johnson (LAL)', '42,5', 'Michael Jordan (CHI)', '27,5',
    'Karl Malone (UTA)', '5'])
  expect(errors).toEqual([])
})

test('MVP de las Finales: en los campeones, en su lista y en el palmarés de LeBron', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/premios?ver=campeones')
  const champions = page.getByRole('table', { name: 'Campeones de cada temporada' })
  const season2016 = champions.getByRole('row').filter({ has: page.getByRole('link', { name: '2015-16' }) })
  await expect(season2016).toContainText('LeBron James')
  await expect(season2016).not.toContainText('subcampeón')
  // el único MVP de las Finales de un equipo que perdió la final: con su equipo
  await expect(champions.getByRole('row').filter({ has: page.getByRole('link', { name: '1968-69' }) }))
    .toContainText('Jerry West (LAL, subcampeón)')
  await page.goto('/premios?ver=finals_mvp')
  const west = page.getByRole('table', { name: 'Ganadores: MVP de las Finales' }).getByRole('row')
    .filter({ has: page.getByRole('link', { name: '1968-69' }) })
  await expect(west).toContainText('Jerry West')
  await expect(west.getByRole('link', { name: 'LAL' })).toHaveAttribute('href', '/equipo/LAL/1969')
  await page.goto('/jugador/jamesle01')
  const finals = page.getByRole('region', { name: 'Palmarés' }).getByRole('listitem')
    .filter({ hasText: 'MVP de las Finales' })
  await expect(finals).toContainText('4×')
  await expect(finals).toContainText('2011-12, 2012-13, 2015-16, 2019-20')
  expect(errors).toEqual([])
})

test('líderes y búsqueda', async ({ page }) => {
  await page.goto('/lideres/2016')
  await expect(page.getByRole('table').getByRole('row').nth(1)).toContainText('Stephen Curry')
  await page.getByRole('combobox', { name: 'Buscar jugador' }).fill('pleiss')
  await page.getByRole('option', { name: /Tibor Pleiß/ }).click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tibor Pleiß')
})

test('históricos: de la portada a la lista, de carrera, de una temporada y de un partido', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/')
  await page.getByRole('navigation', { name: 'Principal' }).getByRole('link', { name: 'Históricos' }).click()
  const regular = page.getByRole('region', { name: 'Récords en temporada regular' })
  await expect(regular.getByRole('listitem').filter({ hasText: 'Asistencias' })).toContainText('John Stockton')
  await expect(page.getByRole('region', { name: 'Récords en playoffs' }).getByRole('listitem').filter({ hasText: 'Rebotes' }))
    .toContainText('Bill Russell4104')
  const first = page.getByRole('table').locator('tbody tr').first()
  await regular.getByRole('link', { name: 'Victorias' }).click()
  await expect(first).toContainText('Kareem Abdul-Jabbar1074')
  // de las victorias no hay récord de una temporada: van todos los de esa fase
  await page.getByRole('link', { name: 'En una temporada' }).click()
  await page.getByRole('link', { name: 'Ver la lista completa de puntos' }).click()
  await expect(first).toContainText('Wilt Chamberlain50,36')
  await page.getByRole('link', { name: 'En un partido' }).click()
  await expect(page).toHaveURL(/\/historicos\/regular\?en=partido&stat=pts$/)
  await expect(first).toContainText('Wilt Chamberlain1002 mar 1962')
  await page.getByRole('link', { name: 'Playoffs', exact: true }).click()
  await expect(first).toContainText('Michael Jordan63')
  // en el móvil más estrecho, las pestañas no desbordan la página
  await page.setViewportSize({ width: 320, height: 640 })
  expect(await page.locator('html').evaluate((e) => e.scrollWidth)).toBeLessThanOrEqual(320)
  await page.setViewportSize({ width: 1280, height: 720 })
  // la marca lleva a su partido
  await first.getByRole('link', { name: '20 abr 1986' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText('BOS')
  // los triples-dobles: cuántos en toda la temporada
  await page.goto('/historicos/regular?en=temporada&stat=triple_doubles')
  await expect(page.locator('tbody tr').first()).toContainText('Russell Westbrook422016-17OKC81')
  expect(errors).toEqual([])
})

test('equipos: de la lista a una franquicia, sus temporadas, sus líderes y sus premios', async ({ page }) => {
  const errors = watchConsole(page)
  await page.goto('/')
  await page.getByRole('navigation', { name: 'Principal' }).getByRole('link', { name: 'Equipos' }).click()
  await page.getByRole('button', { name: 'Ordenar por Campeonatos' }).first().click()
  const first = page.getByRole('table').first().locator('tbody tr').first()
  await expect(first).toContainText('Boston Celtics18')
  await page.getByRole('link', { name: 'Los Angeles Lakers' }).click()
  await expect(page.getByRole('row').filter({ hasText: '1959-60' })).toContainText('Minneapolis Lakers')
  await expect(page.getByRole('row').filter({ hasText: '1986-87' })).toContainText('Campeón (4-2)')
  const views = page.getByRole('navigation', { name: 'Qué ver del equipo' })
  await views.getByRole('link', { name: 'Líderes' }).click()
  await page.getByRole('link', { name: 'Playoffs', exact: true }).click()
  await page.getByRole('link', { name: 'Ver la lista completa de asistencias' }).click()
  await expect(first).toContainText('Magic Johnson2346')
  await views.getByRole('link', { name: 'Premios' }).click()
  await expect(page.getByRole('region', { name: 'MVP', exact: true })).toContainText('Kobe Bryant2007-08')
  // en el móvil más estrecho no desborda
  await page.setViewportSize({ width: 320, height: 640 })
  expect(await page.locator('html').evaluate((e) => e.scrollWidth)).toBeLessThanOrEqual(320)
  // y desde la página de un equipo en una temporada
  await page.goto('/equipo/SEA/1996')
  await page.getByRole('link', { name: 'Historia del equipo' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Oklahoma City Thunder')
  expect(errors).toEqual([])
})

// Con la respuesta del agente simulada: nunca se pregunta al LLM de verdad, que gasta saldo
test('chat: una pregunta, lo que consulta y de ahí a la página con esos datos', async ({ page }) => {
  const errors = watchConsole(page)
  const events = [
    { type: 'tool_call', id: 'a', name: 'player_career', arguments: { player_id: 'jamesle01', season_type: 'playoffs' } },
    { type: 'tool_result', id: 'a', ok: true },
    { type: 'text', delta: 'LeBron James, **28,4 puntos**.\n\n| Jugador | Puntos |\n|---|---:|\n| LeBron James | 28,4 |' },
    { type: 'done', model: 'simulado', input_tokens: 1, cached_tokens: 0, output_tokens: 1 },
  ]
  await page.route('**/api/v1/chat', (route) => route.fulfill({ contentType: 'text/event-stream',
    body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('') }))
  await page.goto('/')
  await page.getByRole('navigation', { name: 'Principal' }).getByRole('link', { name: 'Chat' }).click()
  await page.getByRole('textbox', { name: 'Tu pregunta' }).fill('¿Cuántos puntos mete LeBron en playoffs?')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('cell', { name: '28,4' })).toBeVisible()
  // el nombre del jugador sale de la API real
  await page.getByRole('link', { name: 'Carrera de LeBron James en playoffs' }).click()
  await expect(page.getByRole('heading', { level: 1, name: /LeBron James/ })).toBeVisible()
  await page.goBack()
  await expect(page.getByText('28,4 puntos')).toBeVisible()
  expect(errors).toEqual([])
})

test('chat: parar no envía la pregunta que se está escribiendo', async ({ page }) => {
  let asked = 0
  // nunca contesta: la respuesta sigue en marcha hasta que se para
  await page.route('**/api/v1/chat', () => { asked += 1 })
  await page.goto('/chat')
  const box = page.getByRole('textbox', { name: 'Tu pregunta' })
  await box.fill('La primera')
  await page.keyboard.press('Enter')
  await box.fill('La siguiente, a medias')
  await page.getByRole('button', { name: 'Parar' }).click()
  await expect(page.getByText('Has parado la respuesta.')).toBeVisible()
  await expect(box).toHaveValue('La siguiente, a medias')
  await expect(box).toBeFocused()
  expect(asked).toBe(1)
})
