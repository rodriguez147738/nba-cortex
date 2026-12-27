import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { AwardVote, PlayerDetail } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { SeasonLink } from '../components/links'
import { PlayerSeasons } from '../components/PlayerSeasons'
import { StatTable, type Column } from '../components/StatTable'
import { day, height, pct, seasonLabel, votes, weight } from '../lib/format'
import { awardLabel } from '../lib/labels'
import { draftText, honourSeasons, honours } from '../lib/players'
import { isPlayerId, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const awardColumns: Column<AwardVote>[] = [
  { key: 'season', label: 'Temporada', value: (a) => a.season, render: (a) => <SeasonLink season={a.season} /> },
  { key: 'award', label: 'Premio', value: (a) => awardLabel(a.award) },
  { key: 'share', label: '% votos', title: 'Porcentaje de los puntos de voto posibles', numeric: true,
    value: (a) => a.award_share, render: (a) => pct(a.award_share) },
  { key: 'first', label: '1.os votos', title: 'Votos al primer puesto', numeric: true,
    value: (a) => a.first_place_votes, render: (a) => votes(a.first_place_votes) },
  { key: 'winner', label: 'Ganador', value: (a) => (a.winner ? 1 : 0),
    render: (a) => (a.winner ? <span className="badge ok">Ganador</span> : '') },
]

function PlayerView({ p }: { p: PlayerDetail }) {
  const palmares = honours(p)
  const facts: [string, ReactNode][] = [
    ['Posición', p.position ?? '—'],
    ['Nacimiento', p.birth_date ? day(p.birth_date) : '—'],
    ['País', p.country ?? '—'],
    ['Altura', height(p.height_in)],
    ['Peso', weight(p.weight_lb)],
    ['Universidad', p.colleges ?? '—'],
    // con año, a la página de ese draft
    ['Draft', p.draft_year !== null ? <Link to={to.draft(p.draft_year)}>{draftText(p)}</Link> : draftText(p)],
  ]
  const career = p.from_season && p.to_season
    ? `${seasonLabel(p.from_season)} a ${seasonLabel(p.to_season)}` : null
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Jugador{career && ` · ${career}`}</p>
        <h1>
          {p.player_name}
          {p.hall_of_fame && <span className="badge gold" title="Miembro del Salón de la Fama">Hall of Fame</span>}
        </h1>
        <dl className="facts">
          {facts.map(([k, v]) => (
            <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
      </header>
      {palmares.length > 0 && (
        <section aria-labelledby="palmares">
          <h2 id="palmares">Palmarés</h2>
          <ul className="honours">
            {palmares.map((h) => (
              <li key={h.label} className="card">
                <span className="honour-count">{h.seasons.length}×</span>
                <span className="honour-label">{h.label}</span>
                <span className="muted">{honourSeasons(h)}</span>
              </li>
            ))}
          </ul>
          {p.championships.length > 0 && (
            <p className="section-note">
              Campeón de la NBA: temporadas en la plantilla del campeón en los playoffs, tanto si los jugó como si consta
              sin jugar en alguno de sus partidos. Quién no jugó consta desde 1997; quién estaba inactivo, solo de 2007
              a 2023. Antes de 1997 solo constan los que los jugaron.
            </p>
          )}
        </section>
      )}
      <PlayerSeasons p={p} />
      {p.awards.length > 0 && (
        <section aria-labelledby="votaciones">
          <h2 id="votaciones">Votaciones de premios</h2>
          <StatTable caption="Votaciones" hideCaption columns={awardColumns} rows={p.awards} sortable={false}
            rowKey={(a) => `${a.season}-${a.award}`} />
        </section>
      )}
    </>
  )
}

export function PlayerPage() {
  const { playerId = '' } = useParams()
  const valid = isPlayerId(playerId)
  const state = useApi<PlayerDetail>(valid ? endpoints.player(playerId) : null)
  useTitle(state.status === 'success' ? state.data.player_name : null)
  if (!valid) {
    return <ErrorView error={new ApiError(404, 'El jugador se identifica con su ID de Basketball-Reference, como jamesle01.')} />
  }
  return <Async state={state}>{(p) => <PlayerView p={p} />}</Async>
}
