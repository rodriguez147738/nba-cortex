import { useEffect } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { CareerLeader, CareerLeadersPage, CareerLeadersSummary, GameHigh, GameHighsPage, GameHighsSummary,
  SeasonHigh, SeasonHighsPage, SeasonHighsSummary } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PhaseTabs, RecordHolder, ScopeTabs } from '../components/History'
import { PlayerLink, SeasonLink, TeamLink } from '../components/links'
import { Pager } from '../components/Pager'
import { StatTable, type Column } from '../components/StatTable'
import { day, int, seasonLabel } from '../lib/format'
import { careerNote, gameNote, HISTORY_STATS, isDoubles, isPhase, phaseLabel, readHistoryQuery, recordKey, recordValue,
  SCOPE_STATS, seasonNote, tiedNote, whereLabel, type HistoryRecord, type HistoryStat, type Phase, type Scope }
  from '../lib/history'
import { to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const PAGE_SIZE = 50

interface CardProps {
  phase: Phase
  scope: Scope
  stat: HistoryStat
  records: HistoryRecord[]
  /** Los que empatan con el último de la tarjeta y no salen */
  tied: number
}

function RecordCard({ phase, scope, stat, records, tied }: CardProps) {
  const label = HISTORY_STATS[stat]
  return (
    <section className="card leader-card" aria-label={label}>
      <h3>{label}</h3>
      <ol>
        {/* value: el puesto de la API, para que los empatados lo compartan (1, 2, 2, 4) */}
        {records.map((r) => (
          <li key={recordKey(r)} value={r.rank}>
            <span className="leader-value">{recordValue(scope, stat, r.value)}</span>
            <RecordHolder record={r} />
          </li>
        ))}
      </ol>
      {records.length === 0 && <p className="record-tied">No hay datos de esta estadística.</p>}
      {tied > 0 && <p className="record-tied">{tiedNote(scope, stat, tied)}</p>}
      <Link className="more" to={to.history(phase, { scope, stat })}
        aria-label={`Ver la lista completa de ${label.toLowerCase()}`}>Ver la lista completa</Link>
    </section>
  )
}

const TOP_FIVES: Record<Scope, string> = {
  career: 'Los cinco primeros de la historia en cada estadística, con el total de su carrera.',
  season: 'Los cinco mejores promedios por partido de la historia en una temporada, de cada estadística. De triples-dobles '
    + 'y dobles-dobles, los que más hicieron.',
  game: 'Las cinco mejores marcas de la historia en un solo partido, de cada estadística.',
}

/** Los cinco primeros de la historia en cada estadística. */
function TopFives({ phase, scope }: { phase: Phase; scope: Scope }) {
  const state = useApi<CareerLeadersSummary | SeasonHighsSummary | GameHighsSummary>(endpoints.historySummary(scope, phase))
  useTitle(`Históricos: récords en ${whereLabel(scope, phase)}`)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow"><Link to={to.history(undefined, { scope })}>Históricos</Link></p>
        <h1>Récords en {phaseLabel(phase)}</h1>
        <p className="muted">{TOP_FIVES[scope]}</p>
      </header>
      <div className="filters">
        <ScopeTabs phase={phase} scope={scope} />
        <PhaseTabs phase={phase} scope={scope} />
      </div>
      <Async state={state}>
        {(summary) => {
          const pages = new Map<string, { items: HistoryRecord[]; tied_after: number }>(summary.stats.map((s) => [s.stat, s]))
          return SCOPE_STATS[scope].groups.map((group, i) => (
            <section key={group.label} aria-labelledby={`grupo-${i}`}>
              <h2 id={`grupo-${i}`}>{group.label}</h2>
              <div className="leader-cards records-grid">
                {group.stats.map((s) => (
                  <RecordCard key={s} phase={phase} scope={scope} stat={s} records={pages.get(s)?.items ?? []}
                    tied={pages.get(s)?.tied_after ?? 0} />
                ))}
              </div>
            </section>
          ))
        }}
      </Async>
    </>
  )
}

