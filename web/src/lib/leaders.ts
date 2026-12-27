import type { Stat } from '../api/types.gen'
import { int, num, toPercent } from './format'
import { isStat, STATS } from './labels'
import { parseOffset } from './routes'

export interface LeadersQuery {
  stat: Stat
  per: 'game' | 'total'
  type: 'regular' | 'playoffs'
  offset: number
}

/** Filtros de la dirección (?stat=ast&per=total&tipo=playoffs&desde=50), con valores por defecto si no son válidos. */
export function readLeadersQuery(params: URLSearchParams): LeadersQuery {
  const raw = params.get('stat')
  const stat: Stat = isStat(raw) ? raw : 'pts'
  return {
    stat,
    // promedio o total solo tiene sentido en las de conteo: las avanzadas ya son una tasa o un acumulado
    per: STATS[stat].kind === 'count' && params.get('per') === 'total' ? 'total' : 'game',
    type: params.get('tipo') === 'playoffs' ? 'playoffs' : 'regular',
    offset: parseOffset(params.get('desde')),
  }
}

export function leadersQueryString(q: LeadersQuery): string {
  const params = new URLSearchParams({ stat: q.stat })
  if (STATS[q.stat].kind === 'count' && q.per === 'total') params.set('per', 'total')
  if (q.type === 'playoffs') params.set('tipo', 'playoffs')
  if (q.offset > 0) params.set('desde', String(q.offset))
  return `?${params}`
}

/** Valor de un líder: promedios con 1 decimal, totales enteros, avanzadas con sus decimales (WS/48: 3) o en % (TS%). */
export function leaderValue(value: number, stat: Stat, per: LeadersQuery['per']): string {
  const info = STATS[stat]
  if (info.kind === 'count') return per === 'total' ? int(value) : num(value, 1)
  return info.percent ? `${num(toPercent(value), info.digits)}\u00a0%` : num(value, info.digits)
}
