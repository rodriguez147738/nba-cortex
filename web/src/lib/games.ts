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

/**
 * Totales de un equipo completando con la suma de sus jugadores los que no trae la fuente (en muchos partidos
 * antiguos faltan los intentos de triple, los rebotes ofensivos y defensivos o las pérdidas del equipo, pero no los
 * de cada jugador). Solo si todos los jugadores tienen el dato: con un hueco, la suma no sería el total. Devuelve
 * también cuáles se han completado.
 */
export function withPlayerTotals(team: TeamBox, players: PlayerBox[]): { team: TeamBox; filled: BoxStat[] } {
  const out: TeamBox = { ...team }
  const filled: BoxStat[] = []
  for (const key of Object.keys(BOX_STATS) as BoxStat[]) {
    if (team[key] !== null || players.length === 0) continue
    let sum = 0
    for (const p of players) {
      const value = p[key]
      if (value === null) {
        sum = Number.NaN
        break
      }
      sum += value
    }
    if (Number.isNaN(sum)) continue
    out[key] = sum
    filled.push(key)
  }
  return { team: out, filled }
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
