import { useState } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { RosterPlayer, TeamRecord, TeamSeasonDetail, TeamSeries } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { Segmented } from '../components/Tabs'
import { int, num, ordinal, pct, record, seasonLabel, signed } from '../lib/format'
import { conferenceLabel, divisionLabel, roundLabel } from '../lib/labels'
import { isTeamAbbr, parseSeason, to } from '../lib/routes'
import { playoffSummary } from '../lib/teams'
import { useTitle } from '../lib/useTitle'

type RecordRow = TeamRecord & { kind: string }

const recordColumns: Column<RecordRow>[] = [
  { key: 'kind', label: 'Fase', value: (r) => r.kind },
  { key: 'g', label: 'PJ', title: 'Partidos', numeric: true, value: (r) => r.g, render: (r) => int(r.g) },
  { key: 'wl', label: 'V-D', title: 'Victorias y derrotas', numeric: true, value: (r) => r.w, render: (r) => record(r.w, r.l) },
  { key: 'pct', label: '%V', title: 'Porcentaje de victorias', numeric: true, value: (r) => r.win_pct, render: (r) => pct(r.win_pct) },
  { key: 'mov', label: 'DIF', title: 'Diferencia media de puntos por partido', numeric: true, value: (r) => r.mov, render: (r) => signed(r.mov) },
  { key: 'srs', label: 'SRS', title: 'Simple Rating System', numeric: true, value: (r) => r.srs, render: (r) => signed(r.srs, 2) },
  { key: 'ortg', label: 'ORTG', title: 'Puntos anotados por 100 posesiones', numeric: true, value: (r) => r.off_rtg, render: (r) => num(r.off_rtg) },
  { key: 'drtg', label: 'DRTG', title: 'Puntos recibidos por 100 posesiones', numeric: true, value: (r) => r.def_rtg, render: (r) => num(r.def_rtg) },
  { key: 'net', label: 'NETO', title: 'Diferencia por 100 posesiones', numeric: true, value: (r) => r.net_rtg, render: (r) => signed(r.net_rtg) },
  { key: 'pace', label: 'RITMO', title: 'Posesiones por 48 minutos', numeric: true, value: (r) => r.pace, render: (r) => num(r.pace) },
]

const rosterColumns: Column<RosterPlayer>[] = [
  { key: 'player', label: 'Jugador', value: (p) => p.player_name,
    render: (p) => <PlayerLink id={p.player_id} name={p.player_name} /> },
  { key: 'pos', label: 'Pos', title: 'Posición', value: (p) => p.pos },
  { key: 'age', label: 'Edad', numeric: true, value: (p) => p.age, render: (p) => int(p.age) },
  { key: 'g', label: 'PJ', title: 'Partidos jugados', numeric: true, value: (p) => p.g, render: (p) => int(p.g) },
  { key: 'gs', label: 'TIT', title: 'Partidos de titular', numeric: true, value: (p) => p.gs, render: (p) => int(p.gs) },
  { key: 'mp', label: 'MIN', title: 'Minutos por partido', numeric: true, value: (p) => p.mp_per_g, render: (p) => num(p.mp_per_g) },
  { key: 'pts', label: 'PTS', title: 'Puntos por partido', numeric: true, value: (p) => p.pts_per_g, render: (p) => num(p.pts_per_g) },
  { key: 'trb', label: 'REB', title: 'Rebotes por partido', numeric: true, value: (p) => p.trb_per_g, render: (p) => num(p.trb_per_g) },
  { key: 'ast', label: 'AST', title: 'Asistencias por partido', numeric: true, value: (p) => p.ast_per_g, render: (p) => num(p.ast_per_g) },
  { key: 'per', label: 'PER', title: 'Player Efficiency Rating', numeric: true, value: (p) => p.per, render: (p) => num(p.per) },
  { key: 'ws', label: 'WS', title: 'Win Shares', numeric: true, value: (p) => p.ws, render: (p) => num(p.ws) },
]

function SeriesList({ team }: { team: TeamSeasonDetail }) {
  return (
    <ol className="series-list">
      {team.series.map((s: TeamSeries) => (
        <li key={s.series_id} className={s.won ? 'card won' : 'card lost'}>
          <span className="series-round">{roundLabel(s.round_name)}</span>
          <span>
            {s.won ? 'Ganó' : 'Perdió'} {s.series_result ?? ''} contra{' '}
            <TeamLink abbr={s.opponent_abbr} season={team.season} />
          </span>
          <Link to={to.series(team.season, s.series_id)}>Ver la serie</Link>
        </li>
      ))}
    </ol>
  )
}

