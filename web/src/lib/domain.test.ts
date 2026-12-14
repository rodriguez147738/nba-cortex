import { describe, expect, it } from 'vitest'

import {
  durant, finals2016, g7, gsw2016, oldGame, playoffs1954, playoffs2016, regularGame, season1955, season2016, undrafted,
} from '../test/fixtures'
import { gameTag, ratio, shots, winnerSide, withPlayerTotals } from './games'
import { isStat } from './labels'
import { leadersQueryString, leaderValue, readLeadersQuery } from './leaders'
import { draftText, honours, isTradedPart, isTradedTotal } from './players'
import { bracketOrder, rounds, seriesRows } from './playoffs'
import { parseSeason, to } from './routes'
import { playoffSummary, standingGroups, teamsWithoutRecord } from './teams'
import { alnumCount, compareValues, decadeOf } from './text'

describe('totales de equipo', () => {
  // 1984: el equipo no trae triples intentados, rebotes ofensivos y defensivos ni pérdidas; sus dos jugadores, sí
  const [cle] = oldGame.teams
  const players = oldGame.players.filter((p) => p.franchise_id === cle.franchise_id)

  it('completa con la suma de los jugadores solo lo que falta', () => {
    const { team, filled } = withPlayerTotals(cle, players, 1984)
    expect(filled).toEqual(['fg3a', 'orb', 'drb', 'tov'])
    expect([team.fg3a, team.orb, team.drb, team.tov]).toEqual([6, 2, 8, 4])
    expect([team.fg, team.trb]).toEqual([cle.fg, cle.trb])  // lo que sí viene no se toca
  })

  it('si a algún jugador le falta el dato, no se inventa', () => {
    const { team, filled } = withPlayerTotals(cle, [players[0], { ...players[1], tov: null }], 1984)
    expect(filled).not.toContain('tov')
    expect(team.tov).toBeNull()
    expect(withPlayerTotals(cle, [], 1984).filled).toEqual([])
  })

  it('si los puntos de los jugadores no suman el marcador, falta alguien: no se completa nada', () => {
    const { team, filled } = withPlayerTotals({ ...cle, pts: 125 }, players, 1984)
    expect(filled).toEqual([])
    expect(team.orb).toBeNull()
    expect(withPlayerTotals({ ...cle, pts: null }, players, 1984).filled).toEqual([])
  })

  it('antes de 1979-80 no hay triples que completar', () => {
    const { team, filled } = withPlayerTotals({ ...cle, fg3: null }, players.map((p) => ({ ...p, fg3: 0, fg3a: 0, ft: 2 })), 1964)
    expect(filled).toEqual(['orb', 'drb', 'tov'])
    expect([team.fg3, team.fg3a]).toEqual([null, null])
  })

  it('se descarta lo que contradice a la fuente', () => {
    // más triples anotados (3, de la fuente) que intentados (1, de los jugadores): no 3-1 ni 300 %
    const threes = withPlayerTotals({ ...cle, fg3: 3 }, players.map((p, i) => ({ ...p, fg3a: i })), 1984)
    expect(threes.filled).not.toContain('fg3a')
    expect(threes.team.fg3a).toBeNull()
    // rebotes ofensivos y defensivos que no suman el total de la fuente (12)
    const rebounds = withPlayerTotals({ ...cle, trb: 12 }, players, 1984)
    expect(rebounds.filled).toEqual(['fg3a', 'tov'])
    expect([rebounds.team.orb, rebounds.team.drb]).toEqual([null, null])
    // tiros de campo que no dan los puntos del marcador (2 × 7 + 2 + 2 ≠ 20)
    const score = withPlayerTotals({ ...cle, fg: null }, [players[0], { ...players[1], fg: 3 }], 1984)
    expect(score.filled).not.toContain('fg')
    expect(score.team.fg).toBeNull()
  })
})

describe('draft', () => {
  it('con año pero sin ronda (1949): no es «No drafteado»', () => {
    expect(draftText({ draft_year: 1949, draft_round: null, draft_number: null })).toBe('1949 · ronda desconocida')
    expect(draftText({ draft_year: null, draft_round: null, draft_number: null })).toBe('No drafteado')
  })
})

