// Equipos (franquicias): qué parte de su historia se ve y cómo se agrupan los premios de sus jugadores.
import type { Franchise, FranchiseAward, FranchiseSeason } from '../api/types.gen'
import { ordinal, seasonLabel } from './format'
import { hasStat, type HistoryStat, type Phase } from './history'
import { conferenceLabel, divisionLabel } from './labels'
import { parseOffset } from './routes'
import { playoffSummary } from './teams'

/** Las tres partes de la página de un equipo, cada una en la dirección (?ver=lideres); las temporadas, sin nada. */
export type FranchiseView = 'temporadas' | 'lideres' | 'premios'
export const FRANCHISE_VIEWS: { key: FranchiseView; label: string }[] = [
  { key: 'temporadas', label: 'Temporadas' }, { key: 'lideres', label: 'Líderes' }, { key: 'premios', label: 'Premios' },
]

export interface FranchiseQuery {
  view: FranchiseView
  phase: Phase
  /** De los líderes: sin estadística, los cinco primeros de todas */
  stat: HistoryStat | null
  offset: number
}

/** ?ver=lideres&fase=playoffs&stat=ast&desde=50, con valores por defecto si no son válidos. */
export function readFranchiseQuery(params: URLSearchParams): FranchiseQuery {
  const stat = params.get('stat')
  return {
    view: FRANCHISE_VIEWS.find((v) => v.key === params.get('ver'))?.key ?? 'temporadas',
    phase: params.get('fase') === 'playoffs' ? 'playoffs' : 'regular',
    stat: hasStat('career', stat) ? stat : null,
    offset: parseOffset(params.get('desde')),
  }
}

/** Antes, la liga solo tenía divisiones */
export const FIRST_CONFERENCE_SEASON = 1971

const spanLabel = (first: number, last: number): string =>
  (first === last ? seasonLabel(first) : `${seasonLabel(first)} a ${seasonLabel(last)}`)

/** "1946-47 a 1961-62" */
export const yearsLabel = (f: { first_season: number; last_season: number }): string => spanLabel(f.first_season, f.last_season)

/** Los nombres que tuvo y ya no tiene, sin repetir (Charlotte volvió a ser Hornets), del primero al último. */
export function formerNames(f: Pick<Franchise, 'names' | 'team_name'>): string[] {
  return [...new Set(f.names.map((n) => n.team_name))].filter((name) => name !== f.team_name)
}

/** "Seattle SuperSonics (1967-68 a 2007-08)" y, el que lleva ahora, "Oklahoma City Thunder (desde 2008-09)". */
export function namesWithYears(f: Pick<Franchise, 'names' | 'active'>): string {
  return f.names.map((n, i) => {
    const current = f.active && i === f.names.length - 1
    return `${n.team_name} (${current ? `desde ${seasonLabel(n.first_season)}` : yearsLabel(n)})`
  }).join(' · ')
}

/** Los tramos de temporadas seguidas: desde tres, "1995-96 a 1997-98". Cada uno, con la primera. */
function runs(seasons: number[]): { first: number; text: string }[] {
  const out: number[][] = []
  for (const s of [...seasons].sort((a, b) => a - b)) {
    const last = out.at(-1)
    if (last?.at(-1) === s - 1) last.push(s)
    else out.push([s])
  }
  return out.flatMap((r) => (r.length > 2 ? [{ first: r[0], text: spanLabel(r[0], r[r.length - 1]) }]
    : r.map((s) => ({ first: s, text: seasonLabel(s) }))))
}

/** Temporadas en orden, juntando tres o más seguidas: ["1995-96 a 1997-98", "1999-00", "2000-01"]. */
export const seasonRuns = (seasons: number[]): string[] => runs(seasons).map((r) => r.text)

/** Cómo acabó una temporada en los playoffs. Sin balance, el equipo se retiró y sus partidos se anularon (Baltimore, 1954-55). */
export function seasonOutcome(s: FranchiseSeason): string {
  if (s.season_complete && s.w === null) return 'Se retiró a mitad de temporada'
  return playoffSummary({ ...s, series: s.last_series ? [s.last_series] : [] })
}

/** Puesto en su conferencia (desde 1970-71) o, antes, en su división. */
export function seasonRank(s: FranchiseSeason): string | null {
  if (s.conference && s.conference_rank !== null) return `${ordinal(s.conference_rank)} de la ${conferenceLabel(s.conference)}`
  if (!s.conference && s.division && s.division_rank !== null) return `${ordinal(s.division_rank)} de la ${divisionLabel(s.division)}`
  return null
}

export type AwardKind = FranchiseAward['kind']

/** Un jugador con las veces que ganó un premio, o que lo eligieron, con el equipo. */
export interface AwardedPlayer {
  player_id: string
  player_name: string
  /** De la primera a la última */
  wins: FranchiseAward[]
}

/** Quién ganó un premio y cuántas veces: de más a menos y, a igualdad, el más reciente. */
export function awardedPlayers(awards: FranchiseAward[], kind: AwardKind): AwardedPlayer[] {
  const players = new Map<string, AwardedPlayer>()
  for (const a of awards) {
    if (a.kind !== kind) continue
    const p = players.get(a.player_id) ?? { player_id: a.player_id, player_name: a.player_name, wins: [] }
    p.wins.push(a)
    players.set(a.player_id, p)
  }
  const last = (p: AwardedPlayer) => p.wins[p.wins.length - 1].season
  return [...players.values()]
    .map((p) => ({ ...p, wins: [...p.wins].sort((a, b) => a.season - b.season) }))
    .sort((a, b) => b.wins.length - a.wins.length || last(b) - last(a) || a.player_name.localeCompare(b.player_name, 'es'))
}

/** Sus temporadas, en orden; las que jugó también en otro equipo, con los dos: ["2000-01 (ATL y PHI)", "2001-02"]. */
export function winSeasons(wins: FranchiseAward[]): string[] {
  return [
    ...runs(wins.filter((w) => w.teams.length < 2).map((w) => w.season)),
    ...wins.filter((w) => w.teams.length > 1).map((w) => ({ first: w.season, text: `${seasonLabel(w.season)} (${w.teams.join(' y ')})` })),
  ].sort((a, b) => a.first - b.first).map((r) => r.text)
}
