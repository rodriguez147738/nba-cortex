import { describe, expect, it } from 'vitest'

import { careerNote, gameNote, hasStat, HISTORY_STATS, readHistoryQuery, recordKey, recordValue, SCOPE_STATS, scopeParam,
  seasonNote, tiedNote, whereLabel, type Scope } from './history'
import { to } from './routes'

const SCOPES: Scope[] = ['career', 'season', 'game']
const query = (text: string) => readHistoryQuery(new URLSearchParams(text))

describe('dirección de los históricos', () => {
  it('se escribe y se lee igual', () => {
    expect(to.history()).toBe('/historicos')
    expect(to.history('playoffs')).toBe('/historicos/playoffs')
    expect(to.history('regular', { scope: 'game', stat: 'ast', offset: 50 }))
      .toBe('/historicos/regular?en=partido&stat=ast&desde=50')
    // el de carrera es el de por defecto y la primera página no se escribe
    expect(to.history('regular', { scope: 'career', stat: 'pts', offset: 0 })).toBe('/historicos/regular?stat=pts')
    for (const scope of SCOPES) {
      const url = to.history('regular', { scope, stat: 'blk', offset: 100 })
      expect(query(url.split('?')[1])).toEqual({ scope, stat: 'blk', offset: 100 })
    }
  })

  it('lo que no vale se queda en el valor por defecto', () => {
    expect(query('')).toEqual({ scope: 'career', stat: null, offset: 0 })
    expect(query('en=equipo&stat=xyz&desde=-3')).toEqual({ scope: 'career', stat: null, offset: 0 })
    expect(query('en=&stat=constructor')).toEqual({ scope: 'career', stat: null, offset: 0 })
    // cada récord, con sus estadísticas: no hay victorias en una temporada ni +/- de una carrera
    expect(query('en=temporada&stat=wins').stat).toBeNull()
    expect(query('stat=plus_minus').stat).toBeNull()
    expect(query('en=partido&stat=plus_minus').stat).toBe('plus_minus')
  })
})

describe('estadísticas de los históricos', () => {
  it.each(SCOPES)('%s: cada una en un solo grupo, y las de la portada, entre ellas', (scope) => {
    const all: string[] = SCOPE_STATS[scope].groups.flatMap((g) => g.stats as string[])
    expect(new Set(all).size).toBe(all.length)
    expect(SCOPE_STATS[scope].headline.every((s) => hasStat(scope, s))).toBe(true)
    expect(all.every((s) => s in HISTORY_STATS)).toBe(true)
  })

  it('las mismas que tiene la API: 22 de carrera, 20 de temporada y 18 de partido', () => {
    expect(SCOPES.map((s) => SCOPE_STATS[s].groups.flatMap((g) => g.stats as string[]).length)).toEqual([22, 20, 18])
    expect(hasStat('game', 'pf')).toBe(false)
    expect(hasStat('season', 'g')).toBe(false)
    expect(hasStat('career', null)).toBe(false)
  })
})

