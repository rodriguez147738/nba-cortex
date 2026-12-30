// Campeones y premios (página /premios y la de cada temporada): qué lista se ve y cómo se agrupan los ganadores.
import type { AwardWinner, SeasonSelections } from '../api/types.gen'

/** Los premios de /award-winners: la lista cerrada del contrato (types.gen.ts). */
export type AwardCode = AwardWinner['award']

/**
 * Cabeceras cortas para la tabla de todos los premios (el nombre completo va en el título). Al ser un Record del tipo
 * generado, un premio nuevo en la API no compila hasta tener aquí su cabecera.
 */
export const AWARD_SHORT: Record<AwardCode, string> = {
  mvp: 'MVP', finals_mvp: 'MVP Finales', dpoy: 'DPOY', roy: 'ROY', smoy: 'Sexto hombre', mip: 'Más mejorado',
  clutch_poy: 'Clutch',
}

/** Los premios en el orden de la API dentro de cada temporada (el de AWARD_SHORT). */
export const AWARD_CODES = Object.keys(AWARD_SHORT) as AwardCode[]

/** La NBA entrega el premio al mejor novato desde 1952-53; los de 1948 a 1952 son los que recoge Basketball-Reference. */
export const ROY_OFFICIAL_SINCE = 1953
export const ROY_NOTE = 'La NBA entrega el ROY desde 1952-53: los de antes son los que recoge '
  + 'Basketball-Reference.'

/** El único elegido para un All-Star sin jugar esa temporada: ya retirado, cuenta para el último equipo que tuvo. */
export const RETIRED_ALL_STAR = { season: 1992, player_id: 'johnsma02' }
export const RETIRED_ALL_STAR_NOTE = 'Magic Johnson fue al All-Star de 1992 ya retirado, sin jugar esa temporada: cuenta para '
  + 'los Lakers, su último equipo.'

/** Las listas de /selections, que se ven temporada a temporada: los quintetos y el All-Star. */
export type SelectionKind = SeasonSelections['kind']

/** Sus nombres, en el orden del selector. Como AWARD_SHORT, una lista nueva en la API no compila hasta tenerlo aquí. */
export const SELECTION_NAMES: Record<SelectionKind, string> = {
  all_nba: 'All-NBA', all_defense: 'All-Defensive', all_rookie: 'All-Rookie', all_star: 'All-Star',
}
export const SELECTION_KINDS = Object.keys(SELECTION_NAMES) as SelectionKind[]

/**
 * `todos`: una fila por temporada con su campeón y sus premios; `campeones`: las finales; un solo premio; o los
 * quintetos o el All-Star de una temporada.
 */
export type AwardsView = 'todos' | 'campeones' | AwardCode | SelectionKind

export const isAwardCode = (code: string | null): code is AwardCode =>
  code !== null && Object.hasOwn(AWARD_SHORT, code)
export const isSelectionKind = (code: string | null): code is SelectionKind =>
  code !== null && Object.hasOwn(SELECTION_NAMES, code)

/** Lista de `?ver=`; cualquier otro valor (o ninguno), todos. */
export function readAwardsView(param: string | null): AwardsView {
  return param === 'campeones' || isAwardCode(param) || isSelectionKind(param) ? param : 'todos'
}

/** Ganadores por temporada y premio. Con empate (mejor novato de 2000) hay dos en el mismo premio. */
export function winnersBySeason(items: AwardWinner[]): Map<number, Map<AwardCode, AwardWinner[]>> {
  const out = new Map<number, Map<AwardCode, AwardWinner[]>>()
  for (const w of items) {
    const season = out.get(w.season) ?? new Map<AwardCode, AwardWinner[]>()
    season.set(w.award, [...(season.get(w.award) ?? []), w])
    out.set(w.season, season)
  }
  return out
}
