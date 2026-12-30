import { Fragment, type ReactNode } from 'react'
import { Link } from 'react-router'

import { seasonLabel } from '../lib/format'
import { to } from '../lib/routes'

/**
 * Jugador: enlace a su ficha si la tiene (los novatos de la temporada en curso pueden no tenerla; los drafteados que
 * nunca jugaron, tampoco). `missing`: por qué no la tiene.
 */
export function PlayerLink({ id, name, missing = 'Sin ficha todavía' }: { id: string | null | undefined; name: string;
  missing?: string }) {
  return id ? <Link to={to.player(id)}>{name}</Link> : <span title={missing}>{name}</span>
}

/** Equipo en una temporada. "TOT" (temporada completa de un traspasado) no es un equipo: nunca se enlaza. */
export function TeamLink({ abbr, season, children }: { abbr: string | null | undefined; season: number;
  children?: ReactNode }) {
  if (!abbr) return <span>—</span>
  const text = children ?? abbr
  return abbr === 'TOT' ? <span>{text}</span> : <Link to={to.team(abbr, season)}>{text}</Link>
}

export function SeasonLink({ season }: { season: number }) {
  return <Link to={to.season(season)}>{seasonLabel(season)}</Link>
}

/** Una lista de temporadas que pasa de línea entre una y otra, nunca por el guion de «1981-82». */
export function SeasonList({ seasons }: { seasons: string[] }) {
  return seasons.map((s, i) => <Fragment key={s}>{i > 0 && ', '}<span className="nowrap">{s}</span></Fragment>)
}

/** Un jugador con sus equipos de esa temporada entre paréntesis (los de un traspasado, todos). */
export function PlayerWithTeams({ player, season }: {
  player: { player_id: string; player_name: string; teams: string[] }
  season: number
}) {
  return (
    <>
      <PlayerLink id={player.player_id} name={player.player_name} />
      {player.teams.length > 0 && (
        <span className="player-teams">
          {' ('}
          {player.teams.map((t, i) => <Fragment key={t}>{i > 0 && ' · '}<TeamLink abbr={t} season={season} /></Fragment>)}
          )
        </span>
      )}
    </>
  )
}
