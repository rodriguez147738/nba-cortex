// El chat (F5): cómo se va formando cada respuesta con los eventos de la API, qué se le manda de la conversación y cómo se
// cuenta, en español y con su enlace, cada consulta que hace el agente.
import { ApiError } from '../api/client'
import type { ChatEvent, ChatMessage } from '../api/types.gen'
import { isAwardCode, isSelectionKind, SELECTION_NAMES } from './awards'
import { day, isIsoDay, seasonLabel } from './format'
import { HISTORY_STATS, hasStat, type Phase, type Scope } from './history'
import { awardLabel, isStat, STATS } from './labels'
import { leadersQueryString } from './leaders'
import { isGameId, isPlayerId, isTeamAbbr, parseSeason, to } from './routes'

// Los topes de la API (src/api/schemas.py; tests/test_agent.py comprueba que coinciden)
export const MAX_QUESTION = 2000
export const MAX_ANSWER = 12_000
export const MAX_CHAT = 40_000
export const MAX_MESSAGES = 20

/** Una consulta del agente, o lo que cuenta mientras busca (`note`). Con `href`, la página de la web con esos datos. */
export interface Step {
  id: string
  label: string
  href: string | null
  /** De las consultas de un jugador: la etiqueta dice «del jugador» hasta saber su nombre (`withName`) */
  playerId?: string
  state: 'running' | 'ok' | 'failed' | 'note'
}

/** Una pregunta y su respuesta. */
export interface Turn {
  question: string
  steps: Step[]
  /** Markdown */
  text: string
  status: 'running' | 'done' | 'stopped' | 'failed'
  error: Failure | null
}

export interface Failure {
  message: string
  /** Si tiene sentido volver a preguntar lo mismo */
  canRetry: boolean
}

export const newTurn = (question: string): Turn => ({ question, steps: [], text: '', status: 'running', error: null })

export function applyEvent(turn: Turn, event: ChatEvent): Turn {
  switch (event.type) {
    case 'text':
      return { ...turn, text: turn.text + event.delta }
    case 'tool_call': {
      // lo escrito antes de una consulta no es la respuesta: es lo que cuenta mientras busca
      const note = turn.text.trim()
      const notes: Step[] = note ? [{ id: '', label: note, href: null, state: 'note' }] : []
      return { ...turn, text: '',
        steps: [...turn.steps, ...notes, { id: event.id, ...describe(event.name, event.arguments), state: 'running' }] }
    }
    case 'tool_result':
      return { ...turn, steps: turn.steps.map((s) => (
        s.id === event.id && s.state === 'running' ? { ...s, state: event.ok ? 'ok' : 'failed' } : s)) }
    case 'done':
      return { ...turn, status: 'done' }
    case 'error':
      return fail(turn, { message: event.message, canRetry: event.code === 'busy' })
    default:
      return turn // un evento que esta versión de la web no conoce
  }
}

export const fail = (turn: Turn, error: Failure): Turn => ({ ...turn, status: 'failed', error })

export const CUT: Failure = { message: 'Se ha cortado la conexión antes de acabar la respuesta.', canRetry: true }

/** Lo que se cuenta de un fallo de la petición; los que se arreglan esperando o repitiendo se pueden reintentar. */
export function readFailure(error: unknown, now: Date = new Date()): Failure {
  if (!(error instanceof ApiError)) return CUT
  if (error.status === 429 && error.retryAfter !== null) {
    return { message: `Has hecho muchas preguntas seguidas. Puedes volver a preguntar ${waitUntil(error.retryAfter, now)}.`,
      canRetry: true }
  }
  return { message: error.message, canRetry: [0, 429, 500].includes(error.status) }
}

/** "a las 15:43" o "mañana a las 9:05": la espera nunca pasa de un día. Redondea hacia arriba, para no quedarse corta. */
function waitUntil(seconds: number, now: Date): string {
  const end = new Date(Math.ceil((now.getTime() + seconds * 1000) / 60_000) * 60_000)
  const time = `a las ${end.getHours()}:${String(end.getMinutes()).padStart(2, '0')}`
  return end.getDate() === now.getDate() ? time : `mañana ${time}`
}

