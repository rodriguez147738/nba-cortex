import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { AwardVote, PlayerDetail, PlayerSeason, Selection } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { SeasonLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { Segmented } from '../components/Tabs'
import { day, height, int, num, pct, seasonLabel, votes, weight } from '../lib/format'
import { awardLabel, selectionLabel } from '../lib/labels'
import { draftText, honourSeasons, honours, isTradedPart, isTradedTotal } from '../lib/players'
import { isPlayerId, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const seasonColumns: Column<PlayerSeason>[] = [
  // las filas de cada equipo de un traspasado llevan la temporada y el equipo, más suaves: la primera columna queda
  // fija al desplazar la tabla y es la cabecera de la fila para los lectores de pantalla, así que debe distinguirlas
  { key: 'season', label: 'Temporada', value: (s) => s.season,
    render: (s) => (isTradedPart(s)
      ? <span className="muted">{seasonLabel(s.season)} · {s.team_abbr}</span>
      : <SeasonLink season={s.season} />) },
  { key: 'team', label: 'Equipo', value: (s) => s.team_abbr,
    render: (s) => (isTradedTotal(s)
      ? <span title="Temporada completa: suma de sus equipos">Total ({s.n_teams} eq.)</span>
      : <TeamLink abbr={s.team_abbr} season={s.season} />) },
  { key: 'age', label: 'Edad', numeric: true, value: (s) => s.age, render: (s) => int(s.age) },
  { key: 'pos', label: 'Pos', title: 'Posición', value: (s) => s.pos },
  { key: 'g', label: 'PJ', title: 'Partidos jugados', numeric: true, value: (s) => s.g, render: (s) => int(s.g) },
  { key: 'gs', label: 'TIT', title: 'Partidos de titular', numeric: true, value: (s) => s.gs, render: (s) => int(s.gs) },
  { key: 'mp', label: 'MIN', title: 'Minutos por partido', numeric: true, value: (s) => s.mp_per_g, render: (s) => num(s.mp_per_g) },
  { key: 'pts', label: 'PTS', title: 'Puntos por partido', numeric: true, value: (s) => s.pts_per_g, render: (s) => num(s.pts_per_g) },
  { key: 'trb', label: 'REB', title: 'Rebotes por partido', numeric: true, value: (s) => s.trb_per_g, render: (s) => num(s.trb_per_g) },
  { key: 'ast', label: 'AST', title: 'Asistencias por partido', numeric: true, value: (s) => s.ast_per_g, render: (s) => num(s.ast_per_g) },
  { key: 'stl', label: 'ROB', title: 'Robos por partido', numeric: true, value: (s) => s.stl_per_g, render: (s) => num(s.stl_per_g) },
  { key: 'blk', label: 'TAP', title: 'Tapones por partido', numeric: true, value: (s) => s.blk_per_g, render: (s) => num(s.blk_per_g) },
  { key: 'fg_pct', label: 'TC%', title: 'Porcentaje de tiros de campo', numeric: true, value: (s) => s.fg_pct, render: (s) => pct(s.fg_pct) },
  { key: 'fg3_pct', label: 'T3%', title: 'Porcentaje de triples', numeric: true, value: (s) => s.fg3_pct, render: (s) => pct(s.fg3_pct) },
  { key: 'ft_pct', label: 'TL%', title: 'Porcentaje de tiros libres', numeric: true, value: (s) => s.ft_pct, render: (s) => pct(s.ft_pct) },
  { key: 'ts_pct', label: 'TS%', title: 'Porcentaje de tiro verdadero (true shooting)', numeric: true, value: (s) => s.ts_pct, render: (s) => pct(s.ts_pct) },
  { key: 'per', label: 'PER', title: 'Player Efficiency Rating', numeric: true, value: (s) => s.per, render: (s) => num(s.per) },
  { key: 'ws', label: 'WS', title: 'Win Shares', numeric: true, value: (s) => s.ws, render: (s) => num(s.ws) },
  { key: 'bpm', label: 'BPM', title: 'Box Plus/Minus', numeric: true, value: (s) => s.bpm, render: (s) => num(s.bpm) },
  { key: 'vorp', label: 'VORP', title: 'Value Over Replacement Player', numeric: true, value: (s) => s.vorp, render: (s) => num(s.vorp) },
]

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

function Selections({ selections }: { selections: Selection[] }) {
  const columns: Column<Selection>[] = [
    { key: 'season', label: 'Temporada', value: (s) => s.season, render: (s) => <SeasonLink season={s.season} /> },
    // el número va en el nombre: «Segundo quinteto de la NBA», no «Mejor quinteto» con un 2.º aparte
    { key: 'type', label: 'Quinteto', value: (s) => selectionLabel(s.selection_type, s.team_number) },
  ]
  return <StatTable caption="Quintetos ideales" columns={columns} rows={selections} sortable={false}
    rowKey={(s) => `${s.season}-${s.selection_type}-${s.team_number}`} />
}

function PlayerView({ p }: { p: PlayerDetail }) {
  const hasRegular = p.seasons.some((s) => s.season_type === 'regular')
  const hasPlayoffs = p.seasons.some((s) => s.season_type === 'playoffs')
  // hay quien solo jugó playoffs (Luca Vildoza): se empieza por lo que tenga
  const [type, setType] = useState<'regular' | 'playoffs'>(hasRegular ? 'regular' : 'playoffs')
  const rows = p.seasons.filter((s) => s.season_type === type)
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
      <section aria-labelledby="temporadas">
        <div className="section-head">
          <h2 id="temporadas">Temporadas</h2>
          {hasRegular && hasPlayoffs && (
            <Segmented label="Tipo de temporada" value={type} onChange={setType}
              options={[{ key: 'regular', label: 'Temporada regular' }, { key: 'playoffs', label: 'Playoffs' }]} />
          )}
        </div>
        <p className="section-note">Promedios por partido. Los traspasados tienen una fila con el total de la temporada y otra por equipo.</p>
        <StatTable caption={type === 'regular' ? 'Temporada regular' : 'Playoffs'} hideCaption columns={seasonColumns}
          rows={rows} sortable={false} rowKey={(s) => `${s.season}-${s.season_type}-${s.stint}`}
          rowClassName={(s) => (isTradedTotal(s) ? 'total-row' : isTradedPart(s) ? 'sub-row' : undefined)} />
      </section>
      {p.awards.length > 0 && (
        <section aria-labelledby="votaciones">
          <h2 id="votaciones">Votaciones de premios</h2>
          <StatTable caption="Votaciones" hideCaption columns={awardColumns} rows={p.awards} sortable={false}
            rowKey={(a) => `${a.season}-${a.award}`} />
        </section>
      )}
      {p.all_league.length > 0 && <Selections selections={p.all_league} />}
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
