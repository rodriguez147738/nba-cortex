// Históricos: qué récords hay (de toda la carrera, en una temporada o en un partido), en qué orden y cómo se leen.
import type { CareerLeader, CareerStat, GameHigh, GameStat, SeasonHigh, SeasonStat } from '../api/types.gen'
import { clock, int, num, seasonLabel, signed } from './format'
import { parseOffset } from './routes'

/** Temporada regular o playoffs: los históricos nunca los mezclan. */
export type Phase = 'regular' | 'playoffs'
export const PHASES: Phase[] = ['regular', 'playoffs']
export const isPhase = (text: string | undefined): text is Phase => text === 'regular' || text === 'playoffs'
export const phaseLabel = (phase: Phase): string => (phase === 'playoffs' ? 'playoffs' : 'temporada regular')

/** El total de toda la carrera, el promedio por partido de una temporada o la marca de un solo partido. */
export type Scope = 'career' | 'season' | 'game'
export const SCOPES: { key: Scope; label: string }[] = [
  { key: 'career', label: 'En toda la carrera' }, { key: 'season', label: 'En una temporada' },
  { key: 'game', label: 'En un partido' },
]
/** Cada uno en la dirección (?en=partido); el de carrera es el de por defecto y no lleva nada. */
const SCOPE_PARAMS: Record<Scope, string | null> = { career: null, season: 'temporada', game: 'partido' }
export const scopeParam = (scope: Scope | undefined): string | null => (scope ? SCOPE_PARAMS[scope] : null)

/** De qué son los récords, detrás de «en»: «una temporada regular», «un partido de playoffs»… */
export function whereLabel(scope: Scope, phase: Phase): string {
  if (scope === 'game') return `un partido de ${phaseLabel(phase)}`
  if (scope === 'season') return phase === 'playoffs' ? 'unos playoffs' : 'una temporada regular'
  return phaseLabel(phase)
}

export type HistoryStat = CareerStat | SeasonStat | GameStat

export const HISTORY_STATS: Record<HistoryStat, string> = {
  pts: 'Puntos',
  g: 'Partidos jugados',
  wins: 'Victorias',
  mp: 'Minutos',
  plus_minus: '+/-',
  fg: 'Tiros de campo anotados',
  fga: 'Tiros de campo intentados',
  fg2: 'Tiros de dos anotados',
  fg2a: 'Tiros de dos intentados',
  fg3: 'Triples anotados',
  fg3a: 'Triples intentados',
  ft: 'Tiros libres anotados',
  fta: 'Tiros libres intentados',
  trb: 'Rebotes',
  orb: 'Rebotes ofensivos',
  drb: 'Rebotes defensivos',
  ast: 'Asistencias',
  stl: 'Robos',
  blk: 'Tapones',
  tov: 'Pérdidas',
  pf: 'Faltas personales',
}

interface ScopeStats<S extends HistoryStat> {
  /** Todas, por grupos: el orden de la página de cada fase y el del selector */
  groups: { label: string; stats: S[] }[]
  /** Las de la portada: el número 1 de cada una */
  headline: S[]
}

type SharedStat = CareerStat & SeasonStat & GameStat
const SHOOTING: SharedStat[] = ['fg', 'fg2', 'fg3', 'ft', 'fga', 'fg2a', 'fg3a', 'fta']
const REBOUNDS_ASSISTS: SharedStat[] = ['trb', 'orb', 'drb', 'ast']

export const SCOPE_STATS: {
  career: ScopeStats<CareerStat>; season: ScopeStats<SeasonStat>; game: ScopeStats<GameStat>
} = {
  career: {
    groups: [
      { label: 'Puntos y partidos', stats: ['pts', 'g', 'wins', 'mp'] },
      { label: 'Tiro', stats: SHOOTING },
      { label: 'Rebotes y asistencias', stats: REBOUNDS_ASSISTS },
      { label: 'Robos, tapones, pérdidas y faltas', stats: ['stl', 'blk', 'tov', 'pf'] },
    ],
    headline: ['pts', 'trb', 'ast', 'stl', 'blk', 'fg3', 'g', 'wins'],
  },
  season: {
    groups: [
      { label: 'Puntos y minutos', stats: ['pts', 'mp'] },
      { label: 'Tiro', stats: SHOOTING },
      { label: 'Rebotes y asistencias', stats: REBOUNDS_ASSISTS },
      { label: 'Robos, tapones, pérdidas y faltas', stats: ['stl', 'blk', 'tov', 'pf'] },
    ],
    headline: ['pts', 'trb', 'ast', 'stl', 'blk', 'fg3', 'ft', 'mp'],
  },
  game: {
    groups: [
      { label: 'Puntos, minutos y +/-', stats: ['pts', 'mp', 'plus_minus'] },
      { label: 'Tiro', stats: SHOOTING },
      { label: 'Rebotes y asistencias', stats: REBOUNDS_ASSISTS },
      { label: 'Robos, tapones y pérdidas', stats: ['stl', 'blk', 'tov'] },
    ],
    headline: ['pts', 'trb', 'ast', 'stl', 'blk', 'fg3', 'ft', 'mp'],
  },
}