/** Puesto, jugador y su marca: las dos primeras columnas de las tres listas. */
function leadColumns<R extends HistoryRecord>(scope: Scope, stat: HistoryStat, valueLabel: string): Column<R>[] {
  return [
    { key: 'player', label: 'Jugador', title: 'Puesto y jugador (los empatados comparten puesto)', value: (r) => r.rank,
      render: (r) => <><span className="leader-rank">{r.rank}.</span> <PlayerLink id={r.player_id} name={r.player_name} /></> },
    { key: 'value', label: valueLabel, title: HISTORY_STATS[stat], numeric: true, value: (r) => r.value,
      render: (r) => <strong>{recordValue(scope, stat, r.value)}</strong> },
  ]
}

/** Solo sale si a alguno de la página le falta algo. */
function missingColumn<R extends CareerLeader | SeasonHigh>(stat: HistoryStat): Column<R> {
  const unknown = stat === 'wins' ? 'si ganó' : `si hizo un ${stat === 'triple_doubles' ? 'triple-doble' : 'doble-doble'}`
  return { key: 'missing', label: 'Sin datos', title: `Partidos que jugó y de los que no consta ${unknown}`, numeric: true,
    value: (r) => r.games_missing || null, render: (r) => (r.games_missing ? int(r.games_missing) : '') }
}

function careerColumns(stat: HistoryStat): Column<CareerLeader>[] {
  const games: Column<CareerLeader> = {
    key: 'g', label: 'PJ', title: 'Partidos jugados', numeric: true, value: (l) => l.g, render: (l) => int(l.g),
  }
  return [
    ...leadColumns<CareerLeader>('career', stat, 'Total'),
    // en la lista de partidos jugados sería la misma columna
    ...(stat === 'g' ? [] : [games]),
    missingColumn(stat),
    { key: 'seasons', label: 'Temp.', title: 'Temporadas', numeric: true, value: (l) => l.n_seasons },
    { key: 'years', label: 'Años', title: 'Primera y última temporada', value: (l) => l.first_season,
      render: (l) => (l.first_season === l.last_season ? seasonLabel(l.first_season)
        : `${seasonLabel(l.first_season)} a ${seasonLabel(l.last_season)}`) },
  ]
}

function seasonColumns(stat: HistoryStat): Column<SeasonHigh>[] {
  return [
    ...leadColumns<SeasonHigh>('season', stat, isDoubles(stat) ? 'Total' : 'Promedio'),
    { key: 'season', label: 'Temporada', value: (r) => r.season, render: (r) => <SeasonLink season={r.season} /> },
    { key: 'teams', label: 'Equipos', value: (r) => r.teams.join(' '),
      render: (r) => r.teams.map((t, i) => <span key={t}>{i > 0 && ' · '}<TeamLink abbr={t} season={r.season} /></span>) },
    { key: 'g', label: 'PJ', title: 'Partidos jugados', numeric: true, value: (r) => r.g, render: (r) => int(r.g) },
    missingColumn(stat),
  ]
}

function gameColumns(stat: HistoryStat): Column<GameHigh>[] {
  return [
    ...leadColumns<GameHigh>('game', stat, 'Marca'),
    { key: 'date', label: 'Fecha', title: 'Fecha del partido', value: (r) => r.game_date,
      render: (r) => <Link to={to.game(r.game_id)}>{day(r.game_date)}</Link> },
    { key: 'team', label: 'Equipo', value: (r) => r.team_abbr,
      render: (r) => <TeamLink abbr={r.team_abbr} season={r.season} /> },
    { key: 'opponent', label: 'Rival', title: 'Rival (@: jugó fuera de casa)', value: (r) => r.opp_team_abbr,
      render: (r) => <>{!r.is_home && '@ '}<TeamLink abbr={r.opp_team_abbr} season={r.season} /></> },
    { key: 'result', label: 'Resultado', title: 'Victoria o derrota y marcador de su equipo', value: (r) => r.team_pts,
      render: (r) => `${r.win === null ? '' : r.win ? 'V ' : 'D '}${int(r.team_pts)}-${int(r.opp_pts)}` },
  ]
}

function listNote(page: CareerLeadersPage | SeasonHighsPage | GameHighsPage, scope: Scope, phase: Phase,
  stat: HistoryStat): string {
  if ('complete_since' in page) return `Las ${int(page.total)} mejores marcas en un partido. ${gameNote(phase, stat, page.complete_since)}`
  if (scope === 'season') {
    const what = isDoubles(stat) ? `Las ${int(page.total)} temporadas con más ${HISTORY_STATS[stat].toLowerCase()}`
      : `Los ${int(page.total)} mejores promedios de una temporada`
    return `${what}. ${seasonNote(phase, stat, page.since)}`
  }
  return `Total de toda su carrera en la NBA y la BAA, sin contar la ABA. ${careerNote(phase, stat, page.since)}`
}

