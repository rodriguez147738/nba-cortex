import { Link, useParams, useSearchParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { Leader, LeadersPage as LeadersResponse, Stat } from '../api/types.gen'
import { useApi, type ApiState } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { Pager } from '../components/Pager'
import { SeasonPager } from '../components/SeasonPager'
import { StatTable, type Column } from '../components/StatTable'
import { Segmented } from '../components/Tabs'
import { int, seasonLabel } from '../lib/format'
import { STAT_CODES, STATS, type StatKind } from '../lib/labels'
import { leadersQueryString as queryString, leaderValue, readLeadersQuery, type LeadersQuery as Query }
  from '../lib/leaders'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const PAGE_SIZE = 50

function columns(q: Query, season: number): Column<Leader>[] {
  const { kind } = STATS[q.stat]
  const valueLabel = kind === 'rate' ? 'Valor' : kind === 'count' && q.per === 'game' ? 'Por partido' : 'Total'
  // el puesto va con el nombre (la primera columna queda fija al desplazar) y el valor justo después: en el móvil se
  // ven los dos sin desplazar la tabla
  return [
    { key: 'player', label: 'Jugador', title: 'Puesto y jugador (los empatados comparten puesto)', value: (l) => l.rank,
      render: (l) => <><span className="leader-rank">{l.rank}.</span> <PlayerLink id={l.player_id} name={l.player_name} /></> },
    { key: 'value', label: valueLabel, title: STATS[q.stat].label, numeric: true, value: (l) => l.value,
      render: (l) => <strong>{leaderValue(l.value, q.stat, q.per)}</strong> },
    { key: 'teams', label: 'Equipos', value: (l) => l.teams.join(' '),
      render: (l) => l.teams.map((t, i) => <span key={t}>{i > 0 && ' · '}<TeamLink abbr={t} season={season} /></span>) },
    { key: 'g', label: 'PJ', title: 'Partidos jugados', numeric: true, value: (l) => l.g, render: (l) => int(l.g) },
    { key: 'mp', label: 'MIN', title: 'Minutos en la temporada', numeric: true, value: (l) => l.mp, render: (l) => int(l.mp) },
  ]
}

function minimums(page: LeadersResponse): string {
  if (page.min_games === null) return 'Entran todos los jugadores.'
  const minutes = page.min_minutes !== null ? ` y ${int(page.min_minutes)} minutos` : ''
  const without = page.min_off_minutes !== null ? ` (y otros ${int(page.min_off_minutes)} de su equipo sin él)` : ''
  return `Mínimo para entrar: ${page.min_games} partidos${minutes}${without}.`
}

// las avanzadas son un promedio o un total, pero no las dos cosas: cada una en su grupo
const GROUPS: [StatKind, string][] = [
  ['count', 'Por partido o totales'], ['rate', 'Avanzadas (promedio)'], ['cumulative', 'Avanzadas (total)'],
]

/** El error de la API nombra la estadística por su código (orb_pct): aquí, con sus siglas (ORB%). */
function named(state: ApiState<LeadersResponse>, stat: Stat): ApiState<LeadersResponse> {
  if (state.status !== 'error') return state
  const name = STATS[stat].label.replace(/ \(.*/, '')
  return { ...state, error: new ApiError(state.error.status, state.error.message.replace(`de ${stat} en`, `de ${name} en`)) }
}

export function LeadersPage() {
  const season = parseSeason(useParams().season)
  const [params, setParams] = useSearchParams()
  const q = readLeadersQuery(params)
  const info = STATS[q.stat]
  const path = season ? endpoints.leaders(season, {
    stat: q.stat, per: info.kind === 'count' ? q.per : undefined, season_type: q.type, limit: PAGE_SIZE, offset: q.offset,
  }) : null
  const state = named(useApi<LeadersResponse>(path), q.stat)
  useTitle(season ? `Líderes ${seasonLabel(season)}: ${info.kind === 'count' ? info.label.toLowerCase() : info.label}` : null)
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
            {GROUPS.map(([kind, label]) => (
              <optgroup key={kind} label={label}>
                {STAT_CODES.filter((c) => STATS[c].kind === kind).map((c) => (
                  <option key={c} value={c}>{STATS[c].label}</option>
                ))}
              </optgroup>
            ))}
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
            <p className="section-note">
              {page.ascending && 'De menor a mayor: en esta, cuanto más bajo, mejor. '}
              {minimums(page)} Los traspasados cuentan con toda su temporada.
            </p>
            {page.total > 0 && page.items.length === 0 && q.offset > 0 ? (
              <p className="status empty">
                La lista tiene {page.total} jugadores: no llega hasta el puesto {q.offset + 1}.{' '}
                <Link to={queryString({ ...q, offset: 0 })}>Volver al principio</Link>
              </p>
            ) : page.items.length === 0 ? (
              <p className="status empty">Nadie llega al mínimo todavía.</p>
            ) : (
              <StatTable caption={`${info.label}, ${q.type === 'playoffs' ? 'playoffs' : 'temporada regular'}`}
                hideCaption columns={columns(q, season)} rows={page.items} rowKey={(l) => l.player_id} sortable={false} />
            )}
            {page.items.length > 0 && (
              <Pager offset={q.offset} pageSize={PAGE_SIZE} total={page.total}
                href={(offset) => queryString({ ...q, offset })} />
            )}
          </>
        )}
      </Async>
    </>
  )
}
