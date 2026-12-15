import type { ReactNode } from 'react'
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
