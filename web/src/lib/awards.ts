// Campeones y premios (página /premios y la de cada temporada): qué lista se ve y cómo se agrupan los ganadores.
import type { AwardWinner } from '../api/types.gen'

/** Los premios de /award-winners: la lista cerrada del contrato (types.gen.ts). */
export type AwardCode = AwardWinner['award']

/**
 * Cabeceras cortas para la tabla de todos los premios (el nombre completo va en el título). Al ser un Record del tipo
 * generado, un premio nuevo en la API no compila hasta tener aquí su cabecera.
 */
export const AWARD_SHORT: Record<AwardCode, string> = {
  mvp: 'MVP', finals_mvp: 'MVP Finales', dpoy: 'Defensor', roy: 'Novato', smoy: 'Sexto hombre', mip: 'Más mejorado',
  clutch_poy: 'Clutch',
}

/** Los premios en el orden de la API dentro de cada temporada (el de AWARD_SHORT). */
export const AWARD_CODES = Object.keys(AWARD_SHORT) as AwardCode[]

/** La NBA entrega el premio al mejor novato desde 1952-53; los de 1948 a 1952 son los que recoge Basketball-Reference. */
export const ROY_OFFICIAL_SINCE = 1953
export const ROY_NOTE = 'La NBA entrega el premio al mejor novato desde 1952-53: los de antes son los que recoge '
  + 'Basketball-Reference.'

/** `todos`: una fila por temporada con su campeón y sus premios; `campeones`: las finales; o un solo premio. */
export type AwardsView = 'todos' | 'campeones' | AwardCode

export const isAwardCode = (code: string | null): code is AwardCode =>
  code !== null && Object.hasOwn(AWARD_SHORT, code)

/** Lista de `?ver=`; cualquier otro valor (o ninguno), todos. */
export function readAwardsView(param: string | null): AwardsView {
  return param === 'campeones' || isAwardCode(param) ? param : 'todos'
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
