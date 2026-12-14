/** Letras y números de un texto: la búsqueda de la API exige al menos 2. */
export function alnumCount(text: string): number {
  return (text.match(/[\p{L}\p{N}]/gu) ?? []).length
}

/** Década de una temporada por su año de inicio: 2015-16 → 2010. */
export function decadeOf(season: number): number {
  return Math.floor((season - 1) / 10) * 10
}

type Value = number | string | boolean | null | undefined

const isEmpty = (v: Value) => v === null || v === undefined || v === ''

/** Comparación para ordenar una tabla: los nulos siempre al final, sea cual sea el sentido. */
export function compareValues(a: Value, b: Value, dir: 'asc' | 'desc'): number {
  if (isEmpty(a)) return isEmpty(b) ? 0 : 1
  if (isEmpty(b)) return -1
  const order = typeof a === 'string' && typeof b === 'string'
    ? a.localeCompare(b, 'es', { sensitivity: 'base' })
    : Number(a) - Number(b)
  return dir === 'asc' ? order : -order
}

export function isEmptyValue(v: Value): boolean {
  return isEmpty(v)
}
