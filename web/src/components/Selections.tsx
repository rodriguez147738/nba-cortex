import { Link } from 'react-router'

import { endpoints } from '../api/client'
import type { SeasonSelections, SelectionGroup } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { SELECTION_NAMES, type SelectionKind } from '../lib/awards'
import { seasonLabel } from '../lib/format'
import { allStarTeamLabel, lineupLabel } from '../lib/labels'
import { to } from '../lib/routes'
import { Async } from './Async'
import { PlayerWithTeams } from './links'
import { YearPicker } from './YearPicker'

// los datos de Kaggle no lo traen, aunque se eligió (Rex Chapman, Brian Shaw, Rod Strickland…)
const MISSING_ROOKIES_SEASON = 1989

/** Un quinteto o un equipo del All-Star, con sus jugadores. */
function GroupCard({ group, season }: { group: SelectionGroup; season: number }) {
  const name = group.team_number !== null ? lineupLabel(group.team_number) : allStarTeamLabel(group.all_star_team ?? '')
  return (
    <section className="card selection-card" aria-label={name}>
      <h3>{name}</h3>
      <ul>
        {group.players.map((p) => (
          <li key={p.player_id}>
            {p.position && <span className="selection-position">{p.position}</span>}
            <span><PlayerWithTeams player={p} season={season} /></span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Note({ s }: { s: SeasonSelections }) {
  const first = s.years.at(-1)
  const lineups = s.kind !== 'all_star'
  return (
    <p className="section-note">
      {first !== undefined && `Desde la temporada ${seasonLabel(first)}. `}
      {s.kind === 'all_nba' && s.season < 1950 && 'Hasta 1948-49, los quintetos de la BAA. '}
      {s.kind === 'all_star' && 'Todos los elegidos, también los que causaron baja y sus sustitutos. En 1998-99 no se jugó. '}
      {s.groups.some((g) => g.players.some((p) => p.position)) && 'G: base o escolta; F: alero o ala-pívot; C: pívot. '}
      {lineups && s.groups.some((g) => g.players.length > 5) && 'Hay más de cinco en un quinteto por empate en la votación. '}
      {s.kind === 'all_rookie' && s.season === MISSING_ROOKIES_SEASON && 'Falta el segundo quinteto de esta temporada: no está en los datos.'}
    </p>
  )
}

function SelectionsView({ s }: { s: SeasonSelections }) {
  const href = (season: number) => to.awards(s.kind, season)
  return (
    <>
      <Note s={s} />
      <nav className="pager" aria-label="Otras temporadas">
        {s.previous !== null ? <Link to={href(s.previous)} rel="prev">← {seasonLabel(s.previous)}</Link> : <span />}
        {/* key: aquí la temporada va en la consulta y Layout no vuelve a montar la página al cambiarla */}
        <YearPicker key={s.season} label="Ir a otra temporada" years={s.years} current={s.season} format={seasonLabel}
          href={href} />
        {s.next !== null ? <Link to={href(s.next)} rel="next">{seasonLabel(s.next)} →</Link> : <span />}
      </nav>
      <h2><Link to={to.season(s.season)}>Temporada {seasonLabel(s.season)}</Link></h2>
      <div className="selection-cards">
        {s.groups.map((g) => <GroupCard key={g.team_number ?? g.all_star_team} group={g} season={s.season} />)}
      </div>
    </>
  )
}

/** Quintetos o All-Star de una temporada; sin ella, la última con datos. */
export function Selections({ kind, season }: { kind: SelectionKind; season: number | null }) {
  const state = useApi<SeasonSelections>(endpoints.selections(kind, season))
  if (season !== null && state.status === 'error' && state.error.status === 404) {
    return (
      <div className="status" role="status">
        <p className="status-title">No hay {SELECTION_NAMES[kind]} de {seasonLabel(season)}</p>
        <p><Link to={to.awards(kind)}>Ver los últimos</Link></p>
      </div>
    )
  }
  return <Async state={state}>{(s) => <SelectionsView s={s} />}</Async>
}
