import type { GameSummary, PlayerBox, TeamBox } from '../api/types.gen'
import { seasonTypeLabel } from './labels'

/** Estadísticas del box score que suman los jugadores, con su nombre para las notas. */
export const BOX_STATS = {
  fg: 'tiros de campo anotados', fga: 'tiros de campo intentados', fg3: 'triples anotados',
  fg3a: 'triples intentados', ft: 'tiros libres anotados', fta: 'tiros libres intentados',
  orb: 'rebotes ofensivos', drb: 'rebotes defensivos', trb: 'rebotes', ast: 'asistencias', stl: 'robos',
  blk: 'tapones', tov: 'pérdidas', pf: 'faltas personales',
} as const

export type BoxStat = keyof typeof BOX_STATS

/** Primera temporada con línea de tres (1979-80). */
export const THREE_POINT_SINCE = 1980

function sumOf(players: PlayerBox[], key: BoxStat | 'pts'): number | null {
  let sum = 0
  for (const p of players) {
    const value = p[key]
    if (value === null) return null
    sum += value
  }
  return sum
}

/**
 * Totales de un equipo completando con la suma de sus jugadores los que no trae la fuente (en muchos partidos
 * antiguos faltan los intentos de triple, los rebotes ofensivos y defensivos o las pérdidas del equipo, pero no los
 * de cada jugador). Devuelve también cuáles se han completado. Para no inventar nada:
 * - solo si los puntos de los jugadores suman el marcador: si no, al box score le falta alguien;
 * - solo si todos los jugadores tienen el dato: con un hueco, la suma no sería el total;
 * - sin triples antes de 1979-80, cuando no había línea de tres;
 * - se descarta lo completado si contradice lo que sí trae la fuente: más anotados que intentados, más triples que
 *   tiros de campo, tiros que no dan los puntos o rebotes ofensivos y defensivos que no suman el total.
 */
export function withPlayerTotals(team: TeamBox, players: PlayerBox[], season: number): { team: TeamBox; filled: BoxStat[] } {
  if (players.length === 0 || team.pts === null || sumOf(players, 'pts') !== team.pts) return { team, filled: [] }
  const out: TeamBox = { ...team }
  const filled = new Set<BoxStat>()
  for (const key of Object.keys(BOX_STATS) as BoxStat[]) {
    if (team[key] !== null || (season < THREE_POINT_SINCE && (key === 'fg3' || key === 'fg3a'))) continue
    const sum = sumOf(players, key)
    if (sum === null) continue
    out[key] = sum
    filled.add(key)
  }
  const discard = (...keys: BoxStat[]) => {
    for (const key of keys) {
      if (filled.delete(key)) out[key] = null
    }
  }
  // cada regla: las estadísticas que relaciona y si se cumple con sus valores (solo se mira si se conocen todas)
  const rules: [BoxStat[], (v: number[]) => boolean][] = [
    [['fg', 'fga'], ([fg, fga]) => fg <= fga],
    [['fg3', 'fg3a'], ([fg3, fg3a]) => fg3 <= fg3a],
    [['ft', 'fta'], ([ft, fta]) => ft <= fta],
    [['fg3', 'fg'], ([fg3, fg]) => fg3 <= fg],
    season < THREE_POINT_SINCE
      ? [['fg', 'ft'], ([fg, ft]) => 2 * fg + ft === team.pts]
      : [['fg', 'fg3', 'ft'], ([fg, fg3, ft]) => 2 * fg + fg3 + ft === team.pts],
    [['orb', 'drb', 'trb'], ([orb, drb, trb]) => orb + drb === trb],
  ]
  for (const [keys, holds] of rules) {
    const values = keys.map((key) => out[key])
    if (values.every((v) => v !== null) && !holds(values as number[])) discard(...keys)
  }
  return { team: out, filled: [...filled] }
}

/** Qué partido es: play-in, partido n.º X de una serie o una etiqueta especial de la regular (Copa, Londres…). */
export function gameTag(g: GameSummary): string {
  if (g.season_type === 'playoffs') {
    return g.series_game_number ? `Playoffs · partido ${g.series_game_number}` : 'Playoffs'
  }
  if (g.season_type === 'play_in') return 'Play-in'
  return g.game_label ?? seasonTypeLabel(g.season_type)
}

/** Anotados-intentados (8-17); sin ningún dato, raya. */
export function shots(made: number | null, att: number | null): string {
  if (made === null && att === null) return '—'
  return `${made ?? '—'}-${att ?? '—'}`
}

/** Acierto de 0 a 1; null sin intentos. */
export function ratio(made: number | null, att: number | null): number | null {
  return made !== null && att ? made / att : null
}

/** Ganador de un partido jugado: 'home', 'away' o null (sin marcador o empate imposible). */
export function winnerSide(g: Pick<GameSummary, 'home' | 'away'>): 'home' | 'away' | null {
  const { home, away } = g
  if (home.pts === null || away.pts === null || home.pts === away.pts) return null
  return home.pts > away.pts ? 'home' : 'away'
}
