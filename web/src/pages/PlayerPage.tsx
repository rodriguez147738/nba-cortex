import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { AwardVote, PlayerCareer, PlayerDetail, PlayerSeason, Selection } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { SeasonLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { Segmented } from '../components/Tabs'
import { day, height, int, num, pct, seasonLabel, votes, weight } from '../lib/format'
import { shots } from '../lib/games'
import { awardLabel, selectionLabel } from '../lib/labels'
import { draftText, honourSeasons, honours, isTradedPart, isTradedTotal } from '../lib/players'
import { isPlayerId, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

// lo que comparten una temporada y la carrera (la API los da con los mismos nombres): sus columnas sirven para las dos
type StatLine = Omit<PlayerCareer, 'season_type' | 'n_seasons'>
type Stat = keyof StatLine
type View = 'per_game' | 'totals'

const stat = (key: string, field: Stat, label: string, title: string, format: (x: number | null) => string = num):
  Column<StatLine> => ({ key, label, title, numeric: true, value: (s) => s[field], render: (s) => format(s[field]) })
const shot = (key: Stat, att: Stat, label: string, title: string): Column<StatLine> => ({
  key, label, title, numeric: true, value: (s) => s[key] ?? s[att], render: (s) => shots(s[key], s[att]) })
const percentages = (made: 'fg' | 'fg3' | 'ft', label: string, title: string) =>
  stat(`${made}_pct`, `${made}_pct`, label, title, pct)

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
]

const games = [stat('g', 'g', 'PJ', 'Partidos jugados', int), stat('gs', 'gs', 'TIT', 'Partidos de titular', int)]

const statColumns: Record<View, Column<StatLine>[]> = {
  per_game: [
    ...games,
    stat('mp', 'mp_per_g', 'MIN', 'Minutos por partido'),
    stat('pts', 'pts_per_g', 'PTS', 'Puntos por partido'),
    stat('trb', 'trb_per_g', 'REB', 'Rebotes por partido'),
    stat('ast', 'ast_per_g', 'AST', 'Asistencias por partido'),
    stat('stl', 'stl_per_g', 'ROB', 'Robos por partido'),
    stat('blk', 'blk_per_g', 'TAP', 'Tapones por partido'),
    percentages('fg', 'TC%', 'Porcentaje de tiros de campo'),
    percentages('fg3', 'T3%', 'Porcentaje de triples'),
    percentages('ft', 'TL%', 'Porcentaje de tiros libres'),
    stat('ts_pct', 'ts_pct', 'TS%', 'Porcentaje de tiro verdadero (true shooting)', pct),
    stat('per', 'per', 'PER', 'Player Efficiency Rating'),
    stat('ws', 'ws', 'WS', 'Win Shares'),
    stat('bpm', 'bpm', 'BPM', 'Box Plus/Minus'),
    stat('vorp', 'vorp', 'VORP', 'Value Over Replacement Player'),
  ],
  totals: [
    ...games,
    stat('mp', 'mp', 'MIN', 'Minutos', int),
    shot('fg', 'fga', 'TC', 'Tiros de campo: anotados-intentados'),
    percentages('fg', 'TC%', 'Porcentaje de tiros de campo'),
    shot('fg3', 'fg3a', 'T3', 'Triples: anotados-intentados'),
    percentages('fg3', 'T3%', 'Porcentaje de triples'),
    shot('ft', 'fta', 'TL', 'Tiros libres: anotados-intentados'),
    percentages('ft', 'TL%', 'Porcentaje de tiros libres'),
    stat('trb', 'trb', 'REB', 'Rebotes', int),
    stat('ast', 'ast', 'AST', 'Asistencias', int),
    stat('stl', 'stl', 'ROB', 'Robos', int),
    stat('blk', 'blk', 'TAP', 'Tapones', int),
    stat('tov', 'tov', 'PÉR', 'Pérdidas', int),
    stat('pf', 'pf', 'FP', 'Faltas personales', int),
    stat('pts', 'pts', 'PTS', 'Puntos', int),
  ],
}

// la tabla entera de cada vista: la temporada y el equipo, y luego sus estadísticas
const tableColumns: Record<View, Column<PlayerSeason>[]> = {
  per_game: [...seasonColumns, ...statColumns.per_game],
  totals: [...seasonColumns, ...statColumns.totals],
}

/** Fila de la carrera al pie de la tabla, por clave de columna: con las mismas columnas que cada temporada. */
function careerRow(columns: Column<StatLine>[], c: PlayerCareer): Partial<Record<string, ReactNode>> {
  return {
    season: 'Carrera',
    team: `${c.n_seasons} ${c.n_seasons === 1 ? 'temporada' : 'temporadas'}`,
    ...Object.fromEntries(columns.map((col) => [col.key, col.render?.(c)])),
  }
}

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
  const [view, setView] = useState<View>('per_game')
  const rows = p.seasons.filter((s) => s.season_type === type)
  const careerLine = p.career.find((c) => c.season_type === type)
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
          <div className="section-controls">
            {hasRegular && hasPlayoffs && (
              <Segmented label="Tipo de temporada" value={type} onChange={setType}
                options={[{ key: 'regular', label: 'Temporada regular' }, { key: 'playoffs', label: 'Playoffs' }]} />
            )}
            {careerLine && (
              <Segmented label="Estadísticas" value={view} onChange={setView}
                options={[{ key: 'per_game', label: 'Promedios' }, { key: 'totals', label: 'Totales' }]} />
            )}
          </div>
        </div>
        <p className="section-note">
          {view === 'per_game' ? 'Promedios por partido.' : 'Totales de cada temporada.'} Los traspasados tienen una
          fila con el total de la temporada y otra por equipo.
          {careerLine && (
            <>
              {' '}En la carrera (solo NBA y BAA), cada dato cuenta solo las temporadas en las que se registró (los robos y
              los tapones, desde 1973-74)
              {view === 'per_game'
                ? '; el PER y el BPM son la media de sus temporadas ponderada por minutos, y los WS y el VORP, la suma.'
                : '.'}
            </>
          )}
        </p>
        <StatTable caption={`${type === 'regular' ? 'Temporada regular' : 'Playoffs'}${view === 'totals' ? ', totales' : ''}`}
          hideCaption columns={tableColumns[view]} rows={rows} sortable={false}
          rowKey={(s) => `${s.season}-${s.season_type}-${s.stint}`}
          rowClassName={(s) => (isTradedTotal(s) ? 'total-row' : isTradedPart(s) ? 'sub-row' : undefined)}
          footer={careerLine && careerRow(statColumns[view], careerLine)} />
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
