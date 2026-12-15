import { Link, useNavigate, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { Draft, DraftPick } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { DASH, seasonLabel } from '../lib/format'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

// sin ficha no quiere decir que no haya jugado: los novatos de la temporada en curso pueden no tenerla todavía
const NO_PAGE = 'Sin ficha: no ha jugado en la NBA ni en la BAA o, si es novato, aún no la tiene'

const columns: Column<DraftPick>[] = [
  // el número va con el nombre (como en los líderes): la primera columna queda fija al desplazar la tabla y es la
  // cabecera de la fila para los lectores de pantalla, así que identifica siempre al jugador (también sin número)
  { key: 'player', label: 'Jugador', title: 'Número de elección y jugador (ordena por número)', value: (p) => p.overall_pick,
    render: (p) => (
      <>
        <span className="leader-rank">{p.overall_pick !== null ? `${p.overall_pick}.` : DASH}</span>{' '}
        <PlayerLink id={p.player_id} name={p.player_name} missing={NO_PAGE} />
      </>
    ) },
  { key: 'round', label: 'Ronda', numeric: true, value: (p) => p.round },
  // el equipo, en la temporada en que debutaban sus elegidos (la siguiente al draft) o en la del draft
  { key: 'team', label: 'Equipo', value: (p) => p.team_abbr,
    render: (p) => (p.team_season !== null ? <TeamLink abbr={p.team_abbr} season={p.team_season} />
      : <span title="Equipo que no está en los datos con esa abreviatura">{p.team_abbr}</span>) },
  { key: 'college', label: 'Universidad', title: 'Universidad o procedencia', value: (p) => p.college },
]

/**
 * Salto a cualquier draft, como el selector de día: navega al enviar (botón «Ir» o Enter), no al cambiar la opción,
 * para poder recorrer la lista con el teclado sin cargar cada año por el camino.
 */
function YearPicker({ draft }: { draft: Draft }) {
  const navigate = useNavigate()
  return (
    <form className="date-picker" onSubmit={(e) => {
      e.preventDefault()
      const year = Number(new FormData(e.currentTarget).get('year'))
      if (draft.years.includes(year) && year !== draft.season) navigate(to.draft(year))
    }}>
      <label>
        <span className="visually-hidden">Ir al draft de otro año</span>
        <select name="year" defaultValue={draft.season}>
          {draft.years.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
      </label>
      <button type="submit" className="button secondary">Ir</button>
    </form>
  )
}

function DraftPager({ draft }: { draft: Draft }) {
  return (
    <nav className="pager" aria-label="Otros drafts">
      {draft.previous !== null ? <Link to={to.draft(draft.previous)} rel="prev">← {draft.previous}</Link> : <span />}
      <YearPicker draft={draft} />
      {draft.next !== null ? <Link to={to.draft(draft.next)} rel="next">{draft.next} →</Link> : <span />}
    </nav>
  )
}

function DraftView({ draft }: { draft: Draft }) {
  const unnumbered = draft.picks.some((p) => p.round !== null && p.overall_pick === null)
  const noRound = draft.picks.some((p) => p.round === null)
  const noPage = draft.picks.filter((p) => p.player_id === null).length
  const unlinkedTeam = draft.picks.some((p) => p.team_season === null)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          Al acabar la <Link to={to.season(draft.season)}>temporada {seasonLabel(draft.season)}</Link>
        </p>
        <h1>Draft de {draft.season}</h1>
        <DraftPager draft={draft} />
      </header>
      <p className="section-note">
        {draft.picks.length} elecciones, por orden, con los números de Basketball-Reference: en algún draft antiguo, la
        ficha del jugador da el oficial de la NBA, que puede no coincidir.
        {unnumbered && ' Basketball-Reference no numera algunas elecciones de este draft: van al final de su ronda.'}
        {noRound && ' Las que no tienen ronda en Basketball-Reference van al final del draft.'}
      </p>
      <p className="section-note">
        Cada equipo lleva a su temporada siguiente, la del debut de sus elegidos, o a la del draft si al año siguiente
        ya no existía o tenía otra abreviatura.
        {unlinkedTeam && ' Sin enlace, el que no está en los datos con esa abreviatura.'}
        {/* se cuentan elecciones, no jugadores: Bill Voight fue elegido dos veces en 1969 */}
        {noPage === 1 && ' Va sin enlace la única elección de un jugador sin ficha (no ha jugado en la NBA ni en la '
          + 'BAA o, si es novato, aún no la tiene).'}
        {noPage > 1 && ` Van sin enlace las ${noPage} elecciones de jugadores sin ficha (no han jugado en la NBA ni en `
          + 'la BAA o, si son novatos, aún no la tienen).'}
      </p>
      <StatTable caption={`Elecciones del draft de ${draft.season}`} hideCaption columns={columns} rows={draft.picks}
        rowKey={(p) => `${p.round}-${p.overall_pick}-${p.team_abbr}-${p.player_name}`} />
    </>
  )
}

export function DraftPage() {
  const season = parseSeason(useParams().season)
  const state = useApi<Draft>(season ? endpoints.draft(season) : null)
  useTitle(season ? `Draft de ${season}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'El draft tiene que ser un año entre 1947 y 2100.')} />
  return <Async state={state}>{(draft) => <DraftView draft={draft} />}</Async>
}
