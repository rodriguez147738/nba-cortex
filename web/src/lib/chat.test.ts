import { describe, expect, it } from 'vitest'

import { ApiError } from '../api/client'
import type { ChatEvent } from '../api/types.gen'
import { applyEvent, CUT, describe as describeTool, MAX_ANSWER, MAX_CHAT, newTurn, readFailure, toMessages, withName, type Turn }
  from './chat'

const answered = (question: string, text: string): Turn => ({ ...newTurn(question), text, status: 'done' })
const after = (...events: ChatEvent[]) => events.reduce(applyEvent, newTurn('¿Quién ganó?'))
const call = (id: string, name = 'champions'): ChatEvent => ({ type: 'tool_call', id, name, arguments: {} })
const done: ChatEvent = { type: 'done', model: 'x', input_tokens: 1, cached_tokens: 0, output_tokens: 1 }

describe('una respuesta', () => {
  it('se forma con sus eventos: lo de antes de una consulta es lo que cuenta mientras busca', () => {
    const turn = after({ type: 'text', delta: 'Voy a ' }, { type: 'text', delta: 'mirarlo. ' }, call('a'), call('b', 'nueva'),
      { type: 'tool_result', id: 'b', ok: false }, { type: 'tool_result', id: 'a', ok: true },
      { type: 'text', delta: '**Cleve' }, { type: 'text', delta: 'land**' }, done)
    expect(turn).toMatchObject({ status: 'done', text: '**Cleveland**', error: null })
    expect(turn.steps.map((s) => [s.label, s.state])).toEqual([
      ['Voy a mirarlo.', 'note'], ['Campeones de cada temporada', 'ok'], ['Consulta de los datos', 'failed']])
  })

  it('un error del agente: solo se repite si vale la pena', () => {
    const error = (code: 'busy' | 'unavailable' | 'incomplete'): ChatEvent => ({ type: 'error', code, message: 'Vaya' })
    expect(after(error('busy'))).toMatchObject({ status: 'failed', error: { message: 'Vaya', canRetry: true } })
    expect(after(error('unavailable')).error?.canRetry).toBe(false)
    expect(after(error('incomplete')).error?.canRetry).toBe(false)
  })

  it('un evento que no conoce no la rompe', () => {
    expect(after({ type: 'nuevo' } as unknown as ChatEvent)).toEqual(newTurn('¿Quién ganó?'))
  })
})

describe('fallos de la petición', () => {
  const now = new Date(2027, 0, 2, 15, 41, 30)

  it('el tope de preguntas dice a qué hora se puede volver', () => {
    const message = (seconds: number) => readFailure(new ApiError(429, 'Demasiadas', seconds), now).message
    expect(message(45)).toBe('Has hecho muchas preguntas seguidas. Puedes volver a preguntar a las 15:43.')
    expect(message(60_000)).toContain('mañana a las 8:22')
  })

  it('los demás, con su mensaje', () => {
    expect(readFailure(new ApiError(503, 'No está configurado'))).toEqual({ message: 'No está configurado', canRetry: false })
    expect(readFailure(new ApiError(0, 'Sin conexión'))).toEqual({ message: 'Sin conexión', canRetry: true })
    expect(readFailure(new ApiError(422, 'Muy larga')).canRetry).toBe(false)
    expect(readFailure(new TypeError('network error'))).toBe(CUT)
  })
})

describe('la conversación que se manda', () => {
  it('con lo anterior, menos lo que se quedó sin respuesta', () => {
    const turns = [answered('a', 'A'), newTurn('sin respuesta'), { ...answered('b', 'a medias'), status: 'stopped' as const }]
    expect(toMessages(turns, 'c').map((m) => `${m.role}: ${m.content}`))
      .toEqual(['user: a', 'assistant: A', 'user: b', 'assistant: a medias', 'user: c'])
  })

  it('cabe en los topes de la API quitando lo más antiguo', () => {
    const many = toMessages(Array.from({ length: 30 }, (_, i) => answered(`p${i}`, 'r')), 'última')
    expect([many.length, many[0], many.at(-1)])
      .toEqual([19, { role: 'user', content: 'p21' }, { role: 'user', content: 'última' }])
    const long = toMessages(Array.from({ length: 5 }, (_, i) => answered(`p${i}`, 'x'.repeat(20_000))), 'última')
    expect(long.length).toBe(7)
    expect(long.reduce((n, m) => n + m.content.length, 0)).toBeLessThanOrEqual(MAX_CHAT)
  })

  it('una respuesta larguísima se corta por letras enteras', () => {
    const [, answer] = toMessages([answered('a', `x${'🏀'.repeat(MAX_ANSWER)}`)], 'b')
    expect([...answer.content].length).toBe(MAX_ANSWER)
    expect(answer.content.endsWith('🏀')).toBe(true)
  })
})

