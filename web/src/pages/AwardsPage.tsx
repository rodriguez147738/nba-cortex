import { Fragment, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'

import { endpoints } from '../api/client'
import type { AwardWinner, Page, RunnerUp, Season } from '../api/types.gen'
import { useApi, type ApiState } from '../api/useApi'
import { Async, ErrorView, Loading } from '../components/Async'
import { PlayerLink, PlayerWithTeams, SeasonLink, TeamLink } from '../components/links'
import { Selections } from '../components/Selections'
import { StatTable, type Column } from '../components/StatTable'
import {
  AWARD_CODES, AWARD_SHORT, isSelectionKind, readAwardsView, ROY_NOTE, ROY_OFFICIAL_SINCE, SELECTION_KINDS,
  SELECTION_NAMES, winnersBySeason, type AwardCode, type AwardsView,
} from '../lib/awards'
import { DASH, seasonLabel, votes } from '../lib/format'
import { awardLabel } from '../lib/labels'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

/** Si la lista tiene mejores novatos de antes de que la NBA entregara el premio. */
const hasUnofficialRoy = (winners: AwardWinner[]) =>
  winners.some((w) => w.award === 'roy' && w.season < ROY_OFFICIAL_SINCE)

/** Los ganadores de un premio en una temporada; con empate, los dos. */
function Winners({ winners }: { winners: AwardWinner[] | undefined }) {
  if (!winners?.length) return <>{DASH}</>
  return winners.map((w, i) => (
    <Fragment key={w.player_id}>{i > 0 && ' y '}<PlayerLink id={w.player_id} name={w.player_name} /></Fragment>
  ))
}

interface SeasonRow {
  season: Season
  awards: Map<AwardCode, AwardWinner[]> | undefined
}

/** El MVP de las Finales; si no era del campeón (Jerry West, 1968-69, de los Lakers subcampeones), con su equipo. */
function FinalsMvp({ row }: { row: SeasonRow }) {
  const winners = row.awards?.get('finals_mvp')
  const team = winners?.flatMap((w) => w.teams).find((t) => t !== row.season.champion_abbr)
  return (
    <>
      <Winners winners={winners} />
      {team && <span className="muted"> ({team}{team === row.season.runner_up_abbr && ', subcampeón'})</span>}
    </>
  )
}

const championColumn: Column<SeasonRow> = { key: 'champion', label: 'Campeón', value: (r) => r.season.champion_abbr,
  render: (r) => <TeamLink abbr={r.season.champion_abbr} season={r.season.season} /> }

const allColumns: Column<SeasonRow>[] = [
  { key: 'season', label: 'Temporada', value: (r) => r.season.season, render: (r) => <SeasonLink season={r.season.season} /> },
  championColumn,
  ...AWARD_CODES.map((code): Column<SeasonRow> => ({
    key: code, label: AWARD_SHORT[code], title: awardLabel(code),
    value: (r) => r.awards?.get(code)?.map((w) => w.player_name).join(' y '),
    render: (r) => (code === 'finals_mvp' ? <FinalsMvp row={r} /> : <Winners winners={r.awards?.get(code)} />),
  })),
]

function AllBySeason({ seasons, winners }: { seasons: Season[]; winners: AwardWinner[] }) {
  const bySeason = winnersBySeason(winners)
  const rows = seasons.filter((s) => s.season_complete).map((s) => ({ season: s, awards: bySeason.get(s.season) }))
  return (
    <>
      <p className="section-note">
        Cada temporada terminada, de la más reciente a la primera, con cada premio desde su primera edición; con
        empate, van los dos ganadores. El MVP de las Finales lleva entre paréntesis su equipo si no era el campeón.
        {hasUnofficialRoy(winners) && ` ${ROY_NOTE}`}
      </p>
      <div className="awards-by-season">
        <StatTable caption="Campeón y premios de cada temporada" hideCaption columns={allColumns} rows={rows}
          rowKey={(r) => String(r.season.season)} sortable={false} />
      </div>
    </>
  )
}

const finalsColumns: Column<SeasonRow>[] = [
  { key: 'season', label: 'Temporada', value: (r) => r.season.season, render: (r) => <SeasonLink season={r.season.season} /> },
  { key: 'league', label: 'Liga', value: (r) => r.season.league },
  championColumn,
  { key: 'runner_up', label: 'Subcampeón', value: (r) => r.season.runner_up_abbr,
    render: (r) => <TeamLink abbr={r.season.runner_up_abbr} season={r.season.season} /> },
  // el enlace dice adónde lleva: en la lista de enlaces de un lector de pantalla, «4-3» solo no basta
  { key: 'finals', label: 'Final', title: 'Resultado de la final (lleva al cuadro de playoffs)',
    value: (r) => r.season.finals_result, keep: true, render: ({ season: s }) => (
      <Link to={to.playoffs(s.season)}
        aria-label={`Cuadro de playoffs ${seasonLabel(s.season)}${s.finals_result ? `: final ${s.finals_result}` : ''}`}>
        {s.finals_result ?? 'Cuadro'}
      </Link>
    ) },
  { key: 'finals_mvp', label: awardLabel('finals_mvp'), value: (r) => r.awards?.get('finals_mvp')?.[0]?.player_name,
    render: (r) => <FinalsMvp row={r} /> },
]

function Champions({ seasons, winners }: { seasons: Season[]; winners: AwardWinner[] }) {
  const bySeason = winnersBySeason(winners)
  const rows = seasons.filter((s) => s.season_complete).map((s) => ({ season: s, awards: bySeason.get(s.season) }))
  return (
    <>
      <p className="section-note">
        {rows.length} temporadas terminadas. El resultado de la final lleva al cuadro de playoffs de ese año. El MVP
        de las Finales se entrega desde 1968-69; entre paréntesis, su equipo si no era el campeón.
      </p>
      <StatTable caption="Campeones de cada temporada" hideCaption columns={finalsColumns} rows={rows}
        rowKey={(r) => String(r.season.season)} />
    </>
  )
}

const ORDINAL = { 2: 'Segundo', 3: 'Tercero' } as const

const tiedAt = (w: AwardWinner, rank: number) => w.runners_up.filter((r) => r.rank === rank)

/** El de un puesto o, con empate, todos, uno debajo de otro; sin ninguno, una raya. */
function Stacked({ tied, render }: { tied: RunnerUp[]; render: (r: RunnerUp) => ReactNode }) {
  if (tied.length <= 1) return <>{tied[0] ? render(tied[0]) : DASH}</>
  return <ul className="stacked">{tied.map((r) => <li key={r.player_id}>{render(r)}</li>)}</ul>
}

/**
 * El 2.º o el 3.º de la votación y, al lado, sus votos al 1.º: los empatados, uno debajo de otro, cada uno a la altura
 * de sus votos.
 */
const podiumColumns = (rank: 2 | 3): Column<AwardWinner>[] => [
  { key: `rank${rank}`, label: `${rank}.º`, title: `${ORDINAL[rank]} en la votación (los empatados, todos)`,
    value: (w) => tiedAt(w, rank).map((r) => r.player_name).join(', ') || null,
    render: (w) => <Stacked tied={tiedAt(w, rank)} render={(r) => <PlayerWithTeams player={r} season={w.season} />} /> },
  { key: `first${rank}`, label: 'Votos al 1.º', title: `Votos al primer puesto del ${rank}.º`, numeric: true,
    // para ordenar, el mayor de los empatados
    value: (w) => {
      const all = tiedAt(w, rank).map((r) => r.first_place_votes).filter((v) => v !== null)
      return all.length ? Math.max(...all) : null
    },
    render: (w) => <Stacked tied={tiedAt(w, rank)} render={(r) => votes(r.first_place_votes)} /> },
]

/**
 * Las columnas de la lista de un premio: cada jugador con su equipo entre paréntesis, para que quepan el 2.º y el 3.º.
 * Las de la votación se ocultan si no hay ninguna (MVP de las Finales).
 */
const awardColumns = (award: AwardCode): Column<AwardWinner>[] => [
  { key: 'season', label: 'Temporada', value: (w) => w.season, render: (w) => <SeasonLink season={w.season} /> },
  { key: 'player', label: 'Ganador',
    title: award === 'finals_mvp' ? 'Con el equipo con el que jugó la final'
      : 'Con sus equipos de esa temporada (los traspasados, todos)',
    value: (w) => w.player_name, render: (w) => <PlayerWithTeams player={w} season={w.season} /> },
  // votos repartidos en fracciones (Magic Johnson, MVP de 1989: 42,5): con su decimal, sin redondear
  { key: 'first', label: 'Votos al 1.º', title: 'Votos al primer puesto', numeric: true, value: (w) => w.first_place_votes,
    render: (w) => votes(w.first_place_votes) },
  ...podiumColumns(2),
  ...podiumColumns(3),
]

function AwardList({ award, winners }: { award: AwardCode; winners: AwardWinner[] }) {
  const rows = winners.filter((w) => w.award === award)
  const first = rows.at(-1)?.season
  return (
    <>
      <p className="section-note">
        {first !== undefined && `Desde la temporada ${seasonLabel(first)}. `}
        {award === 'finals_mvp'
          ? 'Entre paréntesis, su equipo en la final: siempre el campeón, salvo Jerry West en 1968-69, que la perdió '
            + 'con los Lakers. Basketball-Reference no recoge su votación.'
          : 'El orden lo deciden los puntos de toda la votación, no solo los votos al 1.º: por eso a veces uno con '
            + 'menos queda por delante. Los empatados comparten puesto: con dos ganadores no hay 2.º, y con dos 2.º no '
            + 'hay 3.º. Una raya, también, si no constan los demás votados o si nadie más recibió votos.'}
        {hasUnofficialRoy(rows) && ` ${ROY_NOTE}`}
      </p>
      <StatTable caption={`Ganadores: ${awardLabel(award)}`} hideCaption columns={awardColumns(award)} rows={rows}
        rowKey={(w) => `${w.season}-${w.player_id}`} />
    </>
  )
}

/** Pinta las dos peticiones a la vez: un error de cualquiera, o las dos cargadas. */
function Both<A, B>({ a, b, children }: { a: ApiState<A>; b: ApiState<B>; children: (a: A, b: B) => ReactNode }) {
  if (a.status === 'error') return <ErrorView error={a.error} />
  if (b.status === 'error') return <ErrorView error={b.error} />
  if (a.status !== 'success' || b.status !== 'success') return <Loading />
  return <>{children(a.data, b.data)}</>
}

/** Título de la página: el de la lista que se ve. */
function heading(view: AwardsView): string {
  if (view === 'todos') return 'Campeones y premios'
  if (isSelectionKind(view)) return SELECTION_NAMES[view]
  return view === 'campeones' ? 'Campeones' : awardLabel(view)
}

/** Título de la pestaña; el de los quintetos y el All-Star lo pone `Selections`, con su temporada. */
function title(view: AwardsView): string | undefined {
  if (view === 'todos') return 'Campeones y premios'
  if (isSelectionKind(view)) return undefined
  return view === 'campeones' ? 'Campeones de la NBA' : `${awardLabel(view)}: ganadores`
}

export function AwardsPage() {
  const [params, setParams] = useSearchParams()
  const view = readAwardsView(params.get('ver'))
  const selection = isSelectionKind(view) ? view : null
  const season = selection ? parseSeason(params.get('temporada') ?? undefined) : null
  // las temporadas, solo en las listas por temporada; los ganadores, en todas menos los quintetos y el All-Star (en la
  // de campeones, el MVP de las Finales)
  const seasons = useApi<Page<Season>>(view === 'todos' || view === 'campeones' ? endpoints.seasons() : null)
  const winners = useApi<Page<AwardWinner>>(selection ? null : endpoints.awardWinners())
  useTitle(title(view))

  // de unos quintetos a otros (o al All-Star) se sigue en la temporada elegida; sin elegir ninguna, cada lista enseña su
  // última, que puede no ser la misma (el All-Star se juega en febrero y los quintetos se votan al acabar)
  const choose = (next: AwardsView) => setParams(next === 'todos' ? {}
    : { ver: next, ...(isSelectionKind(next) && season !== null && { temporada: String(season) }) })

  return (
    <>
      {/* el título dice qué lista se ve: cambia con el selector */}
      <header className="page-header">
        <p className="eyebrow">
          {view === 'todos' ? 'NBA y BAA desde 1947' : <Link to={to.awards()}>Campeones y premios</Link>}
        </p>
        <h1>{heading(view)}</h1>
      </header>
      <div className="filters">
        <label className="field">
          <span>Ver</span>
          <select value={view} onChange={(e) => choose(readAwardsView(e.target.value))}>
            <option value="todos">Todo, temporada a temporada</option>
            <option value="campeones">Campeones</option>
            <optgroup label="Premios individuales">
              {AWARD_CODES.map((c) => <option key={c} value={c}>{awardLabel(c)}</option>)}
            </optgroup>
            <optgroup label="Quintetos y All-Star">
              {SELECTION_KINDS.map((k) => <option key={k} value={k}>{SELECTION_NAMES[k]}</option>)}
            </optgroup>
          </select>
        </label>
      </div>
      {view === 'todos' ? (
        <Both a={seasons} b={winners}>{(s, w) => <AllBySeason seasons={s.items} winners={w.items} />}</Both>
      ) : view === 'campeones' ? (
        <Both a={seasons} b={winners}>{(s, w) => <Champions seasons={s.items} winners={w.items} />}</Both>
      ) : isSelectionKind(view) ? (
        <Selections kind={view} season={season} />
      ) : (
        <Async state={winners}>{(w) => <AwardList award={view} winners={w.items} />}</Async>
      )}
    </>
  )
}
