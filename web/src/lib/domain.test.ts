import { describe, expect, it } from 'vitest'

import {
  awardWinners, durant, finals2016, g7, g7Detail, gsw2016, odds2016, oldGame, playoffs1954, playoffs2016, regularGame,
  season1955, season2016, undrafted,
} from '../test/fixtures'
import { AWARD_CODES, AWARD_SHORT, readAwardsView, SELECTION_KINDS, winnersBySeason } from './awards'
import { filledStats, gameTag, ratio, shots, shotsPerGame, winnerSide } from './games'
import { awardLabel, isStat, selectionLabel } from './labels'
import { leadersQueryString, leaderValue, readLeadersQuery } from './leaders'
import { draftText, honourSeasons, honours, isTradedPart, isTradedTotal } from './players'
import { bracketOrder, cutoffOption, laterCutoffs, oddsHeader, rounds, seriesRows } from './playoffs'
import { parseSeason, to } from './routes'
import { playoffSummary, standingGroups, teamsWithoutRecord } from './teams'
import { alnumCount, compareValues, decadeOf } from './text'

describe('totales de equipo completados', () => {
  const [cle, gsw] = oldGame.teams

  it('los de los dos equipos, sin repetir y en el orden del box score', () => {
    expect(filledStats([{ ...cle, filled_from_players: ['drb', 'fg3a'] }, { ...gsw, filled_from_players: ['ast', 'fg3a'] }]))
      .toEqual(['fg3a', 'drb', 'ast'])
  })

  it('sin ninguno, ni sin equipos, no hay nada que avisar', () => {
    expect(filledStats(g7Detail.teams)).toEqual([])
    expect(filledStats([])).toEqual([])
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
    expect(shots(12192, 24537)).toBe('12.192-24.537')  // los totales de una carrera
    expect(shotsPerGame(11.714286, 23.714286)).toBe('11,7-23,7')
    expect(shotsPerGame(0, 0)).toBe('0,0-0,0')
    expect(shotsPerGame(null, null)).toBe('—')
    expect(shotsPerGame(4, null)).toBe('4,0-—')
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

  it('palmarés: anillos, solo premios ganados, MVP de las Finales, All-Star y quintetos', () => {
    expect(honours(durant)).toEqual([
      { label: 'Campeón de la NBA', seasons: [2017, 2018], teams: ['GSW', 'GSW'] },
      { label: 'MVP', seasons: [2014] },
      { label: 'MVP de las Finales', seasons: [2017, 2018] },
      { label: 'All-Star', seasons: [2010, 2011] },
      { label: 'Primer quinteto de la NBA', seasons: [2014] },
    ])
    expect(honours(undrafted)).toEqual([])
  })

  it('palmarés: las temporadas de los anillos, por tramos con el mismo equipo (Parish y Horry)', () => {
    const rings = (list: [number, string][]) => honours({ ...undrafted,
      championships: list.map(([season, team_abbr]) => ({ season, team_abbr })) })[0]
    expect(honourSeasons(rings([[1981, 'BOS'], [1984, 'BOS'], [1986, 'BOS'], [1997, 'CHI']])))
      .toBe('1980-81, 1983-84, 1985-86 (BOS) · 1996-97 (CHI)')
    expect(honourSeasons(rings([[1994, 'HOU'], [1995, 'HOU'], [2000, 'LAL'], [2001, 'LAL'], [2002, 'LAL'],
      [2005, 'SAS'], [2007, 'SAS']])))
      .toBe('1993-94, 1994-95 (HOU) · 1999-00, 2000-01, 2001-02 (LAL) · 2004-05, 2006-07 (SAS)')
    // sin equipo, solo las temporadas
    expect(honourSeasons({ label: 'All-Star', seasons: [2010, 2011] })).toBe('2009-10, 2010-11')
  })

  it('palmarés: los premios en el orden de /premios, no por la temporada en que se ganó el primero (LeBron)', () => {
    const lebron = {
      // en el orden de la API: por temporada (el mejor novato, el primero)
      awards: [
        { season: 2004, award: 'roy', award_share: 0.8, first_place_votes: 78, winner: true },
        { season: 2009, award: 'mvp', award_share: 0.969, first_place_votes: 109, winner: true },
        { season: 2010, award: 'mvp', award_share: 0.98, first_place_votes: 116, winner: true },
      ],
      finals_mvp_seasons: [2012, 2013], all_star_seasons: [], all_league: [], championships: [],
    }
    expect(honours(lebron).map((h) => h.label)).toEqual(['MVP', 'MVP de las Finales', 'ROY'])
    expect(honours(lebron)[0].seasons).toEqual([2009, 2010])
  })

  it('palmarés: cada quinteto con su número, por separado y en orden (Alvin Robertson)', () => {
    const robertson = {
      awards: [], all_star_seasons: [], finals_mvp_seasons: [], championships: [],
      // en el orden de la API: por temporada
      all_league: [
        { season: 1986, selection_type: 'All-Defense', team_number: 2 },
        { season: 1986, selection_type: 'All-NBA', team_number: 2 },
        { season: 1987, selection_type: 'All-Defense', team_number: 1 },
        { season: 1988, selection_type: 'All-Defense', team_number: 2 },
      ],
    }
    expect(honours(robertson)).toEqual([
      { label: 'Segundo quinteto de la NBA', seasons: [1986] },
      { label: 'Primer quinteto defensivo', seasons: [1987] },
      { label: 'Segundo quinteto defensivo', seasons: [1986, 1988] },
    ])
  })

  it('quintetos: el número en el nombre; uno desconocido, tal cual', () => {
    expect(selectionLabel('All-NBA', 3)).toBe('Tercer quinteto de la NBA')
    expect(selectionLabel('All-BAA', 1)).toBe('Primer quinteto de la BAA')
    expect(selectionLabel('All-Rookie', 2)).toBe('Segundo quinteto de rookies')
    expect(selectionLabel('All-NBA', null)).toBe('Quinteto de la NBA')
    expect(selectionLabel('All-NBA', 4)).toBe('Quinteto de la NBA (4.º)')
    expect(selectionLabel('All-Europe', 1)).toBe('All-Europe (1.º)')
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

  it('simulador: días elegibles y cabeceras de cada ronda', () => {
    // el primer día no tiene nada jugado antes: es el inicio de los playoffs
    expect(laterCutoffs(odds2016.cutoffs).map((c) => c.game_date)).toEqual(['2016-06-02', '2016-06-19'])
    expect(odds2016.rounds.map((r) => oddsHeader(r).label)).toEqual(
      ['Primera ronda', 'Semifinales de conferencia', 'Final de conferencia', 'Título'])
    expect(oddsHeader({ round_num: 1, round_name: 'Round Robin', depth_from_finals: 2 }).title)
      .toBe('Probabilidad de superar la ronda: liguilla')
  })

  it('simulador: la opción del selector es la del día que se ve', () => {
    const c = odds2016.cutoffs
    expect(cutoffOption(c, null, null)).toBe('')
    expect(cutoffOption(c, '0041500407', null)).toBe('0041500407')
    // desde el primer día es lo mismo que desde el inicio
    expect(cutoffOption(c, '0041500111', null)).toBe('')
    expect(cutoffOption(c, '0041500112', '2016-04-16')).toBe('')
    // otro partido del 19 de junio: la opción de ese día
    expect(cutoffOption(c, '0041500408', '2016-06-19')).toBe('0041500407')
    // sin saber de qué día es (cargando, o un partido sin simulación): el propio partido
    expect(cutoffOption(c, '0041400401', null)).toBe('0041400401')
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
    // al pasar de un total a una avanzada, la dirección no arrastra un «total» que no se aplica
    expect(leadersQueryString({ stat: 'usg_pct', per: 'total', type: 'regular', offset: 0 })).toBe('?stat=usg_pct')
  })

  it('decimales según la estadística', () => {
    expect(leaderValue(30.06, 'pts', 'game')).toBe('30,1')
    expect(leaderValue(2375, 'pts', 'total')).toBe('2375')
    expect(leaderValue(0.3176, 'ws_per_48', 'game')).toBe('0,318')
    expect(leaderValue(0.669, 'ts_pct', 'game')).toBe('66,9\u00a0%')  // de 0 a 1 en la API
    expect(leaderValue(0.819, 'fg3a_rate', 'game')).toBe('0,819')  // una proporción, como en Basketball-Reference
    expect(leaderValue(95, 'def_rtg', 'game')).toBe('95')
    expect(leaderValue(13.8, 'ows', 'game')).toBe('13,8')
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
    expect(to.draft(2003)).toBe('/draft/2003')
    expect(to.awards()).toBe('/premios')
    expect(to.awards('mvp')).toBe('/premios?ver=mvp')
  })
})

describe('premios', () => {
  it('la lista de la dirección: campeones, un premio o, si no, todo', () => {
    expect(readAwardsView('campeones')).toBe('campeones')
    expect(readAwardsView('clutch_poy')).toBe('clutch_poy')
    expect(readAwardsView('finals_mvp')).toBe('finals_mvp')
    for (const kind of SELECTION_KINDS) expect(readAwardsView(kind)).toBe(kind)
    for (const other of [null, '', 'todos', 'finals', 'MVP', 'toString']) expect(readAwardsView(other)).toBe('todos')
  })

  it('el MVP de las Finales va detrás del MVP, en la lista y en las cabeceras cortas', () => {
    expect(AWARD_CODES.slice(0, 3)).toEqual(['mvp', 'finals_mvp', 'dpoy'])
    expect(AWARD_SHORT.finals_mvp).toBe('MVP Finales')
    expect(awardLabel('finals_mvp')).toBe('MVP de las Finales')
  })

  it('ganadores por temporada y premio, con los dos del empate', () => {
    const bySeason = winnersBySeason(awardWinners.items)
    expect([...bySeason.keys()]).toEqual([2016, 2001, 2000, 1989, 1955, 1950])
    expect([...(bySeason.get(2016)?.keys() ?? [])]).toEqual(['mvp', 'finals_mvp', 'roy'])
    expect(bySeason.get(2000)?.get('roy')?.map((w) => w.player_name)).toEqual(['Elton Brand', 'Steve Francis'])
    expect(winnersBySeason([]).size).toBe(0)
  })
})