/** La lista completa de una estadística, de 50 en 50. */
function RecordList({ phase, scope, stat, offset }: { phase: Phase; scope: Scope; stat: HistoryStat; offset: number }) {
  const navigate = useNavigate()
  const state = useApi<CareerLeadersPage | SeasonHighsPage | GameHighsPage>(endpoints.history(scope, phase, stat, PAGE_SIZE, offset))
  const label = HISTORY_STATS[stat] + (scope === 'season' && !isDoubles(stat) ? ' por partido' : '')
  const where = whereLabel(scope, phase)
  const table = { caption: `${label} en ${where}`, hideCaption: true, rowKey: recordKey, sortable: false }
  useTitle(`Históricos: ${label.toLowerCase()} en ${where}`)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <Link to={to.history(undefined, { scope })}>Históricos</Link> ·{' '}
          <Link to={to.history(phase, { scope })}>Récords en {phaseLabel(phase)}</Link>
        </p>
        <h1>{label} en {where}</h1>
      </header>
      <div className="filters">
        <label className="field">
          <span>Estadística</span>
          <select value={stat} onChange={(e) => navigate(to.history(phase, { scope, stat: e.target.value as HistoryStat }))}>
            {SCOPE_STATS[scope].groups.map((group) => (
              <optgroup key={group.label} label={group.label}>
                {group.stats.map((s) => <option key={s} value={s}>{HISTORY_STATS[s]}</option>)}
              </optgroup>
            ))}
          </select>
        </label>
        <ScopeTabs phase={phase} scope={scope} stat={stat} />
        <PhaseTabs phase={phase} scope={scope} stat={stat} />
      </div>
      <Async state={state}>
        {(page) => (
          <>
            <p className="section-note">{listNote(page, scope, phase, stat)}</p>
            {page.total === 0 ? <p className="status empty">No hay datos de esta estadística.</p> : page.items.length === 0 ? (
              <p className="status empty">
                La lista no llega hasta el puesto {int(offset + 1)}: tiene {int(page.total)}.{' '}
                <Link to={to.history(phase, { scope, stat })}>Volver al principio</Link>
              </p>
            ) : (
              <>
                {scope === 'game' && <StatTable {...table} columns={gameColumns(stat)} rows={page.items as GameHigh[]} />}
                {scope === 'season' && <StatTable {...table} columns={seasonColumns(stat)} rows={page.items as SeasonHigh[]} />}
                {scope === 'career' && <StatTable {...table} columns={careerColumns(stat)} rows={page.items as CareerLeader[]} />}
                {/* en la última página, las que igualan a la última y no han cabido entre las 500 */}
                {offset + page.items.length >= page.total && page.tied_after > 0 && (
                  <p className="section-note">
                    {tiedNote(scope, stat, page.tied_after)} No caben en la lista: a igualdad, entra lo más antiguo.
                  </p>
                )}
                <Pager offset={offset} pageSize={PAGE_SIZE} total={page.total}
                  href={(from) => to.history(phase, { scope, stat, offset: from })} />
              </>
            )}
          </>
        )}
      </Async>
    </>
  )
}

/**
 * /historicos/playoffs: los récords de una fase; con ?stat=pts, la lista completa de esa estadística. Los de toda la
 * carrera o, con ?en=temporada o ?en=partido, los de una temporada o un solo partido.
 */
export function HistoryPhasePage() {
  const { phase } = useParams()
  const { scope, stat, offset } = readHistoryQuery(useSearchParams()[0])
  const isList = stat !== null
  // el título lo ponen las páginas de dentro; si la fase no existe, que no quede el de la página anterior
  useTitle(isPhase(phase) ? undefined : null)
  // de los récords a una lista (y al volver) la dirección es la misma, pero es otra página: se empieza por arriba
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [isList])
  if (!isPhase(phase)) {
    return <ErrorView error={new ApiError(404, 'Los históricos son de temporada regular o de playoffs.')} />
  }
  return stat ? <RecordList phase={phase} scope={scope} stat={stat} offset={offset} />
    : <TopFives phase={phase} scope={scope} />
}
