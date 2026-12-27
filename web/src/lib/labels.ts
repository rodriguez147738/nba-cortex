// Textos en español de los valores que la API devuelve como códigos. Un código nuevo se muestra tal cual.
import type { Stat } from '../api/types.gen'

function lookup(table: Record<string, string>, code: string | null | undefined): string {
  if (!code) return ''
  return table[code] ?? code
}

const SEASON_TYPES: Record<string, string> = {
  regular: 'Temporada regular',
  playoffs: 'Playoffs',
  play_in: 'Play-in',
}
export const seasonTypeLabel = (code: string) => lookup(SEASON_TYPES, code)

const ROUNDS: Record<string, string> = {
  'First Round': 'Primera ronda',
  'Conference Semifinals': 'Semifinales de conferencia',
  'Conference Finals': 'Final de conferencia',
  Finals: 'Final',
  'Round Robin': 'Liguilla',
}
export const roundLabel = (code: string) => lookup(ROUNDS, code)

const ROUND_PHRASES: Record<string, string> = {
  'First Round': 'en la primera ronda',
  'Conference Semifinals': 'en las semifinales de conferencia',
  'Conference Finals': 'en la final de conferencia',
  Finals: 'en la final',
  'Round Robin': 'en la liguilla',
}
/** "Eliminado en la primera ronda" */
export const roundPhrase = (code: string) => ROUND_PHRASES[code] ?? `en ${code}`

// Épocas de datos (dim_season.era, docs/producto.md): qué estadísticas existen en cada una
const ERAS: Record<number, string> = {
  0: 'Época E0 (1947-1973): puntos, tiros, libres, asistencias y rebotes (desde 1951); sin robos, tapones ni triples.',
  1: 'Época E1 (1974-1979): se añaden robos, tapones, rebotes ofensivos y defensivos y pérdidas (desde 1978).',
  2: 'Época E2 (1980-1996): se añade el triple.',
  3: 'Época E3 (desde 1997): box score completo, +/- y ausencias con su motivo.',
}
/** Qué datos hay en una época; si llega una nueva, su nombre tal cual. */
export const eraNote = (era: number, name: string) => ERAS[era] ?? name

const CONFERENCES: Record<string, string> = { East: 'Conferencia Este', West: 'Conferencia Oeste' }
export const conferenceLabel = (code: string) => lookup(CONFERENCES, code)

const DIVISIONS: Record<string, string> = {
  Eastern: 'Este', Western: 'Oeste', Central: 'Central', Atlantic: 'Atlántico', Pacific: 'Pacífico',
  Midwest: 'Medio Oeste', Southeast: 'Sureste', Southwest: 'Suroeste', Northwest: 'Noroeste',
}
export const divisionLabel = (code: string) => `División ${lookup(DIVISIONS, code)}`

const AWARDS: Record<string, string> = {
  mvp: 'MVP',
  finals_mvp: 'MVP de las Finales',
  dpoy: 'DPOY',
  roy: 'ROY',
  smoy: 'Mejor sexto hombre',
  mip: 'Jugador más mejorado',
  clutch_poy: 'Mejor jugador en los finales igualados',
}
export const awardLabel = (code: string) => lookup(AWARDS, code)

// Quintetos ideales, en este orden. Cada uno tiene su número (All-NBA: 1.º, 2.º y 3.º): «mejor quinteto» sería solo el
// primero, así que el número va siempre en el nombre
const SELECTIONS: Record<string, string> = {
  'All-NBA': 'quinteto de la NBA',
  'All-BAA': 'quinteto de la BAA',
  'All-Defense': 'quinteto defensivo',
  'All-Rookie': 'quinteto de rookies',
}
export const SELECTION_CODES = Object.keys(SELECTIONS)
const NTH_TEAM = ['Primer', 'Segundo', 'Tercer']

/**
 * "Segundo quinteto de la NBA" (Alvin Robertson, 1986). Un quinteto o un número que no se conoce, tal cual con su
 * número: "All-Europe (4.º)".
 */
export function selectionLabel(code: string, team: number | null): string {
  const name = SELECTIONS[code]
  const nth = team !== null ? NTH_TEAM[team - 1] : undefined
  if (name && nth) return `${nth} ${name}`
  const base = name ? name.charAt(0).toUpperCase() + name.slice(1) : code
  return team !== null ? `${base} (${team}.º)` : base
}

/** "Segundo quinteto", sin decir de qué: el nombre de la lista ya está en el título de la página. */
export const lineupLabel = (team: number): string =>
  NTH_TEAM[team - 1] ? `${NTH_TEAM[team - 1]} quinteto` : `${team}.º quinteto`

/** Las posiciones de los quintetos, por su letra. */
export const POSITION_NAMES: Record<string, string> = { G: 'Base o escolta', F: 'Alero o ala-pívot', C: 'Pívot' }

/** Los equipos del All-Star: las conferencias, en español; los de los capitanes (Team LeBron), tal cual. */
export const allStarTeamLabel = (team: string): string =>
  team === 'East' ? 'Este' : team === 'West' ? 'Oeste' : team