describe('cómo se cuenta cada consulta', () => {
  it.each([
    ['search_player', { name: "o'neal" }, 'Buscar a «o\'neal»', '/buscar?q=o%27neal'],
    ['player_profile', { player_id: 'curryst01' }, 'Ficha y palmarés del jugador', '/jugador/curryst01'],
    ['player_career', { player_id: 'curryst01', season_type: 'playoffs' }, 'Carrera del jugador en playoffs', '/jugador/curryst01'],
    ['player_season_stats', { player_id: 'curryst01', season: 2016 }, 'Estadísticas del jugador de 2015-16', '/jugador/curryst01'],
    ['games_on_date', { date: '2016-06-19' }, 'Partidos del 19 jun 2016', '/dia/2016-06-19'],
    ['game_box_score', { game_id: '0041500407' }, 'Estadísticas de un partido', '/partido/0041500407'],
    ['champions', {}, 'Campeones de cada temporada', '/premios?ver=campeones'],
    ['season_standings', { season: 2016 }, 'Clasificación de 2015-16', '/temporada/2016'],
    ['team_season', { team_abbr: 'gsw', season: 2016 }, 'Temporada de 2015-16 de GSW', '/equipo/GSW/2016'],
    ['season_leaders', { season: 1988, stat: 'pts' }, 'Líderes de 1987-88: Puntos', '/lideres/1988?stat=pts'],
    ['season_leaders', { season: 2016, stat: 'ast', per: 'total', season_type: 'playoffs' },
      'Líderes en playoffs de 2015-16: Asistencias (total)', '/lideres/2016?stat=ast&per=total&tipo=playoffs'],
    ['season_leaders', { season: 2016, stat: 'per', per: 'total' }, 'Líderes de 2015-16: PER (eficiencia)', '/lideres/2016?stat=per'],
    ['career_leaders', { stat: 'pts' }, 'Récords de carrera: Puntos', '/historicos/regular?stat=pts'],
    ['career_leaders', { stat: 'pts', team_abbr: 'LAL', season_type: 'playoffs' }, 'Récords de carrera de LAL en playoffs: Puntos',
      '/equipos/LAL?ver=lideres&fase=playoffs&stat=pts'],
    ['season_records', { stat: 'triple_doubles' }, 'Récords de una temporada: Triples-dobles',
      '/historicos/regular?en=temporada&stat=triple_doubles'],
    ['game_records', { stat: 'pts', season_type: 'playoffs' }, 'Récords de un partido en playoffs: Puntos',
      '/historicos/playoffs?en=partido&stat=pts'],
    ['franchises', {}, 'Historia de todos los equipos', '/equipos'],
    ['franchise_history', { team_abbr: 'LAL' }, 'Historia de LAL', '/equipos/LAL'],
    ['franchise_awards', { team_abbr: 'LAL', award: 'mvp' }, 'Premios de LAL: MVP', '/equipos/LAL?ver=premios'],
    ['franchise_awards', { team_abbr: 'LAL', award: 'all_star' }, 'Premios de LAL: All-Star', '/equipos/LAL?ver=premios'],
    ['playoff_bracket', { season: 2016 }, 'Playoffs de 2015-16', '/playoffs/2016'],
    ['playoff_series', { series_id: '2016-R4-CLE-GSW' }, 'Serie CLE-GSW de 2015-16', '/playoffs/2016/2016-R4-CLE-GSW'],
    ['playoff_odds', { season: 2016 }, 'Simulador: playoffs de 2015-16', '/playoffs/2016'],
    ['playoff_odds', { season: 2016, from_game: '0041500407' }, 'Simulador: playoffs de 2015-16, desde un partido',
      '/playoffs/2016?desde=0041500407'],
    ['award_winners', { award: 'mvp' }, 'MVP', '/premios?ver=mvp'],
    ['award_winners', { season: 2016 }, 'Premios de 2015-16', '/temporada/2016'],
    ['award_winners', { award: 'mvp', season: 2016 }, 'MVP de 2015-16', '/premios?ver=mvp'],
    ['season_selections', { kind: 'all_star', season: 1973 }, 'All-Star de 1972-73', '/premios?ver=all_star&temporada=1973'],
    ['draft', { year: 2003 }, 'Draft de 2003', '/draft/2003'],
    ['draft', { year: 1970, round_number: 1 }, 'Draft de 1970, ronda 1', '/draft/1970'],
    ['search_notes', { topic: 'qué es el PER' }, 'Glosario: qué es el PER', null],
  ])('%s %j', (name, args, label, href) => {
    expect(describeTool(name, args)).toMatchObject({ label, href })
  })

  it('con argumentos que no valen, sin enlace: los escribe el modelo', () => {
    const wrong = { player_id: '../admin', game_id: 'x', date: 'ayer', season: 'mil', year: null, team_abbr: '<b>', series_id: '//malo',
      stat: 'constructor', kind: 'toString', award: '__proto__' }
    for (const name of ['player_profile', 'games_on_date', 'game_box_score', 'season_standings', 'team_season', 'season_leaders',
      'career_leaders', 'game_records', 'franchise_history', 'playoff_bracket', 'playoff_series', 'season_selections', 'draft',
      'search_player', 'search_notes', 'constructor']) {
      expect(describeTool(name, wrong).href, name).toBeNull()
    }
    expect(describeTool('award_winners', wrong)).toEqual({ label: 'Premios', href: '/premios' })
  })

  it('el nombre del jugador, cuando se sabe', () => {
    expect(withName('Carrera del jugador en playoffs', 'LeBron James')).toBe('Carrera de LeBron James en playoffs')
  })
})