/**
 * La conversación que se manda con una pregunta: lo último que quepa en los topes, sin partir ninguna pareja de pregunta y
 * respuesta. Las preguntas que se quedaron sin respuesta no van.
 */
export function toMessages(turns: Turn[], question: string): ChatMessage[] {
  let messages: ChatMessage[] = [{ role: 'user', content: question }]
  let size = question.length
  for (const turn of [...turns].reverse()) {
    if (!turn.text.trim()) continue
    // por letras enteras: cortar un emoji por la mitad daría un texto que la API no admite
    const answer = [...turn.text].slice(0, MAX_ANSWER).join('')
    size += turn.question.length + answer.length
    if (size > MAX_CHAT || messages.length + 2 > MAX_MESSAGES) break
    messages = [{ role: 'user', content: turn.question }, { role: 'assistant', content: answer }, ...messages]
  }
  return messages
}

// --- las consultas del agente ------------------------------------------------------------------------------------------

type Args = Record<string, unknown>
type Description = Pick<Step, 'label' | 'href' | 'playerId'>

// Los argumentos los escribe el modelo: solo se usan si son válidos, y si no, se cuenta la consulta sin ese detalle
const text = (x: unknown): string => (typeof x === 'string' ? x : '')
const season = (x: unknown): number | null => parseSeason(String(x))
const phase = (x: unknown): Phase => (x === 'playoffs' ? 'playoffs' : 'regular')
const inPlayoffs = (a: Args): string => (phase(a.season_type) === 'playoffs' ? ' en playoffs' : '')
const of = (year: number | null): string => (year === null ? '' : ` de ${seasonLabel(year)}`)
const plain = (label: string): Description => ({ label, href: null })

const OF_PLAYER = 'del jugador'
const player = (label: string, a: Args): Description => {
  const id = text(a.player_id)
  return isPlayerId(id) ? { label, href: to.player(id), playerId: id } : plain(label)
}
export const withName = (label: string, name: string): string => label.replace(OF_PLAYER, `de ${name}`)

const bySeason = (label: string, a: Args, href: (year: number) => string): Description => {
  const year = season(a.season)
  return { label: label + of(year), href: year === null ? null : href(year) }
}

const awardName = (x: unknown): string => {
  const code = text(x)
  return isAwardCode(code) ? awardLabel(code) : isSelectionKind(code) ? SELECTION_NAMES[code] : ''
}

const franchise = (label: string, a: Args, view?: 'premios'): Description => {
  const abbr = text(a.team_abbr).toUpperCase()
  const award = awardName(a.award)
  return isTeamAbbr(abbr)
    ? { label: `${label} de ${abbr}${award ? `: ${award}` : ''}`, href: to.franchise(abbr, { view }) }
    : plain(`${label} de un equipo`)
}

function records(label: string, scope: Scope, a: Args): Description {
  const stat = text(a.stat)
  if (!hasStat(scope, stat)) return plain(label)
  const [name, type] = [HISTORY_STATS[stat], phase(a.season_type)]
  const abbr = text(a.team_abbr).toUpperCase()
  return scope === 'career' && isTeamAbbr(abbr)
    ? { label: `${label} de ${abbr}${inPlayoffs(a)}: ${name}`, href: to.franchise(abbr, { view: 'lideres', phase: type, stat }) }
    : { label: `${label}${inPlayoffs(a)}: ${name}`, href: to.history(type, { scope, stat }) }
}

