import type { GameSummary, TeamBox } from '../api/types.gen'
import { DASH, int, num } from './format'
import { seasonTypeLabel } from './labels'

/**
 * Total de equipo que la fuente no trae, o que sus jugadores contradicen, y los datos completan con la suma de sus
 * jugadores (nunca las pérdidas).
 */
export type FilledStat = TeamBox['filled_from_players'][number]

/** Nombre de cada total que se puede completar, en el orden del box score. */
export const FILLED_STAT_LABELS: Record<FilledStat, string> = {
  fg: 'tiros de campo anotados', fga: 'tiros de campo intentados', fg3: 'triples anotados',
  fg3a: 'triples intentados', ft: 'tiros libres anotados', fta: 'tiros libres intentados',
  orb: 'rebotes ofensivos', drb: 'rebotes defensivos', trb: 'rebotes', ast: 'asistencias', stl: 'robos',
  blk: 'tapones', pf: 'faltas personales',
}

/**
 * Totales completados con la suma de los jugadores en alguno de los equipos de un partido, sin repetir y en el orden
 * del box score. Los completa Silver (solo si los jugadores cuadran con el marcador y con sus totales de temporada de
 * Basketball-Reference); la web no suma nada por su cuenta.
 */
export function filledStats(teams: TeamBox[]): FilledStat[] {
  const filled = new Set(teams.flatMap((t) => t.filled_from_players))
  return (Object.keys(FILLED_STAT_LABELS) as FilledStat[]).filter((key) => filled.has(key))
}

/** Qué partido es: play-in, partido n.º X de una serie o una etiqueta especial de la regular (Copa, Londres…). */
export function gameTag(g: GameSummary): string {
  if (g.season_type === 'playoffs') {
    return g.series_game_number ? `Playoffs · partido ${g.series_game_number}` : 'Playoffs'
  }
  if (g.season_type === 'play_in') return 'Play-in'
  return g.game_label ?? seasonTypeLabel(g.season_type)
}

/** Anotados-intentados (8-17; en los totales de una carrera, 12.192-24.537); sin ningún dato, raya. */
export function shots(made: number | null, att: number | null): string {
  if (made === null && att === null) return DASH
  return `${int(made)}-${int(att)}`
}

/** Anotados-intentados por partido, con un decimal (11,7-23,7); sin ningún dato, raya. */
export function shotsPerGame(made: number | null, att: number | null): string {
  if (made === null && att === null) return DASH
  return `${num(made)}-${num(att)}`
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
