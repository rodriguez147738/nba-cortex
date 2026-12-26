import { Link } from 'react-router'

import { endpoints } from '../api/client'
import type { SeasonSelections, SelectionGroup } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { SELECTION_NAMES, type SelectionKind } from '../lib/awards'
import { seasonLabel } from '../lib/format'
import { allStarTeamLabel, lineupLabel, POSITION_NAMES } from '../lib/labels'
import { to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'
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
            {/* el espacio separa la letra del nombre al copiar y en los lectores de pantalla */}
            {p.position && <><abbr className="selection-position" title={POSITION_NAMES[p.position]}>{p.position}</abbr>{' '}</>}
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

/** Flechas y selector para ir a otra temporada de la misma lista. */
function SelectionPager({ kind, season, years, previous, next }:
  Pick<SeasonSelections, 'kind' | 'season' | 'years' | 'previous' | 'next'>) {
  const href = (year: number) => to.awards(kind, year)
  return (
    <nav className="pager" aria-label="Otras temporadas">
      {previous !== null ? <Link to={href(previous)} rel="prev">← {seasonLabel(previous)}</Link> : <span />}
      {/* key: cada lista tiene sus temporadas; sin él, al cambiar de lista podría quedarse en una que no se ve */}
      <YearPicker key={kind} label="Ir a otra temporada" years={years} current={season} format={seasonLabel} href={href} />
      {next !== null ? <Link to={href(next)} rel="next">{seasonLabel(next)} →</Link> : <span />}
    </nav>
  )
}

function SelectionsView({ s }: { s: SeasonSelections }) {
  return (
    <>
      <Note s={s} />
      <SelectionPager {...s} />
      <h2><Link to={to.season(s.season)}>Temporada {seasonLabel(s.season)}</Link></h2>
      <div className="selection-cards">
        {s.groups.map((g) => <GroupCard key={g.team_number ?? g.all_star_team} group={g} season={s.season} />)}
      </div>
    </>
  )
}

/** Una temporada sin esa lista (All-Star de 1998-99, All-Defensive de 1959-60): cómo ir a las que la tienen. */
function Missing({ kind, season }: { kind: SelectionKind; season: number }) {
  const state = useApi<SeasonSelections>(endpoints.selections(kind))
  return (
    <>
      <div className="status empty" role="status">
        <p className="status-title">No hay {SELECTION_NAMES[kind]} de {seasonLabel(season)}</p>
      </div>
      <Async state={state}>
        {({ years }) => (
          <SelectionPager kind={kind} season={season} years={years} previous={years.find((y) => y < season) ?? null}
            next={years.findLast((y) => y > season) ?? null} />
        )}
      </Async>
    </>
  )
}

/** Quintetos o All-Star de una temporada; sin ella, la última con datos. */
export function Selections({ kind, season }: { kind: SelectionKind; season: number | null }) {
  const state = useApi<SeasonSelections>(endpoints.selections(kind, season))
  const shown = state.status === 'success' ? state.data.season : season
  useTitle(shown !== null ? `${SELECTION_NAMES[kind]} ${seasonLabel(shown)}` : SELECTION_NAMES[kind])
  if (season !== null && state.status === 'error' && state.error.status === 404) {
    return <Missing kind={kind} season={season} />
  }
  return <Async state={state}>{(s) => <SelectionsView s={s} />}</Async>
}
