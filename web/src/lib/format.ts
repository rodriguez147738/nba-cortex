// Formato de números y fechas en español. Un dato que no existe (null: robos antes de 1974, triples antes de 1980…)
// se muestra como una raya, nunca como 0.
export const DASH = '—'

type Maybe = number | null | undefined

const isNumber = (x: Maybe): x is number => typeof x === 'number' && Number.isFinite(x)

const decimals = new Map<number, Intl.NumberFormat>()
function formatter(digits: number): Intl.NumberFormat {
  let f = decimals.get(digits)
  if (!f) {
    // sin signo en el cero: ni -0 (WS de una carrera cuyas décimas se anulan) ni lo que redondea a cero (-0,04 → 0,0)
    f = new Intl.NumberFormat('es-ES', { minimumFractionDigits: digits, maximumFractionDigits: digits,
      signDisplay: 'negative' })
    decimals.set(digits, f)
  }
  return f
}

/** Número con decimales fijos (34,2). */
export function num(x: Maybe, digits = 1): string {
  return isNumber(x) ? formatter(digits).format(x) : DASH
}

/** Entero con separador de miles cuando hace falta (19.596). */
export function int(x: Maybe): string {
  return num(x, 0)
}

/**
 * Votos de una votación: enteros (131) o, si se repartieron, con su decimal (Magic Johnson, MVP de 1989: 42,5). Nunca
 * se redondean. En Gold no hay ninguno con más de un decimal.
 */
export function votes(x: Maybe): string {
  return isNumber(x) && !Number.isInteger(x) ? num(x, 1) : int(x)
}

/** De 0-1 a 0-100 sin el error de la coma flotante: 0,5175 * 100 da 51,74999… y se redondearía a 51,7 en vez de a 51,8. */
export const toPercent = (x: number) => Number((x * 100).toPrecision(12))

/** Porcentaje de 0-1 a 0-100 con un decimal, sin el signo (45,3): la cabecera de la columna ya dice que es un %. */
export function pct(x: Maybe): string {
  return isNumber(x) ? num(toPercent(x), 1) : DASH
}

const ALMOST_NEVER = '<0,1\u00a0%'
const ALMOST_SURE = '>99,9\u00a0%'

/**
 * Probabilidad de 0-1 con su signo (57,3 %). 0 y 1, sin decimales (0 %, 100 %: en ninguna o en todas las
 * simulaciones); lo que no llega a una décima de nada o del todo no se redondea hasta ahí (<0,1 %, >99,9 %). Con
 * `open`, algo aún por decidir (una serie antes de un partido): ni el 0 ni el 1 de un Montecarlo son seguros.
 */
export function prob(x: Maybe, open = false): string {
  if (!isNumber(x)) return DASH
  if (x < 0.0005 && (x > 0 || open)) return ALMOST_NEVER
  if (x >= 0.9995 && (x < 1 || open)) return ALMOST_SURE
  return `${num(toPercent(x), x === 0 || x === 1 ? 0 : 1)}\u00a0%`
}

/** Con signo: +10,7 / −3,2 (diferencial, SRS, +/-). */
export function signed(x: Maybe, digits = 1): string {
  if (!isNumber(x)) return DASH
  const text = num(Math.abs(x), digits)
  if (x > 0) return `+${text}`
  return x < 0 ? `−${text}` : text
}

/** Minutos de un partido como mm:ss (34:12). */
export function clock(minutes: Maybe): string {
  if (!isNumber(minutes)) return DASH
  const seconds = Math.round(minutes * 60)
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

/** Temporada por su año de cierre: 2016 → "2015-16", 2000 → "1999-00". */
export function seasonLabel(season: number): string {
  return `${season - 1}-${String(season % 100).padStart(2, '0')}`
}

/** Balance victorias-derrotas: 73-9. */
export function record(w: Maybe, l: Maybe): string {
  return isNumber(w) && isNumber(l) ? `${w}-${l}` : DASH
}

/** Puesto ordinal: 1.º */
export function ordinal(n: Maybe): string {
  return isNumber(n) ? `${n}.º` : DASH
}

// Las fechas de la API son días (AAAA-MM-DD), sin hora: se formatean en UTC para que la zona horaria no las mueva.
const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/

export function isIsoDay(text: string): boolean {
  const m = ISO_DAY.exec(text)
  if (!m) return false
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])))
  return d.getUTCFullYear() === Number(m[1]) && d.getUTCMonth() === Number(m[2]) - 1 && d.getUTCDate() === Number(m[3])
}

function parseDay(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d))
}

const shortDate = new Intl.DateTimeFormat('es-ES', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const longDate = new Intl.DateTimeFormat('es-ES', {
  weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
})

/** 14 nov 2007 */
export function day(iso: string | null | undefined): string {
  return iso ? shortDate.format(parseDay(iso)) : DASH
}

/** Miércoles, 14 de noviembre de 2007 */
export function longDay(iso: string): string {
  const text = longDate.format(parseDay(iso))
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Hoy en la zona horaria del navegador, como AAAA-MM-DD. */
export function today(now: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/** 74 pulgadas → "6-2 (1,88 m)" */
export function height(inches: Maybe): string {
  if (!isNumber(inches)) return DASH
  return `${Math.floor(inches / 12)}-${inches % 12} (${num(inches * 0.0254, 2)} m)`
}

/** 200 libras → "200 lb (91 kg)" */
export function weight(pounds: Maybe): string {
  return isNumber(pounds) ? `${pounds} lb (${int(pounds * 0.45359237)} kg)` : DASH
}

/** Edad en años cumplidos en una fecha (AAAA-MM-DD). */
export function ageOn(birth: string, on: string): number {
  const [by, bm, bd] = birth.split('-').map(Number)
  const [y, m, d] = on.split('-').map(Number)
  return y - by - (m < bm || (m === bm && d < bd) ? 1 : 0)
}
