// Direcciones de las páginas de la web (en español). Un único sitio para construirlas.
import type { FranchiseQuery } from './franchises'
import { scopeParam, type HistoryQuery, type Phase } from './history'

const id = encodeURIComponent

export const to = {
  home: () => '/',
  season: (season: number) => `/temporada/${season}`,
  day: (date: string) => `/dia/${date}`,
  game: (gameId: string) => `/partido/${id(gameId)}`,
  player: (playerId: string) => `/jugador/${id(playerId)}`,
  team: (teamAbbr: string, season: number) => `/equipo/${id(teamAbbr)}/${season}`,
  /** Todos los equipos o la historia de uno, con cualquiera de sus abreviaturas: sus temporadas, sus líderes o sus premios. */
  franchises: () => '/equipos',
  franchise: (teamAbbr: string, { view = 'temporadas', phase, stat, offset = 0 }: Partial<FranchiseQuery> = {}) => {
    const query = new URLSearchParams({
      ...(view !== 'temporadas' && { ver: view }), ...(phase === 'playoffs' && { fase: phase }), ...(stat && { stat }),
      ...(offset > 0 && { desde: String(offset) }),
    })
    return `/equipos/${id(teamAbbr)}${query.size > 0 ? `?${query}` : ''}`
  },
  /** El cuadro, con las probabilidades desde el inicio o desde un partido */
  playoffs: (season: number, fromGame?: string) => `/playoffs/${season}${fromGame ? `?desde=${id(fromGame)}` : ''}`,
  series: (season: number, seriesId: string) => `/playoffs/${season}/${id(seriesId)}`,
  leaders: (season: number, query = '') => `/lideres/${season}${query}`,
  /** Históricos (de carrera, temporada o partido): la portada, los récords de una fase o la lista de una estadística. */
  history: (phase?: Phase, { scope, stat, offset = 0 }: Partial<HistoryQuery> = {}) => {
    const en = scopeParam(scope)
    const query = new URLSearchParams({
      ...(en && { en }), ...(stat && { stat }), ...(offset > 0 && { desde: String(offset) }),
    })
    return `/historicos${phase ? `/${phase}` : ''}${query.size > 0 ? `?${query}` : ''}`
  },
  chat: () => '/chat',
  search: (q: string) => `/buscar?${new URLSearchParams({ q })}`,
  /** El draft de ese año (el de junio de 2003 es el draft de 2003, al acabar la temporada 2002-03). */
  draft: (year: number) => `/draft/${year}`,
  /**
   * Campeones y premios: todos por temporada o una sola lista (`campeones`, `mvp`, `dpoy`…); las de quintetos y
   * All-Star (`all_nba`…), de una temporada o, sin ella, de la última.
   */
  awards: (view?: string, season?: number) => (view
    ? `/premios?${new URLSearchParams({ ver: view, ...(season !== undefined && { temporada: String(season) }) })}`
    : '/premios'),
}

/** Año de cierre de una temporada desde la URL; null si no es un año válido. */
export function parseSeason(text: string | undefined): number | null {
  if (!text || !/^\d{4}$/.test(text)) return null
  const season = Number(text)
  return season >= 1947 && season <= 2100 ? season : null
}

// Los mismos formatos que valida la API (src/api/routes): lo que no los cumple no se pide y da un 404 en español.
const GAME_ID = /^\d{10}$/
const PLAYER_ID = /^[a-z.'-]{1,12}\d{2}$/
const TEAM_ABBR = /^[A-Za-z]{2,4}$/
const MAX_OFFSET = 1_000_000

export const isGameId = (text: string): boolean => GAME_ID.test(text)
export const isPlayerId = (text: string): boolean => PLAYER_ID.test(text)
export const isTeamAbbr = (text: string): boolean => TEAM_ABBR.test(text)

/** Desplazamiento de una lista paginada (`?desde=`): un entero entre 0 y el máximo de la API; si no, 0. */
export function parseOffset(text: string | null): number {
  const offset = Number(text)
  return Number.isInteger(offset) && offset > 0 && offset <= MAX_OFFSET ? offset : 0
}