/** Una por herramienta del servidor MCP (src/mcp_server/server.py; tests/test_agent.py comprueba que no falta ninguna). */
const TOOLS: Record<string, (a: Args) => Description> = {
  search_player: (a) => (text(a.name)
    ? { label: `Buscar a «${text(a.name)}»`, href: to.search(text(a.name)) } : plain('Buscar a un jugador')),
  player_profile: (a) => player(`Ficha y palmarés ${OF_PLAYER}`, a),
  player_career: (a) => player(`Carrera ${OF_PLAYER}${inPlayoffs(a)}`, a),
  player_season_stats: (a) => player(`Estadísticas ${OF_PLAYER}${inPlayoffs(a)}${of(season(a.season))}`, a),
  games_on_date: (a) => (isIsoDay(text(a.date))
    ? { label: `Partidos del ${day(text(a.date))}`, href: to.day(text(a.date)) } : plain('Partidos de un día')),
  game_box_score: (a) => ({ label: 'Estadísticas de un partido',
    href: isGameId(text(a.game_id)) ? to.game(text(a.game_id)) : null }),
  champions: () => ({ label: 'Campeones de cada temporada', href: to.awards('campeones') }),
  season_standings: (a) => bySeason('Clasificación', a, to.season),
  team_season: (a) => {
    const [abbr, year] = [text(a.team_abbr).toUpperCase(), season(a.season)]
    return isTeamAbbr(abbr) && year !== null ? { label: `Temporada${of(year)} de ${abbr}`, href: to.team(abbr, year) }
      : plain('Temporada de un equipo')
  },
  season_leaders: (a) => {
    const [stat, type] = [text(a.stat), phase(a.season_type)]
    // promedio o total, solo en las de conteo: las avanzadas no cambian
    const per = isStat(stat) && STATS[stat].kind === 'count' && a.per === 'total' ? 'total' : 'game'
    const name = isStat(stat) ? `: ${STATS[stat].label}${per === 'total' ? ' (total)' : ''}` : ''
    const query = isStat(stat) ? leadersQueryString({ stat, type, per, offset: 0 }) : ''
    const found = bySeason(`Líderes${inPlayoffs(a)}`, a, (year) => to.leaders(year, query))
    return { ...found, label: found.label + name }
  },
  career_leaders: (a) => records('Récords de carrera', 'career', a),
  season_records: (a) => records('Récords de una temporada', 'season', a),
  game_records: (a) => records('Récords de un partido', 'game', a),
  franchises: () => ({ label: 'Historia de todos los equipos', href: to.franchises() }),
  franchise_history: (a) => franchise('Historia', a),
  franchise_awards: (a) => franchise('Premios', a, 'premios'),
  playoff_bracket: (a) => bySeason('Playoffs', a, to.playoffs),
  playoff_series: (a) => {
    const [, year, teams] = /^(\d{4})-\w+-(\w+-\w+)$/.exec(text(a.series_id)) ?? []
    return year ? { label: `Serie ${teams}${of(season(year))}`, href: to.series(Number(year), text(a.series_id)) }
      : plain('Una serie de playoffs')
  },
  playoff_odds: (a) => {
    const from = isGameId(text(a.from_game)) ? text(a.from_game) : undefined
    const found = bySeason('Simulador: playoffs', a, (year) => to.playoffs(year, from))
    return { ...found, label: found.label + (from ? ', desde un partido' : '') }
  },
  award_winners: (a) => {
    const [award, year] = [text(a.award), season(a.season)]
    if (isAwardCode(award)) return { label: awardLabel(award) + of(year), href: to.awards(award) }
    // los de una temporada están en su página
    return year === null ? { label: 'Premios', href: to.awards() } : { label: `Premios${of(year)}`, href: to.season(year) }
  },
  season_selections: (a) => {
    const [kind, year] = [text(a.kind), season(a.season)]
    return isSelectionKind(kind) ? { label: SELECTION_NAMES[kind] + of(year), href: to.awards(kind, year ?? undefined) }
      : plain('Quintetos y All-Star')
  },
  draft: (a) => {
    const year = season(a.year)
    const round = Number.isInteger(a.round_number) ? `, ronda ${a.round_number}` : ''
    return year === null ? plain('Draft') : { label: `Draft de ${year}${round}`, href: to.draft(year) }
  },
  search_notes: (a) => plain(text(a.topic) ? `Glosario: ${text(a.topic)}` : 'Glosario'),
}

/** Cómo se cuenta una consulta. De una herramienta nueva, que se están consultando los datos. */
export function describe(name: string, args: Args): Description {
  return Object.hasOwn(TOOLS, name) ? TOOLS[name](args) : plain('Consulta de los datos')
}
