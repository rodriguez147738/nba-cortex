import type { GameSummary } from '../api/types.gen'
import { seasonTypeLabel } from './labels'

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