describe('cómo se leen', () => {
  it('totales enteros, promedios con dos decimales y +/- con signo', () => {
    expect(recordValue('career', 'pts', 43718)).toBe('43.718')
    expect(recordValue('season', 'pts', 50.3625)).toBe('50,36')
    expect(recordValue('season', 'triple_doubles', 42)).toBe('42')  // no es un promedio
    expect(recordValue('game', 'pts', 100)).toBe('100')
    // los minutos con segundos, si constan: 51,27 y 51,02 no son un empate a 51
    expect(recordValue('game', 'mp', 69)).toBe('69')
    expect([51.27, 51.02].map((v) => recordValue('game', 'mp', v))).toEqual(['51:16', '51:01'])
    expect(recordValue('career', 'mp', 57446)).toBe('57.446')
    expect(recordValue('game', 'plus_minus', 57)).toBe('+57')
  })

  it('un jugador que repite tiene una clave por temporada o partido', () => {
    const player = { rank: 1, player_id: 'chambwi01', player_name: 'Wilt Chamberlain', value: 1 }
    expect(recordKey({ ...player, g: 1045, n_seasons: 14, first_season: 1960, last_season: 1973, games_missing: null }))
      .toBe('chambwi01')
    expect(recordKey({ ...player, season: 1962, teams: ['PHW'], g: 80, games_missing: null })).toBe('chambwi01-1962')
    expect(recordKey({ ...player, game_id: '0026100492', season: 1962, game_date: '1962-03-02', team_abbr: 'PHW',
      opp_team_abbr: 'NYK', is_home: true, win: true, team_pts: 169, opp_pts: 147 })).toBe('chambwi01-0026100492')
  })

  it('dónde: la fase y si es una carrera, una temporada o un partido', () => {
    expect(whereLabel('career', 'regular')).toBe('temporada regular')
    expect(whereLabel('season', 'regular')).toBe('una temporada regular')
    expect(whereLabel('season', 'playoffs')).toBe('unos playoffs')
    expect(whereLabel('game', 'playoffs')).toBe('un partido de playoffs')
    expect(scopeParam(undefined)).toBeNull()
  })

  it('los empatados que se quedan fuera, en singular y en plural', () => {
    for (const scope of SCOPES) expect(tiedNote(scope, 'pts', 0)).toBe('')
    expect(tiedNote('game', 'pts', 1)).toBe('Otra marca iguala la última.')
    expect(tiedNote('game', 'fg3', 353)).toBe('Otras 353 marcas igualan la última.')
    expect(tiedNote('season', 'pts', 2)).toBe('Otros 2 promedios igualan el último.')
    expect(tiedNote('season', 'triple_doubles', 1)).toBe('Otra temporada iguala la última.')
    expect(tiedNote('season', 'double_doubles', 3)).toBe('Otras 3 temporadas igualan la última.')
    expect(tiedNote('career', 'triple_doubles', 1)).toBe('Otro jugador empata con el último.')
  })

  it('las notas: desde cuándo se registra, el mínimo de partidos y lo que falta', () => {
    const since = (year: number | null, ...missing: (number | null)[]) => ({ since: year, items: missing.map((m) => ({ games_missing: m })) })
    expect(careerNote('stl', since(1974))).toBe('Se registran desde la temporada 1973-74.')
    expect(careerNote('pts', since(1947))).toBe('')
    expect(careerNote('pts', since(null))).toBe('')
    expect(careerNote('wins', since(1947, 0))).toMatch(/le puede faltar alguna victoria/)
    expect(seasonNote('playoffs', 'stl', since(1974))).toBe('Mínimo para entrar: 4 partidos. Se registran desde la temporada 1973-74.')
    expect(seasonNote('regular', 'pts', since(1947))).toMatch(/55 partidos en las temporadas de 82.*45.*42.*30.*65 %/)
    // la nota de «Sin datos», solo si sale esa columna: a alguno de la página le falta algo
    expect(careerNote('triple_doubles', since(1951, null, null))).toMatch(/^Un triple-doble es llegar a 10 o más en tres .* 1950-51, la primera con rebotes\.$/)
    expect(careerNote('triple_doubles', since(1951, 0, 5))).toMatch(/«Sin datos»/)
    expect(seasonNote('regular', 'double_doubles', since(1951, 3))).toMatch(/^Un doble-doble es llegar a 10 o más en dos .*«Sin datos».*entra al acabar\.$/)
    expect(gameNote('regular', 'pts', 1955)).toMatch(/antes de la temporada 1954-55 .*Joe Fulks/)
    // los 63 puntos fueron en temporada regular
    expect(gameNote('playoffs', 'pts', 1954)).toMatch(/antes de la temporada 1953-54 .*puede faltar alguna marca\.$/)
    expect(gameNote('regular', 'stl', 1984)).not.toMatch(/Fulks/)
    // estas dos no tienen partidos sin datos
    expect(gameNote('regular', 'fg3', 1980)).toBe('Hay triples desde la temporada 1979-80.')
    expect(gameNote('playoffs', 'plus_minus', 1997)).toMatch(/Se registra desde la temporada 1996-97/)
  })
})