describe('partidos', () => {
  it('etiqueta de cada tipo de partido', () => {
    expect(gameTag(g7)).toBe('Playoffs · partido 7')
    expect(gameTag(regularGame)).toBe('Temporada regular')
    expect(gameTag({ ...regularGame, game_label: 'Emirates NBA Cup' })).toBe('Emirates NBA Cup')
    expect(gameTag({ ...regularGame, season_type: 'play_in', game_label: 'East Play-In' })).toBe('Play-in')
  })

  it('tiros y porcentajes sin datos', () => {
    expect(shots(8, 17)).toBe('8-17')
    expect(shots(null, null)).toBe('—')
    expect(shots(5, null)).toBe('5-—')
    expect(ratio(5, 0)).toBeNull()
    expect(ratio(null, 10)).toBeNull()
    expect(ratio(5, 10)).toBe(0.5)
  })

  it('ganador solo con marcador completo', () => {
    expect(winnerSide(g7)).toBe('away')
    expect(winnerSide({ ...g7, home: { ...g7.home, pts: null } })).toBeNull()
  })
})

describe('jugadores', () => {
  it('draft: oficial, sin número o no drafteado', () => {
    expect(draftText(durant)).toBe('2007 · 1.ª ronda · n.º 2')
    expect(draftText({ draft_year: 1949, draft_round: 1, draft_number: null })).toBe('1949 · 1.ª ronda')
    expect(draftText({ draft_year: null, draft_round: 2, draft_number: 15 })).toBe('2.ª ronda · n.º 15')
    expect(draftText(undrafted)).toBe('No drafteado')
  })

  it('traspasados: la fila TOT es el total y las de equipo van debajo', () => {
    const [tot, brk, , playoffs] = durant.seasons
    expect([isTradedTotal(tot), isTradedPart(tot)]).toEqual([true, false])
    expect([isTradedTotal(brk), isTradedPart(brk)]).toEqual([false, true])
    expect([isTradedTotal(playoffs), isTradedPart(playoffs)]).toEqual([false, false])
  })

  it('palmarés: solo premios ganados, All-Star y quintetos', () => {
    expect(honours(durant)).toEqual([
      { label: 'MVP', seasons: [2014] },
      { label: 'All-Star', seasons: [2010, 2011] },
      { label: 'Mejor quinteto de la NBA', seasons: [2014] },
    ])
    expect(honours(undrafted)).toEqual([])
  })
})

describe('equipos y clasificación', () => {
  it('cómo acabó la temporada', () => {
    expect(playoffSummary(gsw2016)).toBe('Subcampeón (4-3)')
    expect(playoffSummary({ ...gsw2016, series: [{ ...gsw2016.series[1], won: true }] })).toBe('Campeón (4-3)')
    expect(playoffSummary({ ...gsw2016, series: [{ ...gsw2016.series[0], won: false }] }))
      .toBe('Eliminado en la primera ronda (4-1)')
    expect(playoffSummary({ ...gsw2016, series: [], played_play_in: true })).toBe('Eliminado en el play-in')
    expect(playoffSummary({ ...gsw2016, series: [] })).toBe('No jugó los playoffs')
    expect(playoffSummary({ ...gsw2016, series: [], season_complete: false })).toBe('Temporada en curso')
  })

  it('por conferencias desde 1971', () => {
    const groups = standingGroups(season2016.standings)
    expect(groups.map((g) => g.name)).toEqual(['Conferencia Este', 'Conferencia Oeste'])
    expect(groups[0].teams.map((t) => t.team_abbr)).toEqual(['CLE', 'TOR'])
  })

  it('por divisiones antes; el equipo sin balance va aparte', () => {
    const groups = standingGroups(season1955.standings)
    expect(groups.map((g) => g.name)).toEqual(['División Este', 'División Oeste'])
    expect(groups[0].teams.map((t) => t.team_abbr)).toEqual(['SYR', 'NYK'])
    expect(teamsWithoutRecord(season1955.standings).map((t) => t.team_abbr)).toEqual(['BLB'])
  })

  it('los equipos sin grupo, en uno propio al final', () => {
    const [gsw, cle] = season2016.standings
    const groups = standingGroups([{ ...gsw, conference: null }, cle])
    expect(groups.map((g) => g.name)).toEqual(['Conferencia Este', 'Sin conferencia'])
    const old = standingGroups([{ ...season1955.standings[0], division: null }, season1955.standings[1]])
    expect(old.map((g) => g.name)).toEqual(['División Este', 'Sin división'])
  })
})