export function hasStat(scope: Scope, stat: string | null): stat is HistoryStat {
  return SCOPE_STATS[scope].groups.some((g) => (g.stats as string[]).includes(stat ?? ''))
}

export interface HistoryQuery {
  scope: Scope
  /** Sin estadística, los cinco primeros de todas */
  stat: HistoryStat | null
  offset: number
}

/** ?en=partido&stat=ast&desde=50, con valores por defecto si no son válidos. */
export function readHistoryQuery(params: URLSearchParams): HistoryQuery {
  const en = params.get('en')
  const scope = SCOPES.find((s) => en !== null && scopeParam(s.key) === en)?.key ?? 'career'
  const stat = params.get('stat')
  return { scope, stat: hasStat(scope, stat) ? stat : null, offset: parseOffset(params.get('desde')) }
}

/** Una fila de los históricos: el total de una carrera, el promedio de una temporada o la marca de un partido. */
export type HistoryRecord = CareerLeader | SeasonHigh | GameHigh
export const isGameHigh = (r: HistoryRecord): r is GameHigh => 'game_id' in r
export const isSeasonHigh = (r: HistoryRecord): r is SeasonHigh => !isGameHigh(r) && 'season' in r

/** Un jugador puede repetir con varias temporadas o partidos: su clave los lleva. */
export function recordKey(r: HistoryRecord): string {
  if (isGameHigh(r)) return `${r.player_id}-${r.game_id}`
  return isSeasonHigh(r) ? `${r.player_id}-${r.season}` : r.player_id
}

/**
 * Los promedios, con dos decimales (con uno parecerían empatados algunos que no lo están); los minutos de un partido, con
 * sus segundos si constan (51:16), por lo mismo; el +/-, con su signo; el resto, enteros.
 */
export function recordValue(scope: Scope, stat: HistoryStat, value: number): string {
  if (scope === 'season') return num(value, 2)
  if (scope === 'game' && stat === 'mp' && !Number.isInteger(value)) return clock(value)
  return stat === 'plus_minus' ? signed(value, 0) : int(value)
}

/** Los que empatan con el último y se quedan fuera del corte (a igualdad, los de carrera van por nombre). */
export function tiedNote(scope: Scope, tied: number): string {
  if (tied === 0) return ''
  const one = tied === 1
  if (scope === 'career') return one ? 'Otro jugador empata con el último.' : `Otros ${int(tied)} jugadores empatan con el último.`
  if (scope === 'season') return one ? 'Otro promedio iguala el último.' : `Otros ${int(tied)} promedios igualan el último.`
  return one ? 'Otra marca iguala la última.' : `Otras ${int(tied)} marcas igualan la última.`
}

const FIRST_SEASON = 1947

/** Lo que hay que saber de un total de carrera: desde cuándo se registra y, en las victorias, qué falta. */
export function careerNote(stat: HistoryStat, since: number | null): string {
  if (stat === 'wins') {
    return 'Partidos ganados de los que jugó. De antes de 1980 no tenemos el box score de todos los partidos: a quien jugó '
      + 'entonces le puede faltar alguna victoria.'
  }
  return since !== null && since > FIRST_SEASON ? `Se registran desde la temporada ${seasonLabel(since)}.` : ''
}

/** Lo que hay que saber de un promedio: el mínimo de partidos (src/api/routes/season_highs.py) y desde cuándo se registra. */
export function seasonNote(phase: Phase, since: number | null): string {
  const minimum = phase === 'playoffs' ? 'Mínimo para entrar: 4 partidos.'
    : 'Mínimo para entrar: 55 partidos en las temporadas de 82, y menos en las más cortas (45 en 2019-20 y 2020-21, 42 en '
      + '2011-12, 30 en 1998-99 y el 65 % de los partidos hasta 1966-67). La temporada en curso entra al acabar.'
  return since !== null && since > FIRST_SEASON ? `${minimum} Se registran desde la temporada ${seasonLabel(since)}.` : minimum
}

/** Lo que hay que saber de una marca en un partido: desde cuándo consta en todos. */
export function gameNote(phase: Phase, stat: HistoryStat, completeSince: number): string {
  const season = seasonLabel(completeSince)
  // estas dos constan en todos los partidos desde que existen
  if (stat === 'fg3') return `Hay triples desde la temporada ${season}.`
  if (stat === 'plus_minus') {
    return `Diferencia de puntos de su equipo con él en pista. Se registra desde la temporada ${season}.`
  }
  const example = stat === 'pts' && phase === 'regular' ? ', como los 63 puntos de Joe Fulks en 1949' : ''
  return `De antes de la temporada ${season} no tenemos este dato de todos los partidos: puede faltar alguna marca${example}.`
}
