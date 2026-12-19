import type { OddsCutoff, OddsRound, Series, SeriesGame } from '../api/types.gen'
import { winnerSide } from './games'
import { roundLabel } from './labels'

export interface Round {
  num: number
  name: string
  series: Series[]
}

/** Series agrupadas por ronda, de la primera a la final (la liguilla de 1954 es la ronda 1). */
export function rounds(series: Series[]): Round[] {
  const byRound = new Map<number, Series[]>()
  for (const s of series) byRound.set(s.round_num, [...(byRound.get(s.round_num) ?? []), s])
  return [...byRound].sort(([a], [b]) => a - b).map(([num, items]) => ({
    num,
    name: [...new Set(items.map((s) => roundLabel(s.round_name)))].join(' / '),
    series: items,
  }))
}

/**
 * Ordena cada ronda como un cuadro: de la final hacia atrás, debajo de cada serie quedan las dos de la ronda anterior
 * de las que salieron sus equipos (primero la del ganador). Así cada serie queda a la altura de las que la alimentan.
 * Lo que no encaja en el árbol (la liguilla de 1954, exenciones de los años 50) va al final de su ronda.
 */
export function bracketOrder(list: Round[]): Round[] {
  const ordered = [...list]
  for (let r = list.length - 2; r >= 0; r--) {
    const pool = [...list[r].series]
    const placed: Series[] = []
    for (const next of ordered[r + 1].series) {
      for (const team of [next.winner_abbr, next.loser_abbr]) {
        const i = pool.findIndex((s) => s.winner_abbr === team)
        if (i >= 0) placed.push(...pool.splice(i, 1))
      }
    }
    ordered[r] = { ...list[r], series: [...placed, ...pool] }
  }
  return ordered
}

/**
 * Días desde los que se puede simular, sin el primero: sin nada jugado antes, es lo mismo que simular desde el inicio
 * de los playoffs.
 */
export function laterCutoffs(cutoffs: OddsCutoff[]): OddsCutoff[] {
  return cutoffs.slice(1)
}

/**
 * Opción del selector «Simular desde» que corresponde a lo que se ve: '' (el inicio) sin `?desde=` o desde el primer
 * día (es lo mismo); el primer partido del día simulado, aunque `?desde=` sea otro partido de ese día (`cutoffDate`,
 * el de la respuesta); y si no se sabe (cargando, o un partido sin simulación), el propio `?desde=`.
 */
export function cutoffOption(cutoffs: OddsCutoff[], fromGame: string | null, cutoffDate: string | null): string {
  if (fromGame === null) return ''
  const i = cutoffs.findIndex((c) => c.game_id === fromGame || c.game_date === cutoffDate)
  if (i < 0) return fromGame
  return i === 0 ? '' : cutoffs[i].game_id
}

/** Cabecera de la probabilidad de superar una ronda del simulador (la liguilla de 1954, pasar de ella); la Final es el título. */
export function oddsHeader(round: OddsRound): { label: string; title: string } {
  if (round.depth_from_finals === 0) return { label: 'Título', title: 'Probabilidad de ganar el título' }
  const name = roundLabel(round.round_name)
  return { label: name, title: `Probabilidad de superar la ronda: ${name.toLowerCase()}` }
}

export type SeriesRow = SeriesGame & { number: number; winner: string | null; standing: string }

/** Partidos de una serie con su marcador tras cada uno, contado desde el ganador de la serie ("CLE 1-3"). */
export function seriesRows(s: Series): SeriesRow[] {
  const wins = new Map([[s.winner_abbr, 0], [s.loser_abbr, 0]])
  return s.games.map((g, i) => {
    const side = winnerSide(g)
    const winner = side === null ? null : g[side].team_abbr
    if (winner !== null && wins.has(winner)) wins.set(winner, (wins.get(winner) ?? 0) + 1)
    return {
      ...g,
      number: g.series_game_number ?? i + 1,
      winner,
      standing: `${s.winner_abbr} ${wins.get(s.winner_abbr)}-${wins.get(s.loser_abbr)}`,
    }
  })
}