describe('playoffs', () => {
  it('rondas ordenadas, aunque falte alguna', () => {
    expect(rounds(playoffs2016.series).map((r) => [r.num, r.name])).toEqual([
      [1, 'Primera ronda'], [3, 'Final de conferencia'], [4, 'Final'],
    ])
    expect(rounds(playoffs1954.series)[0].name).toBe('Liguilla')
  })

  it('cuadro: cada serie, a la altura de las dos de las que salieron sus equipos', () => {
    const s = (id: string, round: number, winner: string, loser: string) => ({
      ...finals2016, series_id: id, round_num: round, round_name: 'X', winner_abbr: winner, loser_abbr: loser,
    })
    const ordered = bracketOrder(rounds([
      s('A-B', 1, 'A', 'B'), s('C-D', 1, 'C', 'D'), s('E-F', 1, 'E', 'F'), s('G-H', 1, 'G', 'H'),
      s('X-Y', 1, 'X', 'Y'),  // no sigue en el cuadro (p. ej. una exención): al final
      s('E-A', 2, 'E', 'A'), s('G-C', 2, 'G', 'C'), s('G-E', 3, 'G', 'E'),
    ]))
    expect(ordered.map((r) => r.series.map((x) => x.series_id))).toEqual([
      ['G-H', 'C-D', 'E-F', 'A-B', 'X-Y'], ['G-C', 'E-A'], ['G-E'],
    ])
  })

  it('marcador de la serie tras cada partido', () => {
    const rows = seriesRows(finals2016)
    expect(rows.map((r) => r.standing)).toEqual([
      'CLE 0-1', 'CLE 0-2', 'CLE 1-2', 'CLE 1-3', 'CLE 2-3', 'CLE 3-3', 'CLE 4-3',
    ])
    expect(rows[6].winner).toBe('CLE')
  })
})

describe('líderes', () => {
  it('lee los filtros de la dirección con valores por defecto', () => {
    expect(readLeadersQuery(new URLSearchParams(''))).toEqual({ stat: 'pts', per: 'game', type: 'regular', offset: 0 })
    expect(readLeadersQuery(new URLSearchParams('stat=ast&per=total&tipo=playoffs&desde=50')))
      .toEqual({ stat: 'ast', per: 'total', type: 'playoffs', offset: 50 })
    // las avanzadas no tienen total; una estadística o un desplazamiento raros se ignoran
    expect(readLeadersQuery(new URLSearchParams('stat=per&per=total')).per).toBe('game')
    expect(readLeadersQuery(new URLSearchParams('stat=toString&desde=-5'))).toMatchObject({ stat: 'pts', offset: 0 })
  })

  it('la dirección se puede volver a leer', () => {
    const q = { stat: 'blk' as const, per: 'total' as const, type: 'playoffs' as const, offset: 50 }
    expect(readLeadersQuery(new URLSearchParams(leadersQueryString(q)))).toEqual(q)
  })

  it('decimales según la estadística', () => {
    expect(leaderValue(30.06, 'pts', 'game')).toBe('30,1')
    expect(leaderValue(2375, 'pts', 'total')).toBe('2375')
    expect(leaderValue(0.3176, 'ws_per_48', 'game')).toBe('0,318')
  })

  it('solo estadísticas de la lista cerrada', () => {
    expect(isStat('pts')).toBe(true)
    expect(isStat('constructor')).toBe(false)
    expect(isStat(null)).toBe(false)
  })
})

describe('utilidades', () => {
  it('letras y números como los cuenta la búsqueda', () => {
    expect(alnumCount("o'neal")).toBe(5)
    expect(alnumCount('æ.')).toBe(1)
    expect(alnumCount('%%')).toBe(0)
  })

  it('décadas por el año de inicio', () => {
    expect(decadeOf(2016)).toBe(2010)
    expect(decadeOf(2020)).toBe(2010)
    expect(decadeOf(2021)).toBe(2020)
  })

  it('los nulos siempre al final', () => {
    const values = [3, null, 10, undefined, 1]
    expect([...values].sort((a, b) => compareValues(a, b, 'desc'))).toEqual([10, 3, 1, null, undefined])
    expect([...values].sort((a, b) => compareValues(a, b, 'asc'))).toEqual([1, 3, 10, null, undefined])
    expect(['Ña', 'Na', 'Zo'].sort((a, b) => compareValues(a, b, 'asc'))).toEqual(['Na', 'Ña', 'Zo'])
  })

  it('direcciones de la web', () => {
    expect(parseSeason('2016')).toBe(2016)
    for (const bad of [undefined, '1946', 'abcd', '20160', '2101']) expect(parseSeason(bad)).toBeNull()
    expect(to.search("o'neal")).toBe("/buscar?q=o%27neal")
    expect(to.player("o'neal01")).toBe("/jugador/o'neal01")
  })
})
