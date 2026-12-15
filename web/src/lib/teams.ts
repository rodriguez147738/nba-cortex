import type { Standing, TeamSeasonDetail } from '../api/types.gen'
import { conferenceLabel, divisionLabel, roundLabel, roundPhrase } from './labels'

/** Cómo acabó la temporada de un equipo: campeón, eliminado en una ronda o sin playoffs. */
export function playoffSummary(t: Pick<TeamSeasonDetail, 'season_complete' | 'series' | 'played_play_in'>): string {
  if (!t.season_complete && t.series.length === 0) return 'Temporada en curso'
  if (t.series.length === 0) return t.played_play_in ? 'Eliminado en el play-in' : 'No jugó los playoffs'
  const last = t.series[t.series.length - 1]
  const result = last.series_result ? ` (${last.series_result})` : ''
  if (last.round_name === 'Finals') return `${last.won ? 'Campeón' : 'Subcampeón'}${result}`
  if (last.won) return `Ganó la serie de ${roundLabel(last.round_name).toLowerCase()}${result}`
  return `Eliminado ${roundPhrase(last.round_name)}${result}`
}

export interface StandingGroup {
  name: string
  teams: Standing[]
}

/** Equipos sin balance en los datos (Baltimore desapareció en 1954-55 tras 14 partidos): van aparte, en una nota. */
export function teamsWithoutRecord(standings: Standing[]): Standing[] {
  return standings.filter((t) => t.w === null)
}

/**
 * Clasificación por conferencias (desde 1971) o, antes, por divisiones; cada grupo por su puesto. Los equipos sin
 * balance no entran (ver `teamsWithoutRecord`) y los que no tienen grupo van en uno propio, al final.
 */
export function standingGroups(standings: Standing[]): StandingGroup[] {
  const byConference = standings.some((t) => t.conference)
  const ungrouped = byConference ? 'Sin conferencia' : 'Sin división'
  const groups = new Map<string, Standing[]>()
  for (const t of standings) {
    if (t.w === null) continue
    const name = byConference
      ? (t.conference ? conferenceLabel(t.conference) : ungrouped)
      : (t.division ? divisionLabel(t.division) : ungrouped)
    groups.set(name, [...(groups.get(name) ?? []), t])
  }
  const rank = (t: Standing) => (byConference ? t.conference_rank : t.division_rank) ?? Number.POSITIVE_INFINITY
  return [...groups]
    .map(([name, teams]) => ({
      name,
      // la API ya los da por puesto en la liga: a igual puesto en el grupo (o sin puestos, en curso) se mantiene
      teams: teams.map((t, i) => ({ t, i })).sort((a, b) => rank(a.t) - rank(b.t) || a.i - b.i).map(({ t }) => t),
    }))
    .sort((a, b) => Number(a.name === ungrouped) - Number(b.name === ungrouped) || a.name.localeCompare(b.name, 'es'))
}
