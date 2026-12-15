import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { PlayoffBracket, Series } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { day, seasonLabel } from '../lib/format'
import { roundLabel } from '../lib/labels'
import { seriesRows, type SeriesRow } from '../lib/playoffs'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

function columns(season: number): Column<SeriesRow>[] {
  const team = (abbr: string | null, won: boolean) => (
    <span className={won ? 'strong' : undefined}><TeamLink abbr={abbr} season={season} /></span>
  )
  return [
    { key: 'n', label: 'Partido', numeric: true, value: (g) => g.number },
    { key: 'date', label: 'Fecha', value: (g) => g.game_date,
      render: (g) => <Link to={to.day(g.game_date)}>{day(g.game_date)}</Link> },
    { key: 'away', label: 'Visitante', value: (g) => g.away.team_abbr,
      render: (g) => team(g.away.team_abbr, g.winner === g.away.team_abbr) },
    { key: 'score', label: 'Resultado', value: (g) => g.away.pts,
      render: (g) => <Link to={to.game(g.game_id)}>{g.away.pts ?? '—'} - {g.home.pts ?? '—'}</Link> },
    { key: 'home', label: 'Local', value: (g) => g.home.team_abbr,
      render: (g) => team(g.home.team_abbr, g.winner === g.home.team_abbr) },
    { key: 'standing', label: 'Serie', title: 'Marcador de la serie tras el partido', value: (g) => g.standing },
  ]
}

function SeriesView({ s, season }: { s: Series; season: number }) {
  const rows = seriesRows(s)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <Link to={to.playoffs(season)}>Playoffs {seasonLabel(season)}</Link> · {roundLabel(s.round_name)}
        </p>
        <h1>
          <TeamLink abbr={s.winner_abbr} season={season} /> {s.series_result ?? ''}{' '}
          <TeamLink abbr={s.loser_abbr} season={season} />
        </h1>
        <p className="muted">
          {s.stage === 'round_robin' ? 'Enfrentamiento de la liguilla' : `${s.winner_abbr} ganó la serie`}
          {s.start_date && s.end_date && <> · del {day(s.start_date)} al {day(s.end_date)}</>}
        </p>
      </header>
      {rows.length === 0
        ? <p className="status empty">No constan los partidos de esta serie.</p>
        : <StatTable caption="Partidos de la serie" columns={columns(season)} rows={rows} sortable={false}
          rowKey={(g) => g.game_id} />}
    </>
  )
}

export function SeriesPage() {
  const params = useParams()
  const season = parseSeason(params.season)
  const seriesId = params.seriesId ?? ''
  const state = useApi<PlayoffBracket>(season ? endpoints.playoffs(season) : null)
  const series = state.status === 'success' ? state.data.series.find((s) => s.series_id === seriesId) : undefined
  useTitle(series && season ? `${series.winner_abbr}-${series.loser_abbr}, ${roundLabel(series.round_name)} ${seasonLabel(season)}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'La temporada tiene que ser un año entre 1947 y 2100.')} />
  return (
    <Async state={state}>
      {() => (series
        ? <SeriesView s={series} season={season} />
        : <ErrorView error={new ApiError(404, `No existe la serie ${seriesId} en la temporada ${seasonLabel(season)}.`)} />)}
    </Async>
  )
}
