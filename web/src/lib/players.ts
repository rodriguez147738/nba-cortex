import type { PlayerDetail, PlayerSeason } from '../api/types.gen'
import { AWARD_CODES, isAwardCode } from './awards'
import { awardLabel, SELECTION_CODES, selectionLabel } from './labels'

/**
 * "2009 · 1.ª ronda · n.º 7"; sin año ni ronda, no fue drafteado (la API nunca devuelve los centinelas de Gold). Hay
 * drafteados de 1949 con año pero sin ronda conocida.
 */
export function draftText(p: Pick<PlayerDetail, 'draft_year' | 'draft_round' | 'draft_number'>): string {
  if (p.draft_round === null) return p.draft_year === null ? 'No drafteado' : `${p.draft_year} · ronda desconocida`
  return [p.draft_year, `${p.draft_round}.ª ronda`, p.draft_number !== null ? `n.º ${p.draft_number}` : null]
    .filter((x) => x !== null).join(' · ')
}

/** Fila TOT de un traspasado: la temporada completa, suma de sus equipos. No es un equipo. */
export const isTradedTotal = (s: PlayerSeason) => s.team_abbr === 'TOT'

/** Fila de uno de los equipos de un traspasado (va debajo de su TOT). */
export const isTradedPart = (s: PlayerSeason) => !s.is_season_total

export interface Honour {
  label: string
  seasons: number[]
}

/**
 * Palmarés: premios ganados (con el MVP de las Finales), All-Star y quintetos ideales, cada uno con sus temporadas.
 * Los premios, en el orden de /premios (MVP, MVP de las Finales, mejor defensor…). Cada quinteto va con su número
 * (primer y segundo quinteto defensivo, por separado) y en orden: el de la NBA antes que el defensivo, el primero
 * antes que el segundo.
 */
export function honours(
  p: Pick<PlayerDetail, 'awards' | 'finals_mvp_seasons' | 'all_star_seasons' | 'all_league'>,
): Honour[] {
  const group = <T>(items: T[], key: (x: T) => string, season: (x: T) => number) => {
    const out = new Map<string, number[]>()
    for (const x of items) out.set(key(x), [...(out.get(key(x)) ?? []), season(x)])
    return out
  }
  const won = group(p.awards.filter((a) => a.winner), (a) => a.award, (a) => a.season)
  if (p.finals_mvp_seasons.length > 0) won.set('finals_mvp', p.finals_mvp_seasons)
  // los premios y los quintetos que no se conocen, al final
  const awardRank = (code: string) => (isAwardCode(code) ? AWARD_CODES.indexOf(code) : AWARD_CODES.length)
  const awards = [...won].sort(([a], [b]) => awardRank(a) - awardRank(b))
  const rank = (type: string) => (SELECTION_CODES.includes(type) ? SELECTION_CODES.indexOf(type) : SELECTION_CODES.length)
  const sorted = [...p.all_league].sort((a, b) => rank(a.selection_type) - rank(b.selection_type)
    || (a.team_number ?? 99) - (b.team_number ?? 99) || a.season - b.season)
  const picks = group(sorted, (s) => selectionLabel(s.selection_type, s.team_number), (s) => s.season)
  return [
    ...awards.map(([award, seasons]) => ({ label: awardLabel(award), seasons })),
    ...(p.all_star_seasons.length > 0 ? [{ label: 'All-Star', seasons: p.all_star_seasons }] : []),
    ...[...picks].map(([label, seasons]) => ({ label, seasons })),
  ]
}
