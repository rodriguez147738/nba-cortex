import { Link } from 'react-router'

import { endpoints } from '../api/client'
import type { Page, Season } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { seasonLabel } from '../lib/format'
import { YearPicker } from './YearPicker'

/**
 * Enlaces a la temporada anterior y a la siguiente, solo si existen en Gold, y en medio un selector para saltar a
 * cualquiera (de 2025-26 a 1985-86 sin pasar por las de en medio).
 */
export function SeasonPager({ season, href }: { season: number; href: (season: number) => string }) {
  const state = useApi<Page<Season>>(endpoints.seasons())
  // de la más reciente a la primera, como las da la API
  const years = state.status === 'success' ? state.data.items.map((s) => s.season).sort((a, b) => b - a) : []
  const seasons = new Set(years)
  return (
    <nav className="pager" aria-label="Otras temporadas">
      {seasons.has(season - 1) ? <Link to={href(season - 1)} rel="prev">← {seasonLabel(season - 1)}</Link> : <span />}
      {/* hasta tener la lista no hay selector: sin sus opciones, enseñaría la primera y no la temporada actual */}
      {seasons.has(season)
        ? <YearPicker label="Ir a otra temporada" years={years} current={season} format={seasonLabel} href={href} />
        : <span />}
      {seasons.has(season + 1) ? <Link to={href(season + 1)} rel="next">{seasonLabel(season + 1)} →</Link> : <span />}
    </nav>
  )
}