function TeamView({ t }: { t: TeamSeasonDetail }) {
  const hasPlayoffs = t.roster.some((p) => p.season_type === 'playoffs')
  const [type, setType] = useState<'regular' | 'playoffs'>('regular')
  const records: RecordRow[] = [
    ...(t.regular ? [{ ...t.regular, kind: 'Temporada regular' }] : []),
    ...(t.playoffs ? [{ ...t.playoffs, kind: 'Playoffs' }] : []),
  ]
  const ranks = [
    t.conference && t.conference_rank !== null ? `${ordinal(t.conference_rank)} de la ${conferenceLabel(t.conference)}` : null,
    t.division && t.division_rank !== null ? `${ordinal(t.division_rank)} de la ${divisionLabel(t.division)}` : null,
    t.league_rank !== null ? `${ordinal(t.league_rank)} de la liga` : null,
  ].filter((x): x is string => x !== null)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <Link to={to.season(t.season)}>Temporada {seasonLabel(t.season)}</Link>
          {t.conference && <> · {conferenceLabel(t.conference)}</>}
          {t.division && <> · {divisionLabel(t.division)}</>}
          {' · '}<Link to={to.franchise(t.team_abbr)}>Historia del equipo</Link>
        </p>
        <h1>{t.team_name}</h1>
        <div className="summary">
          <div className="card stat-card">
            <span className="stat-label">Balance</span>
            <span className="stat-value">{record(t.regular?.w, t.regular?.l)}</span>
            <span className="muted">{t.regular?.win_pct !== undefined && t.regular?.win_pct !== null ? `${pct(t.regular.win_pct)} % de victorias` : ''}</span>
          </div>
          <div className="card stat-card">
            <span className="stat-label">Clasificación</span>
            <span className="stat-value small">{ranks[0] ?? '—'}</span>
            <span className="muted">{ranks.slice(1).join(' · ')}</span>
            {t.league_rank !== null && (
              <span className="muted small">Con los desempates oficiales, salvo en la liga: ahí los empatados comparten puesto.</span>
            )}
          </div>
          <div className="card stat-card">
            <span className="stat-label">Playoffs</span>
            <span className="stat-value small">{playoffSummary(t)}</span>
            {t.series.length > 0 && <Link to={to.playoffs(t.season)}>Ver el cuadro</Link>}
          </div>
        </div>
      </header>
      {records.length > 0 && (
        <StatTable caption="Rendimiento" columns={recordColumns} rows={records} rowKey={(r) => r.kind} sortable={false} />
      )}
      {t.series.length > 0 && (
        <section aria-labelledby="series">
          <h2 id="series">Series de playoffs</h2>
          <SeriesList team={t} />
        </section>
      )}
      <section aria-labelledby="plantilla">
        <div className="section-head">
          <h2 id="plantilla">Plantilla</h2>
          {hasPlayoffs && (
            <Segmented label="Tipo de temporada" value={type} onChange={setType}
              options={[{ key: 'regular', label: 'Temporada regular' }, { key: 'playoffs', label: 'Playoffs' }]} />
          )}
        </div>
        <p className="section-note">Promedios por partido con este equipo. Pulsa una cabecera para ordenar.</p>
        <StatTable caption="Plantilla" hideCaption columns={rosterColumns}
          rows={t.roster.filter((p) => p.season_type === type)} rowKey={(p) => p.player_id} />
      </section>
    </>
  )
}

export function TeamSeasonPage() {
  const params = useParams()
  const season = parseSeason(params.season)
  const abbr = (params.teamAbbr ?? '').toUpperCase()
  const valid = isTeamAbbr(abbr)
  const state = useApi<TeamSeasonDetail>(season !== null && valid ? endpoints.team(abbr, season) : null)
  useTitle(state.status === 'success' ? `${state.data.team_name} ${seasonLabel(state.data.season)}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'La temporada tiene que ser un año entre 1947 y 2100.')} />
  if (!valid) return <ErrorView error={new ApiError(404, 'El equipo se indica con su abreviatura de 2 a 4 letras, como GSW.')} />
  return <Async state={state}>{(t) => <TeamView t={t} />}</Async>
}
