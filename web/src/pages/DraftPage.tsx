import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { Draft, DraftPick } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { seasonLabel } from '../lib/format'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const NEVER_PLAYED = 'No ha jugado en la NBA ni en la BAA'

const columns: Column<DraftPick>[] = [
  { key: 'pick', label: 'N.º', title: 'Número de elección', numeric: true, value: (p) => p.overall_pick },
  { key: 'round', label: 'Ronda', numeric: true, value: (p) => p.round },
  { key: 'player', label: 'Jugador', value: (p) => p.player_name,
    render: (p) => <PlayerLink id={p.player_id} name={p.player_name} missing={NEVER_PLAYED} /> },
  // el equipo, en la temporada en que debutaban sus elegidos (la siguiente al draft)
  { key: 'team', label: 'Equipo', value: (p) => p.team_abbr,
    render: (p) => (p.team_season !== null ? <TeamLink abbr={p.team_abbr} season={p.team_season} />
      : <span title="Sin ficha de ese equipo">{p.team_abbr}</span>) },
  { key: 'college', label: 'Universidad', title: 'Universidad o procedencia', value: (p) => p.college },
]

function DraftPager({ draft }: { draft: Draft }) {
  return (
    <nav className="pager" aria-label="Otros drafts">
      {draft.previous !== null ? <Link to={to.draft(draft.previous)} rel="prev">← {draft.previous}</Link> : <span />}
      {draft.next !== null ? <Link to={to.draft(draft.next)} rel="next">{draft.next} →</Link> : <span />}
    </nav>
  )
}

function DraftView({ draft }: { draft: Draft }) {
  const unnumbered = draft.picks.some((p) => p.round !== null && p.overall_pick === null)
  const noRound = draft.picks.some((p) => p.round === null)
  const neverPlayed = draft.picks.filter((p) => p.player_id === null).length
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
        {draft.picks.length} elecciones, por orden. Cada equipo lleva a su temporada siguiente, la del debut de sus
        elegidos.
        {neverPlayed === 1 && ' Va sin enlace el único que no ha jugado en la NBA (ni en la BAA).'}
        {neverPlayed > 1 && ` Van sin enlace los ${neverPlayed} que no han jugado en la NBA (ni en la BAA).`}
        {unnumbered && ' Basketball-Reference no numera algunas elecciones de este draft: van al final de su ronda.'}
        {noRound && ' Las que no tienen ronda en Basketball-Reference van al final del draft.'}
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