const ABSENCE_STATUS: Record<string, string> = {
  dnp: 'No jugó',
  dnd: 'No se vistió',
  dnt: 'No viajó',
  nwt: 'No estaba con el equipo',
  inactive: 'Inactivo',
  other: 'Otra',
}
export const absenceStatusLabel = (code: string) => lookup(ABSENCE_STATUS, code)

const ABSENCE_CATEGORY: Record<string, string> = {
  injury_illness: 'Lesión o enfermedad',
  coach_decision: 'Decisión técnica',
  rest: 'Descanso',
  personal: 'Motivos personales',
  suspension: 'Sanción',
  not_with_team: 'Fuera del equipo',
  other: 'Otro motivo',
  unknown: 'Sin motivo conocido',
}
export const absenceCategoryLabel = (code: string) => lookup(ABSENCE_CATEGORY, code)

export type StatKind = 'count' | 'rate' | 'cumulative'

export interface StatInfo {
  label: string
  /** game/total: estadísticas de conteo, que admiten promedio o total; rate/cumulative: avanzadas */
  kind: StatKind
  digits: number
  /** De 0 a 1 en la API: se muestra como porcentaje */
  percent?: boolean
}

export const STATS: Record<Stat, StatInfo> = {
  pts: { label: 'Puntos', kind: 'count', digits: 1 },
  trb: { label: 'Rebotes', kind: 'count', digits: 1 },
  orb: { label: 'Rebotes ofensivos', kind: 'count', digits: 1 },
  drb: { label: 'Rebotes defensivos', kind: 'count', digits: 1 },
  ast: { label: 'Asistencias', kind: 'count', digits: 1 },
  stl: { label: 'Robos', kind: 'count', digits: 1 },
  blk: { label: 'Tapones', kind: 'count', digits: 1 },
  tov: { label: 'Pérdidas', kind: 'count', digits: 1 },
  fg: { label: 'Tiros de campo anotados', kind: 'count', digits: 1 },
  fg3: { label: 'Triples anotados', kind: 'count', digits: 1 },
  ft: { label: 'Tiros libres anotados', kind: 'count', digits: 1 },
  mp: { label: 'Minutos', kind: 'count', digits: 1 },
  // las avanzadas, con las siglas y el orden de la ficha de cada jugador
  per: { label: 'PER (eficiencia)', kind: 'rate', digits: 1 },
  ts_pct: { label: 'TS% (tiro verdadero)', kind: 'rate', digits: 1, percent: true },
  efg_pct: { label: 'eFG% (tiro efectivo)', kind: 'rate', digits: 1, percent: true },
  fg3a_rate: { label: '3PAr (triples por cada tiro de campo)', kind: 'rate', digits: 3 },
  fta_rate: { label: 'FTr (tiros libres por cada tiro de campo)', kind: 'rate', digits: 3 },
  orb_pct: { label: 'ORB% (rebote ofensivo)', kind: 'rate', digits: 1, percent: true },
  drb_pct: { label: 'DRB% (rebote defensivo)', kind: 'rate', digits: 1, percent: true },
  trb_pct: { label: 'TRB% (rebote)', kind: 'rate', digits: 1, percent: true },
  ast_pct: { label: 'AST% (asistencias)', kind: 'rate', digits: 1, percent: true },
  stl_pct: { label: 'STL% (robos)', kind: 'rate', digits: 1, percent: true },
  blk_pct: { label: 'BLK% (tapones)', kind: 'rate', digits: 1, percent: true },
  tov_pct: { label: 'TOV% (pérdidas)', kind: 'rate', digits: 1, percent: true },
  usg_pct: { label: 'USG% (uso)', kind: 'rate', digits: 1, percent: true },
  off_rtg: { label: 'ORtg (rating ofensivo)', kind: 'rate', digits: 0 },
  def_rtg: { label: 'DRtg (rating defensivo)', kind: 'rate', digits: 0 },
  ws_per_48: { label: 'WS/48 (Win Shares por 48 minutos)', kind: 'rate', digits: 3 },
  obpm: { label: 'OBPM (BPM ofensivo)', kind: 'rate', digits: 1 },
  dbpm: { label: 'DBPM (BPM defensivo)', kind: 'rate', digits: 1 },
  bpm: { label: 'BPM (estimado por 100 posesiones)', kind: 'rate', digits: 1 },
  on_court_plus_minus_per_100_poss: { label: '+/- (su equipo con él en pista)', kind: 'rate', digits: 1 },
  net_plus_minus_per_100_poss: { label: 'On-Off (su equipo con él menos sin él)', kind: 'rate', digits: 1 },
  ows: { label: 'OWS (Win Shares ofensivos)', kind: 'cumulative', digits: 1 },
  dws: { label: 'DWS (Win Shares defensivos)', kind: 'cumulative', digits: 1 },
  ws: { label: 'WS (Win Shares)', kind: 'cumulative', digits: 1 },
  vorp: { label: 'VORP (valor sobre un reemplazo)', kind: 'cumulative', digits: 1 },
}

export const STAT_CODES = Object.keys(STATS) as Stat[]

export function isStat(code: string | null): code is Stat {
  return code !== null && Object.hasOwn(STATS, code)
}
