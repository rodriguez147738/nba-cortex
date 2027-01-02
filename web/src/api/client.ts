// Cliente de la API de NBA Cortex (contrato: docs/contratos_api.md; tipos: types.gen.ts, generados desde la API).
import type { SelectionKind } from '../lib/awards'
import type { HistoryStat, Phase, Scope } from '../lib/history'
import type { ErrorMessage, Stat } from './types.gen'

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? '/api/v1'

/** Error de la API con su código HTTP (0 = sin conexión) y un mensaje para mostrar. */
export class ApiError extends Error {
  readonly status: number
  /** Segundos que hay que esperar para volver a pedirlo (429, el tope de preguntas del chat) */
  readonly retryAfter: number | null

  constructor(status: number, message: string, retryAfter: number | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfter = retryAfter
  }
}

type Params = Record<string, string | number | null | undefined>

/** Ruta de la API con su query string (omite los parámetros vacíos). */
export function apiPath(path: string, params: Params = {}): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') query.set(key, String(value))
  }
  const qs = query.toString()
  return qs ? `${path}?${qs}` : path
}

const NO_CONNECTION = 'No se puede conectar con la API. ¿Está arrancada? (uvicorn src.api.main:app)'

// Con la API parada, el proxy de Vite (o cualquier pasarela delante de la API) responde 502/503/504 sin JSON.
const GATEWAY_ERRORS = new Set([502, 503, 504])

/** La respuesta, si es correcta; si no, un ApiError. */
export async function apiFetch(path: string, init: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(API_BASE + path, init)
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new ApiError(0, NO_CONNECTION)
  }
  if (response.ok) return response
  const body: unknown = await response.json().catch(() => null)
  if (body === null && GATEWAY_ERRORS.has(response.status)) throw new ApiError(0, NO_CONNECTION)
  throw new ApiError(response.status, errorMessage(response.status, body),
    Number(response.headers.get('Retry-After')) || null)
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await apiFetch(path, { signal, headers: { Accept: 'application/json' } })).json() as Promise<T>
}

/** Error 422 de FastAPI: la lista de errores de validación (solo se usa `msg`). */
interface ValidationErrorBody {
  detail: { loc: (string | number)[]; msg: string; type: string }[]
}

/** 404: `{"detail": "..."}`; 422: la lista de errores de validación de FastAPI. */
function errorMessage(status: number, body: unknown): string {
  if (body !== null && typeof body === 'object' && 'detail' in body) {
    const detail = (body as ErrorMessage | ValidationErrorBody).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail) && detail.length > 0) return detail.map((e) => e.msg).join('. ')
  }
  if (status >= 500) return 'Error del servidor. Inténtalo de nuevo en un momento.'
  return `Error ${status}`
}

const id = encodeURIComponent

export interface LeadersQuery {
  stat: Stat
  per?: 'game' | 'total'
  season_type?: 'regular' | 'playoffs'
  limit?: number
  offset?: number
}

const HISTORY_PATHS: Record<Scope, string> = {
  career: 'career-leaders', season: 'season-highs', game: 'game-highs',
}

/** Rutas de la API que usa la web. */
export const endpoints = {
  seasons: () => apiPath('/seasons', { limit: 500 }),
  season: (season: number) => `/seasons/${season}`,
  games: (date: string) => apiPath('/games', { date, limit: 500 }),
  adjacentDays: (date: string) => apiPath('/games/adjacent-days', { date }),
  game: (gameId: string) => `/games/${id(gameId)}`,
  players: (q: string, limit = 50, offset = 0) => apiPath('/players', { q, limit, offset }),
  player: (playerId: string) => `/players/${id(playerId)}`,
  team: (teamAbbr: string, season: number) => `/teams/${id(teamAbbr)}/${season}`,
  franchises: () => '/franchises',
  franchise: (teamAbbr: string) => `/franchises/${id(teamAbbr)}`,
  // los cinco primeros de la franquicia en cada estadística y la lista de una
  franchiseSummary: (teamAbbr: string, phase: Phase) => `/franchises/${id(teamAbbr)}/leaders/${phase}`,
  franchiseLeaders: (teamAbbr: string, phase: Phase, stat: HistoryStat, limit: number, offset: number) =>
    apiPath(`/franchises/${id(teamAbbr)}/leaders/${phase}/${stat}`, { limit, offset }),
  playoffs: (season: number) => `/playoffs/${season}`,
  seriesPlayers: (seriesId: string) => `/playoffs/series/${id(seriesId)}/players`,
  // sin `fromGame`, desde el inicio de los playoffs
  playoffOdds: (season: number, fromGame?: string | null) =>
    apiPath(`/playoffs/${season}/odds`, { from_game: fromGame }),
  seriesOdds: (seriesId: string) => `/playoffs/series/${id(seriesId)}/odds`,
  leaders: (season: number, query: LeadersQuery) => apiPath(`/leaders/${season}`, { ...query }),
  // históricos: los cinco primeros de cada estadística y la lista de una
  historySummary: (scope: Scope, phase: Phase) => `/${HISTORY_PATHS[scope]}/${phase}`,
  history: (scope: Scope, phase: Phase, stat: HistoryStat, limit: number, offset: number) =>
    apiPath(`/${HISTORY_PATHS[scope]}/${phase}/${stat}`, { limit, offset }),
  draft: (season: number) => `/draft/${season}`,
  // todos de una vez (345 al acabar 2025-26, siete más por temporada): los comparten la página de premios y la de
  // cada temporada
  awardWinners: () => apiPath('/award-winners', { limit: 500 }),
  // sin temporada, la última con datos
  selections: (kind: SelectionKind, season?: number | null) => apiPath(`/selections/${kind}`, { season }),
}
