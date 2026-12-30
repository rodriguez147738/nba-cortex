import { Link } from 'react-router'

import type { CareerLeader, CareerLeadersPage, CareerLeadersSummary, GameHigh, GameHighsPage, GameHighsSummary,
  SeasonHigh, SeasonHighsPage, SeasonHighsSummary } from '../api/types.gen'
import { day, int, seasonLabel } from '../lib/format'
import { HISTORY_STATS, isDoubles, RECORDS_PER_PAGE, recordKey, recordValue, SCOPE_STATS, tiedNote, type HistoryRecord,
  type HistoryStat, type Scope } from '../lib/history'
import { to } from '../lib/routes'
import { RecordHolder } from './History'
import { PlayerLink, SeasonLink, TeamLink } from './links'
import { Pager } from './Pager'
import { StatTable, type Column } from './StatTable'

/** Vale igual si nadie lo ha hecho (los triples-dobles de Toronto en playoffs) que si no se registraba. */
const NOBODY = 'No consta ningún jugador con esta estadística.'

interface CardProps {
  scope: Scope
  stat: HistoryStat
  records: HistoryRecord[]
  /** Los que empatan con el último de la tarjeta y no salen */
  tied: number
  /** La lista completa */
  href: string
}

function RecordCard({ scope, stat, records, tied, href }: CardProps) {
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
      {records.length === 0 && <p className="record-tied">{NOBODY}</p>}
      {tied > 0 && <p className="record-tied">{tiedNote(scope, stat, tied)}</p>}
      <Link className="more" to={href}
        aria-label={`Ver la lista completa de ${label.toLowerCase()}`}>Ver la lista completa</Link>
    </section>
  )
}

interface CardsProps {
  scope: Scope
  summary: CareerLeadersSummary | SeasonHighsSummary | GameHighsSummary
  /** La lista completa de una estadística */
  href: (stat: HistoryStat) => string
  /** Sin las tarjetas de las estadísticas de las que no hay nada (equipos que solo jugaron cuando no se registraban) */
  hideEmpty?: boolean
}

/** Los cinco primeros de cada estadística, por grupos. */
export function RecordCards({ scope, summary, href, hideEmpty = false }: CardsProps) {
  const pages = new Map<string, { items: HistoryRecord[]; tied_after: number }>(summary.stats.map((s) => [s.stat, s]))
  const groups = SCOPE_STATS[scope].groups.map(({ label, stats }) => ({
    label, stats: (stats as HistoryStat[]).filter((s) => !hideEmpty || pages.get(s)?.items.length),
  })).filter((g) => g.stats.length > 0)
  return groups.map((group, i) => (
    <section key={group.label} aria-labelledby={`grupo-${i}`}>
      <h2 id={`grupo-${i}`}>{group.label}</h2>
      <div className="leader-cards records-grid">
        {group.stats.map((s) => (
          <RecordCard key={s} scope={scope} stat={s} records={pages.get(s)?.items ?? []} tied={pages.get(s)?.tied_after ?? 0}
            href={href(s)} />
        ))}
      </div>
    </section>
  ))
}

/** Desplegable con todas las estadísticas, por grupos. */
export function StatSelect({ scope, stat, onChange }: {
  scope: Scope; stat: HistoryStat; onChange: (stat: HistoryStat) => void
}) {
  return (
    <label className="field">
      <span>Estadística</span>
      <select value={stat} onChange={(e) => onChange(e.target.value as HistoryStat)}>
        {SCOPE_STATS[scope].groups.map((group) => (
          <optgroup key={group.label} label={group.label}>
            {group.stats.map((s) => <option key={s} value={s}>{HISTORY_STATS[s]}</option>)}
          </optgroup>
        ))}
      </select>
    </label>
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

interface TableProps {
  scope: Scope
  stat: HistoryStat
  page: CareerLeadersPage | SeasonHighsPage | GameHighsPage
  offset: number
  caption: string
  /** Dirección de la página de la lista que empieza en `offset` */
  href: (offset: number) => string
}

/** Una página de la lista completa de una estadística. */
export function RecordTable({ scope, stat, page, offset, caption, href }: TableProps) {
  const table = { caption, hideCaption: true, rowKey: recordKey, sortable: false }
  if (page.total === 0) return <p className="status empty">{NOBODY}</p>
  if (page.items.length === 0) {
    return (
      <p className="status empty">
        La lista no llega hasta el puesto {int(offset + 1)}: tiene {int(page.total)}.{' '}
        <Link to={href(0)}>Volver al principio</Link>
      </p>
    )
  }
  return (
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
      <Pager offset={offset} pageSize={RECORDS_PER_PAGE} total={page.total} href={href} />
    </>
  )
}
