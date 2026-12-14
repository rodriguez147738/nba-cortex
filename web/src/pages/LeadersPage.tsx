import { Link, useParams, useSearchParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { Leader, LeadersPage as LeadersResponse, Stat } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { SeasonPager } from '../components/SeasonPager'
import { StatTable, type Column } from '../components/StatTable'
import { Segmented } from '../components/Tabs'
import { int, seasonLabel } from '../lib/format'
import { STAT_CODES, STATS } from '../lib/labels'
import { leadersQueryString as queryString, leaderValue, readLeadersQuery, type LeadersQuery as Query }
  from '../lib/leaders'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const PAGE_SIZE = 50

function columns(q: Query, season: number): Column<Leader>[] {
  const valueLabel = STATS[q.stat].kind === 'count' ? (q.per === 'game' ? 'Por partido' : 'Total') : 'Valor'
  return [
    { key: 'rank', label: '#', title: 'Puesto (los empatados comparten puesto)', numeric: true, value: (l) => l.rank },
    { key: 'player', label: 'Jugador', value: (l) => l.player_name,
      render: (l) => <PlayerLink id={l.player_id} name={l.player_name} /> },
    { key: 'teams', label: 'Equipos', value: (l) => l.teams.join(' '),
      render: (l) => l.teams.map((t, i) => <span key={t}>{i > 0 && ' · '}<TeamLink abbr={t} season={season} /></span>) },
    { key: 'g', label: 'PJ', title: 'Partidos jugados', numeric: true, value: (l) => l.g, render: (l) => int(l.g) },
    { key: 'mp', label: 'MIN', title: 'Minutos en la temporada', numeric: true, value: (l) => l.mp, render: (l) => int(l.mp) },
    { key: 'value', label: valueLabel, title: STATS[q.stat].label, numeric: true, value: (l) => l.value,
      render: (l) => <strong>{leaderValue(l.value, q.stat, q.per)}</strong> },
  ]
}

function minimums(page: LeadersResponse): string {
  if (page.min_games === null) return 'Entran todos los jugadores.'
  const minutes = page.min_minutes !== null ? ` y ${int(page.min_minutes)} minutos` : ''
  return `Mínimo para entrar: ${page.min_games} partidos${minutes}.`
}

export function LeadersPage() {
  const season = parseSeason(useParams().season)
  const [params, setParams] = useSearchParams()
  const q = readLeadersQuery(params)
  const info = STATS[q.stat]
  const path = season ? endpoints.leaders(season, {
    stat: q.stat, per: info.kind === 'count' ? q.per : undefined, season_type: q.type, limit: PAGE_SIZE, offset: q.offset,
  }) : null
  const state = useApi<LeadersResponse>(path)
  useTitle(season ? `Líderes ${seasonLabel(season)}: ${info.label.toLowerCase()}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'La temporada tiene que ser un año entre 1947 y 2100.')} />

  const update = (changes: Partial<Query>) => setParams(queryString({ ...q, offset: 0, ...changes }))

  return (
    <>
      <header className="page-header">
        <p className="eyebrow"><Link to={to.season(season)}>Temporada {seasonLabel(season)}</Link></p>
        <h1>Líderes {seasonLabel(season)}</h1>
        <SeasonPager season={season} href={(s) => to.leaders(s, queryString({ ...q, offset: 0 }))} />
      </header>
      <div className="filters">
        <label className="field">
          <span>Estadística</span>
          <select value={q.stat} onChange={(e) => update({ stat: e.target.value as Stat })}>
            <optgroup label="Por partido o totales">
              {STAT_CODES.filter((c) => STATS[c].kind === 'count').map((c) => <option key={c} value={c}>{STATS[c].label}</option>)}
            </optgroup>
            <optgroup label="Avanzadas">
              {STAT_CODES.filter((c) => STATS[c].kind !== 'count').map((c) => <option key={c} value={c}>{STATS[c].label}</option>)}
            </optgroup>
          </select>
        </label>
        {info.kind === 'count' && (
          <Segmented label="Promedio o total" value={q.per} onChange={(per) => update({ per })}
            options={[{ key: 'game', label: 'Por partido' }, { key: 'total', label: 'Total' }]} />
        )}
        <Segmented label="Fase" value={q.type} onChange={(type) => update({ type })}
          options={[{ key: 'regular', label: 'Temporada regular' }, { key: 'playoffs', label: 'Playoffs' }]} />
      </div>
      <Async state={state}>
        {(page) => (
          <>
            <p className="section-note">{minimums(page)} Los traspasados cuentan con toda su temporada.</p>
            {page.items.length === 0
              ? <p className="status empty">Nadie llega al mínimo todavía.</p>
              : <StatTable caption={`${info.label}, ${q.type === 'playoffs' ? 'playoffs' : 'temporada regular'}`}
                hideCaption columns={columns(q, season)} rows={page.items} rowKey={(l) => l.player_id} sortable={false} />}
            {page.total > PAGE_SIZE && (
              <nav className="pager" aria-label="Más resultados">
                {q.offset > 0 ? <Link to={queryString({ ...q, offset: Math.max(0, q.offset - PAGE_SIZE) })}>← Anteriores</Link> : <span />}
                <span className="muted">{q.offset + 1}-{Math.min(q.offset + PAGE_SIZE, page.total)} de {page.total}</span>
                {q.offset + PAGE_SIZE < page.total ? <Link to={queryString({ ...q, offset: q.offset + PAGE_SIZE })}>Siguientes →</Link> : <span />}
              </nav>
            )}
          </>
        )}
      </Async>
    </>
  )
}
