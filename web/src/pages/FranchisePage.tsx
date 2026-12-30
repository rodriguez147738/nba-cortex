import { useEffect } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { CareerLeadersPage, CareerLeadersSummary, Franchise, FranchiseDetail, FranchiseSeason } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { FranchiseAwards } from '../components/FranchiseAwards'
import { LinkTabs } from '../components/History'
import { SeasonList } from '../components/links'
import { RecordCards, RecordTable, StatSelect } from '../components/Records'
import { StatTable, type Column } from '../components/StatTable'
import { int, pct, record, seasonLabel } from '../lib/format'
import { FIRST_CONFERENCE_SEASON, formerNames, FRANCHISE_VIEWS, namesWithYears, readFranchiseQuery, seasonOutcome, seasonRank, seasonRuns, yearsLabel,
  type FranchiseQuery } from '../lib/franchises'
import { careerNote, HISTORY_STATS, PHASES, phaseLabel, RECORDS_PER_PAGE, type HistoryStat, type Phase } from '../lib/history'
import { seasonTypeLabel } from '../lib/labels'
import { isTeamAbbr, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const isChampion = (s: FranchiseSeason) => s.last_series?.round_name === 'Finals' && s.last_series.won

/** Hasta dónde llegó, con enlace a la última serie que jugó. */
function Outcome({ s }: { s: FranchiseSeason }) {
  const text = seasonOutcome(s)
  if (!s.last_series) return <span className="muted">{text}</span>
  return (
    <Link to={to.series(s.season, s.last_series.series_id)}>
      {isChampion(s) ? <span className="badge gold">{text}</span> : text}
    </Link>
  )
}

const seasonColumns: Column<FranchiseSeason>[] = [
  { key: 'season', label: 'Temporada', value: (s) => s.season,
    render: (s) => <Link to={to.team(s.team_abbr, s.season)}>{seasonLabel(s.season)}</Link> },
  { key: 'wl', label: 'V-D', title: 'Victorias y derrotas en temporada regular', numeric: true, value: (s) => s.w,
    render: (s) => record(s.w, s.l) },
  { key: 'pct', label: '%V', title: 'Porcentaje de victorias en temporada regular', numeric: true, value: (s) => s.win_pct,
    render: (s) => pct(s.win_pct) },
  { key: 'rank', label: 'Puesto', title: 'Puesto en su conferencia o, hasta 1969-70, en su división',
    value: (s) => s.conference_rank ?? s.division_rank, render: (s) => seasonRank(s) ?? '—' },
  // para ordenar, las victorias en playoffs: quien no los jugó, al final
  { key: 'playoffs', label: 'Playoffs', title: 'Hasta dónde llegó en los playoffs', keep: true, value: (s) => s.playoff_w,
    render: (s) => <Outcome s={s} /> },
  { key: 'po', label: 'V-D playoffs', title: 'Victorias y derrotas en playoffs', numeric: true, value: (s) => s.playoff_w,
    render: (s) => record(s.playoff_w, s.playoff_l) },
]
const nameColumn: Column<FranchiseSeason> = { key: 'team', label: 'Equipo', title: 'Nombre que tenía', value: (s) => s.team_name }

function Seasons({ f }: { f: FranchiseDetail }) {
  // el nombre, solo si ha tenido más de uno
  const columns = formerNames(f).length > 0 ? [seasonColumns[0], nameColumn, ...seasonColumns.slice(1)] : seasonColumns
  return (
    <section aria-labelledby="temporadas">
      <h2 id="temporadas">Todas sus temporadas</h2>
      <p className="section-note">
        La temporada lleva a la página del equipo de ese año y el resultado de los playoffs, a la última serie que jugó.
      </p>
      <StatTable caption="Temporadas" hideCaption columns={columns} rows={f.seasons} rowKey={(s) => String(s.season)} />
    </section>
  )
}

function PhaseTabs({ f, phase, stat }: { f: Franchise; phase: Phase; stat?: HistoryStat }) {
  return <LinkTabs label="Temporada regular o playoffs" tabs={PHASES.map((p) => ({
    href: to.franchise(f.team_abbr, { view: 'lideres', phase: p, stat }), text: seasonTypeLabel(p), active: p === phase,
  }))} />
}

const ONLY_WITH_TEAM = 'Solo cuenta lo que hizo cada jugador con este equipo'

/** Los cinco primeros de la franquicia en cada estadística. */
function TopFives({ f, phase }: { f: Franchise; phase: Phase }) {
  const state = useApi<CareerLeadersSummary>(endpoints.franchiseSummary(f.team_abbr, phase))
  return (
    <>
      <div className="filters"><PhaseTabs f={f} phase={phase} /></div>
      <p className="section-note">
        Los cinco primeros en cada estadística en {phaseLabel(phase)}. {ONLY_WITH_TEAM}
        {formerNames(f).length > 0 && ', con cualquiera de sus nombres'}.
      </p>
      {phase === 'playoffs' && f.n_playoffs === 0 ? <p className="status empty">Este equipo nunca jugó los playoffs.</p> : (
        <Async state={state}>
          {(summary) => <RecordCards scope="career" summary={summary} hideEmpty
            href={(stat) => to.franchise(f.team_abbr, { view: 'lideres', phase, stat })} />}
        </Async>
      )}
    </>
  )
}

/** La lista completa de una estadística, de 50 en 50. */
function LeaderList({ f, phase, stat, offset }: { f: Franchise; phase: Phase; stat: HistoryStat; offset: number }) {
  const navigate = useNavigate()
  const state = useApi<CareerLeadersPage>(endpoints.franchiseLeaders(f.team_abbr, phase, stat, RECORDS_PER_PAGE, offset))
  const href = (query: Partial<FranchiseQuery>) => to.franchise(f.team_abbr, { view: 'lideres', phase, stat, ...query })
  const title = `${HISTORY_STATS[stat]} en ${phaseLabel(phase)}`
  return (
    <section aria-labelledby="lista">
      <h2 id="lista">{title}</h2>
      <p><Link to={href({ stat: null })}>← Todas las estadísticas</Link></p>
      <div className="filters">
        <StatSelect scope="career" stat={stat} onChange={(s) => navigate(href({ stat: s }))} />
        <PhaseTabs f={f} phase={phase} stat={stat} />
      </div>
      <Async state={state}>
        {(page) => (
          <>
            <p className="section-note">{ONLY_WITH_TEAM}. {careerNote(stat, page, f.first_season)}</p>
            <RecordTable scope="career" stat={stat} page={page} offset={offset} caption={title}
              href={(from) => href({ offset: from })} />
          </>
        )}
      </Async>
    </section>
  )
}

/** Cuántas veces y cuándo. */
function TitlesCard({ label, seasons, note }: { label: string; seasons: number[]; note?: string | false }) {
  return (
    <div className="card stat-card">
      <span className="stat-label">{label}</span>
      <span className="stat-value">{seasons.length}</span>
      <span className="muted"><SeasonList seasons={seasonRuns(seasons)} /></span>
      {note && <span className="muted small">{note}</span>}
    </div>
  )
}

function FranchiseView({ f, query }: { f: FranchiseDetail; query: FranchiseQuery }) {
  const { view, phase, stat, offset } = query
  // los tramos de cada nombre, si ha tenido más de uno
  const names = formerNames(f).length > 0 ? namesWithYears(f) : null
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <Link to={to.franchises()}>Equipos</Link> · {f.active ? `Desde la temporada ${seasonLabel(f.first_season)}` : yearsLabel(f)}
        </p>
        <h1>{f.team_name}</h1>
        {names && <p className="muted">{names}</p>}
        <div className="summary">
          <TitlesCard label="Campeonatos" seasons={f.championships} />
          <TitlesCard label="Finales de conferencia ganadas" seasons={f.conference_titles}
            note={f.conference_titles.some((s) => s < FIRST_CONFERENCE_SEASON)
              && 'Hasta 1969-70, la ronda anterior a la final (casi siempre, la final de división).'} />
          <div className="card stat-card">
            <span className="stat-label">Temporada regular</span>
            <span className="stat-value">{int(f.w)}-{int(f.l)}</span>
            <span className="muted">{pct(f.win_pct)} % de victorias en {f.n_seasons} {f.n_seasons === 1 ? 'temporada' : 'temporadas'}</span>
          </div>
          <div className="card stat-card">
            <span className="stat-label">Playoffs</span>
            <span className="stat-value">{f.n_playoffs > 0 ? `${int(f.playoff_w)}-${int(f.playoff_l)}` : '—'}</span>
            <span className="muted">
              {f.n_playoffs > 0 ? `Los jugó en ${f.n_playoffs} de ${f.n_seasons} temporadas` : 'Nunca los jugó'}
            </span>
          </div>
        </div>
      </header>
      <div className="filters">
        <LinkTabs label="Qué ver del equipo" tabs={FRANCHISE_VIEWS.map((v) => ({
          href: to.franchise(f.team_abbr, { view: v.key }), text: v.label, active: v.key === view,
        }))} />
      </div>
      {view === 'temporadas' && <Seasons f={f} />}
      {view === 'lideres' && (stat ? <LeaderList f={f} phase={phase} stat={stat} offset={offset} /> : <TopFives f={f} phase={phase} />)}
      {view === 'premios' && <FranchiseAwards f={f} />}
    </>
  )
}

/**
 * /equipos/LAL: la historia de una franquicia. Con ?ver=lideres, sus líderes (&fase=playoffs, &stat=pts para una lista
 * completa); con ?ver=premios, los premios de sus jugadores. Vale cualquiera de sus abreviaturas (/equipos/SEA).
 */
export function FranchisePage() {
  const abbr = (useParams().teamAbbr ?? '').toUpperCase()
  const query = readFranchiseQuery(useSearchParams()[0])
  const valid = isTeamAbbr(abbr)
  const state = useApi<FranchiseDetail>(valid ? endpoints.franchise(abbr) : null)
  const part = query.view === 'temporadas' ? '' : query.view === 'premios' ? ': premios' : ': líderes'
  useTitle(state.status === 'success' ? `${state.data.team_name}${part}` : null)
  // al abrir una lista larga desde las tarjetas (y al volver) la dirección es la misma, pero es otra página
  const isList = query.stat !== null
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [isList])
  if (!valid) return <ErrorView error={new ApiError(404, 'El equipo se indica con su abreviatura de 2 a 4 letras, como GSW.')} />
  return <Async state={state}>{(f) => <FranchiseView f={f} query={query} />}</Async>
}
