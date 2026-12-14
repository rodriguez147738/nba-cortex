import { Link } from 'react-router'

import { endpoints } from '../api/client'
import type { Page, Season } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { seasonLabel } from '../lib/format'

/** Enlaces a la temporada anterior y a la siguiente, solo si existen en Gold. */
export function SeasonPager({ season, href }: { season: number; href: (season: number) => string }) {
  const state = useApi<Page<Season>>(endpoints.seasons())
  const seasons = new Set(state.status === 'success' ? state.data.items.map((s) => s.season) : [])
  return (
    <nav className="pager" aria-label="Otras temporadas">
      {seasons.has(season - 1) ? <Link to={href(season - 1)} rel="prev">← {seasonLabel(season - 1)}</Link> : <span />}
      {seasons.has(season + 1) ? <Link to={href(season + 1)} rel="next">{seasonLabel(season + 1)} →</Link> : <span />}
    </nav>
  )
}
