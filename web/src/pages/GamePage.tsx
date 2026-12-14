import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { Absence, GameDetail, PlayerBox, TeamBox } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, SeasonLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { clock, day, int, longDay, pct, signed } from '../lib/format'
import { BOX_STATS, ratio, shots, winnerSide, withPlayerTotals } from '../lib/games'
import { absenceCategoryLabel, absenceStatusLabel, seasonTypeLabel } from '../lib/labels'
import { isGameId, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

type Line = PlayerBox | TeamBox

// columnas comunes al box score de jugadores y a los totales de equipo
function boxColumns<R extends Line>(): Column<R>[] {
  const count = (key: keyof Line & string, label: string, title: string): Column<R> => ({
    key, label, title, numeric: true, value: (r) => r[key] as number | null, render: (r) => int(r[key] as number | null),
  })
  const shot = (key: string, made: 'fg' | 'fg3' | 'ft', att: 'fga' | 'fg3a' | 'fta', label: string,
    title: string): Column<R> => ({
    key, label, title, numeric: true, value: (r) => r[made] ?? r[att], render: (r) => shots(r[made], r[att]),
  })
  return [
    count('pts', 'PTS', 'Puntos'),
    shot('fg', 'fg', 'fga', 'TC', 'Tiros de campo: anotados-intentados'),
    shot('fg3', 'fg3', 'fg3a', 'T3', 'Triples: anotados-intentados'),
    shot('ft', 'ft', 'fta', 'TL', 'Tiros libres: anotados-intentados'),
    count('orb', 'RO', 'Rebotes ofensivos'),
    count('drb', 'RD', 'Rebotes defensivos'),
    count('trb', 'REB', 'Rebotes'),
    count('ast', 'AST', 'Asistencias'),
    count('stl', 'ROB', 'Robos'),
    count('blk', 'TAP', 'Tapones'),
    count('tov', 'PÉR', 'Pérdidas'),
    count('pf', 'FP', 'Faltas personales'),
  ]
}

const playerColumns: Column<PlayerBox>[] = [
  { key: 'player', label: 'Jugador', value: (p) => p.player_name, render: (p) => (
    <>
      <PlayerLink id={p.player_id} name={p.player_name} />
      {p.starter && (
        <><span className="starter" title="Titular" aria-hidden="true">T</span><span className="visually-hidden"> (titular)</span></>
      )}
    </>
  ) },
  { key: 'min', label: 'MIN', title: 'Minutos', numeric: true, value: (p) => p.minutes, render: (p) => clock(p.minutes) },
  ...boxColumns<PlayerBox>(),
  { key: 'pm', label: '+/-', title: 'Diferencia de puntos con el jugador en pista', numeric: true,
    value: (p) => p.plus_minus, render: (p) => signed(p.plus_minus, 0) },
]

const teamColumns = (season: number): Column<TeamBox>[] => [
  { key: 'team', label: 'Equipo', value: (t) => t.team_abbr,
    render: (t) => <><TeamLink abbr={t.team_abbr} season={season} /> <span className="muted">{t.is_home ? 'local' : 'visitante'}</span></> },
  ...boxColumns<TeamBox>(),
  { key: 'fg_pct', label: 'TC%', title: 'Porcentaje de tiros de campo', numeric: true,
    value: (t) => ratio(t.fg, t.fga), render: (t) => pct(ratio(t.fg, t.fga)) },
  { key: 'fg3_pct', label: 'T3%', title: 'Porcentaje de triples', numeric: true,
    value: (t) => ratio(t.fg3, t.fg3a), render: (t) => pct(ratio(t.fg3, t.fg3a)) },
  { key: 'ft_pct', label: 'TL%', title: 'Porcentaje de tiros libres', numeric: true,
    value: (t) => ratio(t.ft, t.fta), render: (t) => pct(ratio(t.ft, t.fta)) },
]

/** Fila de totales del box score de un equipo, por clave de columna. */
function totals(team: TeamBox | undefined): Partial<Record<string, string>> | undefined {
  if (!team) return undefined
  return {
    player: 'Total del equipo', pts: int(team.pts), fg: shots(team.fg, team.fga),
    fg3: shots(team.fg3, team.fg3a), ft: shots(team.ft, team.fta), orb: int(team.orb),
    drb: int(team.drb), trb: int(team.trb), ast: int(team.ast), stl: int(team.stl), blk: int(team.blk),
    tov: int(team.tov), pf: int(team.pf),
  }
}

function Absences({ absences, season }: { absences: Absence[]; season: number }) {
  // sin equipo conocido: un grupo propio, sin enlace (TeamLink pinta la raya)
  const teams = [...new Set(absences.map((a) => a.team_abbr))]
  return (
    <section aria-labelledby="bajas">
      <h2 id="bajas">Bajas</h2>
      <div className="absences">
        {teams.map((team) => (
          <div key={team ?? ''} className="card">
            <h3><TeamLink abbr={team} season={season} /></h3>
            <ul className="absence-list">
              {absences.filter((a) => a.team_abbr === team).map((a) => (
                <li key={a.nba_person_id}>
                  <PlayerLink id={a.player_id} name={a.player_name} />
                  <span className="absence-why">
                    {absenceStatusLabel(a.status)} · {absenceCategoryLabel(a.category)}
                    {a.reason && <span className="muted" lang="en"> ({a.reason})</span>}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  )
}

function Scoreboard({ g }: { g: GameDetail }) {
  const winner = winnerSide(g)
  const side = (abbr: string | null, pts: number | null, won: boolean, where: string) => (
    <div className={won ? 'scoreboard-team winner' : 'scoreboard-team'}>
      <span className="scoreboard-abbr"><TeamLink abbr={abbr} season={g.season} /></span>
      <span className="scoreboard-where">{where}</span>
      <span className="scoreboard-pts">{pts ?? '—'}</span>
    </div>
  )
  return (
    <div className="scoreboard" role="group"
      aria-label={`Marcador: ${g.away.team_abbr} ${g.away.pts ?? ''}, ${g.home.team_abbr} ${g.home.pts ?? ''}`}>
      {side(g.away.team_abbr, g.away.pts, winner === 'away', 'Visitante')}
      <span className="scoreboard-at" aria-hidden="true">@</span>
      {side(g.home.team_abbr, g.home.pts, winner === 'home', 'Local')}
    </div>
  )
}

function GameView({ g }: { g: GameDetail }) {
  const sides = [g.away, g.home]
  const completed = g.teams.map((t) =>
    withPlayerTotals(t, g.players.filter((p) => p.franchise_id === t.franchise_id), g.season))
  const teams = completed.map((c) => c.team)
  const filled = [...new Set(completed.flatMap((c) => c.filled))]
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <SeasonLink season={g.season} /> · {seasonTypeLabel(g.season_type)}
          {g.series_id && (
            <> · <Link to={to.series(g.season, g.series_id)}>
              {g.series_game_number ? `Partido ${g.series_game_number} de la serie` : 'Ver la serie'}
            </Link></>
          )}
          {!g.series_id && g.season_type === 'regular' && g.game_label && <> · {g.game_label}</>}
        </p>
        <h1 className="visually-hidden">{g.away.team_abbr} en {g.home.team_abbr}, {day(g.game_date)}</h1>
        <Scoreboard g={g} />
        <p className="muted center">
          <Link to={to.day(g.game_date)}>{longDay(g.game_date)}</Link>
          {g.attendance !== null && <> · {int(g.attendance)} espectadores</>}
        </p>
      </header>
      {teams.length > 0 && (
        <StatTable caption="Estadísticas de equipo" columns={teamColumns(g.season)} rows={teams}
          rowKey={(t) => String(t.franchise_id)} sortable={false} />
      )}
      {filled.length > 0 && (
        <p className="section-note">
          La fuente no trae algunos totales de equipo ({filled.map((k) => BOX_STATS[k]).join(', ')}): se calculan
          sumando a los jugadores.{filled.includes('tov') && ' Las pérdidas no incluyen las de equipo.'}
        </p>
      )}
      {g.players.length === 0 && <p className="status empty">No hay estadísticas de jugadores de este partido.</p>}
      {sides.map((side) => {
        const players = g.players.filter((p) => p.franchise_id === side.franchise_id)
        if (players.length === 0) return null
        return (
          <StatTable key={side.franchise_id} caption={<>Box score · <TeamLink abbr={side.team_abbr} season={g.season} /></>}
            columns={playerColumns} rows={players} rowKey={(p) => String(p.nba_person_id)}
            footer={totals(teams.find((t) => t.franchise_id === side.franchise_id))} />
        )
      })}
      {g.absences.length > 0 && <Absences absences={g.absences} season={g.season} />}
    </>
  )
}

export function GamePage() {
  const { gameId = '' } = useParams()
  const valid = isGameId(gameId)
  const state = useApi<GameDetail>(valid ? endpoints.game(gameId) : null)
  const g = state.status === 'success' ? state.data : null
  useTitle(g ? `${g.away.team_abbr} ${g.away.pts ?? ''} - ${g.home.pts ?? ''} ${g.home.team_abbr}, ${day(g.game_date)}` : null)
  if (!valid) return <ErrorView error={new ApiError(404, 'El partido se identifica con su ID de la NBA: 10 cifras, como 0041500407.')} />
  return <Async state={state}>{(game) => <GameView g={game} />}</Async>
}
