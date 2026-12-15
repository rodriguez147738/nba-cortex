import { Navigate } from 'react-router'

import { endpoints } from '../api/client'
import type { GameDays, Page, Season } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { ErrorView, Loading } from '../components/Async'
import { today } from '../lib/format'
import { to } from '../lib/routes'

/** /dia → hoy si hubo partidos y, si no, el último día con partidos (los datos llegan hasta la última descarga). */
export function LatestDayRedirect() {
  const date = today()
  const games = useApi<Page<unknown>>(endpoints.games(date))
  const days = useApi<GameDays>(endpoints.adjacentDays(date))
  if (games.status === 'error') return <ErrorView error={games.error} />
  if (days.status === 'error') return <ErrorView error={days.error} />
  if (games.status !== 'success' || days.status !== 'success') return <Loading />
  const target = games.data.total > 0 ? date : days.data.previous ?? date
  return <Navigate replace to={to.day(target)} />
}

/** La última temporada terminada (o, si no hay ninguna, la primera del listado). */
function LatestCompleteSeason({ href }: { href: (season: number) => string }) {
  const state = useApi<Page<Season>>(endpoints.seasons())
  if (state.status === 'error') return <ErrorView error={state.error} />
  if (state.status !== 'success') return <Loading />
  const season = state.data.items.find((s) => s.season_complete) ?? state.data.items[0]
  return season ? <Navigate replace to={href(season.season)} /> : <Navigate replace to={to.home()} />
}

/** /lideres → la última temporada terminada. */
export function LatestLeadersRedirect() {
  return <LatestCompleteSeason href={(season) => to.leaders(season)} />
}

/** /draft → el último draft: el del verano en que acabó la última temporada terminada. */
export function LatestDraftRedirect() {
  return <LatestCompleteSeason href={to.draft} />
}
