import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { PlayoffBracket, Series, SeriesOdds, SeriesPlayer, SeriesPlayers } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { day, int, num, pct, prob, seasonLabel, signed } from '../lib/format'
import { shotsPerGame } from '../lib/games'
import { roundLabel } from '../lib/labels'
import { seriesRows, type SeriesRow } from '../lib/playoffs'
import { parseSeason, to } from '../lib/routes'
import { isEmptyValue } from '../lib/text'
import { useTitle } from '../lib/useTitle'

// La frontera de la API (TEAM_ZERO_IS_DATA_SINCE en src/api/routes/playoffs.py): antes, la fuente pone a veces 0 en
// lo que no registró, y la API solo lo detecta cuando es todo un equipo en un partido
const TEAM_ZERO_IS_DATA_SINCE = 1983

function columns(s: Series, season: number, odds: SeriesOdds | null): Column<SeriesRow>[] {
  const team = (abbr: string | null, won: boolean) => (
    <span className={won ? 'strong' : undefined}><TeamLink abbr={abbr} season={season} /></span>
  )
  const before = new Map(odds?.games.map((g) => [g.game_id, g.p_winner]) ?? [])
  const chance: Column<SeriesRow>[] = odds && odds.games.some((g) => g.p_winner !== null) ? [{
    key: 'odds', label: `Prob. ${s.winner_abbr}`, numeric: true, value: (g) => before.get(g.game_id) ?? null,
    title: `Probabilidad de que ${s.winner_abbr} ganara la serie antes de este partido, según el simulador`,
    // antes de un partido la serie sigue abierta: un 0 o un 1 de las simulaciones no es seguro
    render: (g) => prob(before.get(g.game_id), true),
  }] : []
  return [
    { key: 'n', label: 'Partido', numeric: true, value: (g) => g.number },
    { key: 'date', label: 'Fecha', value: (g) => g.game_date,
      render: (g) => <Link to={to.day(g.game_date)}>{day(g.game_date)}</Link> },
    { key: 'away', label: 'Visitante', value: (g) => g.away.team_abbr,
      render: (g) => team(g.away.team_abbr, g.winner === g.away.team_abbr) },
    { key: 'score', label: 'Resultado', value: (g) => g.away.pts,
      render: (g) => <Link to={to.game(g.game_id)}>{g.away.pts ?? '—'} - {g.home.pts ?? '—'}</Link> },
    { key: 'home', label: 'Local', value: (g) => g.home.team_abbr,
      render: (g) => team(g.home.team_abbr, g.winner === g.home.team_abbr) },
    { key: 'standing', label: 'Serie', title: 'Marcador de la serie tras el partido', value: (g) => g.standing },
    ...chance,
  ]
}

type Average = { [K in keyof SeriesPlayer]: K extends `${string}_per_g` ? K : never }[keyof SeriesPlayer]
type Percent = 'fg_pct' | 'fg3_pct' | 'ft_pct'

const avg = (key: Average, label: string, title: string): Column<SeriesPlayer> => ({
  key, label, title: `${title} por partido`, numeric: true, value: (p) => p[key], render: (p) => num(p[key]),
})
const shot = (key: string, made: Average, att: Average, label: string, title: string): Column<SeriesPlayer> => ({
  key, label, title: `${title} por partido: anotados-intentados`, numeric: true, value: (p) => p[made] ?? p[att],
  render: (p) => shotsPerGame(p[made], p[att]),
})
const percent = (key: Percent, label: string, title: string): Column<SeriesPlayer> => ({
  key, label, title: `Porcentaje de ${title} en la serie`, numeric: true, value: (p) => p[key], render: (p) => pct(p[key]),
})

// promedios por partido jugado, en el orden del box score de un partido (con cada porcentaje tras sus tiros)
const playerColumns: Column<SeriesPlayer>[] = [
  { key: 'player', label: 'Jugador', value: (p) => p.player_name,
    render: (p) => <PlayerLink id={p.player_id} name={p.player_name} /> },
  { key: 'g', label: 'PJ', title: 'Partidos jugados en la serie', numeric: true, value: (p) => p.g, render: (p) => int(p.g) },
  avg('mp_per_g', 'MIN', 'Minutos'),
  avg('pts_per_g', 'PTS', 'Puntos'),
  shot('fg', 'fg_per_g', 'fga_per_g', 'TC', 'Tiros de campo'),
  percent('fg_pct', 'TC%', 'tiros de campo'),
  shot('fg3', 'fg3_per_g', 'fg3a_per_g', 'T3', 'Triples'),
  percent('fg3_pct', 'T3%', 'triples'),
  shot('ft', 'ft_per_g', 'fta_per_g', 'TL', 'Tiros libres'),
  percent('ft_pct', 'TL%', 'tiros libres'),
  avg('orb_per_g', 'RO', 'Rebotes ofensivos'),
  avg('drb_per_g', 'RD', 'Rebotes defensivos'),
  avg('trb_per_g', 'REB', 'Rebotes'),
  avg('ast_per_g', 'AST', 'Asistencias'),
  avg('stl_per_g', 'ROB', 'Robos'),
  avg('blk_per_g', 'TAP', 'Tapones'),
  avg('tov_per_g', 'PÉR', 'Pérdidas'),
  avg('pf_per_g', 'FP', 'Faltas personales'),
  { key: 'pm', label: '+/-', title: 'Diferencia de puntos por partido con el jugador en pista', numeric: true,
    value: (p) => p.plus_minus_per_g, render: (p) => signed(p.plus_minus_per_g) },
]

function PlayerAverages({ data, season }: { data: SeriesPlayers; season: number }) {
  const withBox = data.teams.filter((t) => t.players.length > 0)
  if (withBox.length === 0) return <p className="status empty">No hay estadísticas de jugadores de esta serie.</p>
  // equipos con box score de solo una parte de la serie, y el que no tiene de ninguno de sus partidos
  const partial = data.teams.filter((t) => t.games_with_box > 0 && t.games_with_box < data.games)
  const missing = data.teams.filter((t) => t.games_with_box === 0)
  // las mismas columnas en las dos tablas: las que tienen algún dato en cualquiera de los dos equipos
  const players = withBox.flatMap((t) => t.players)
  const columns = playerColumns.filter((c) => players.some((p) => !isEmptyValue(c.value(p))))
  return (
    <>
      <p className="section-note">
        Promedios por partido jugado; los porcentajes, sobre el total de la serie. Una raya: el dato no consta en
        alguno de sus partidos o, en los porcentajes, no hubo intentos.
        {data.season < TEAM_ZERO_IS_DATA_SINCE &&
          <> Antes de 1983 la fuente a veces pone 0 en lo que no registró: algún 0 puede ser un dato que falta.</>}
        {partial.length > 0 && <> Solo hay estadísticas de jugadores {partial.map((t) =>
          `de ${t.team_abbr} en ${t.games_with_box} de los ${data.games} partidos`).join(' y ')}.</>}
        {missing.length > 0 && <> No hay estadísticas de jugadores de {missing.map((t) => t.team_abbr).join(' ni de ')}.</>}
      </p>
      {withBox.map((t) => (
        <StatTable key={t.franchise_id} caption={<>Promedios · <TeamLink abbr={t.team_abbr} season={season} /></>}
          columns={columns} rows={t.players} rowKey={(p) => String(p.nba_person_id)} hideEmptyColumns={false} />
      ))}
    </>
  )
}

function SeriesPlayersSection({ seriesId, season }: { seriesId: string; season: number }) {
  const state = useApi<SeriesPlayers>(endpoints.seriesPlayers(seriesId))
  return (
    <section aria-labelledby="promedios">
      <h2 id="promedios">Promedios por jugador</h2>
      <Async state={state}>{(data) => <PlayerAverages data={data} season={season} />}</Async>
    </section>
  )
}

function SeriesView({ s, season }: { s: Series; season: number }) {
  const rows = seriesRows(s)
  // la liguilla de 1954 no tiene probabilidad por enfrentamiento; sin simulación (1946-47), sin columna
  const oddsState = useApi<SeriesOdds>(s.stage === 'knockout' && rows.length > 0 ? endpoints.seriesOdds(s.series_id) : null)
  const odds = oddsState.status === 'success' ? oddsState.data : null
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <Link to={to.playoffs(season)}>Playoffs {seasonLabel(season)}</Link> · {roundLabel(s.round_name)}
        </p>
        <h1>
          <TeamLink abbr={s.winner_abbr} season={season} /> {s.series_result ?? ''}{' '}
          <TeamLink abbr={s.loser_abbr} season={season} />
        </h1>
        <p className="muted">
          {s.stage === 'round_robin' ? 'Enfrentamiento de la liguilla' : `${s.winner_abbr} ganó la serie`}
          {s.start_date && s.end_date && <> · del {day(s.start_date)} al {day(s.end_date)}</>}
        </p>
      </header>
      {rows.length === 0
        ? <p className="status empty">No constan los partidos de esta serie.</p>
        : <StatTable caption="Partidos de la serie" columns={columns(s, season, odds)} rows={rows} sortable={false}
          rowKey={(g) => g.game_id} />}
      {odds && rows.length > 0 && odds.games.some((g) => g.p_winner !== null) && (
        <p className="section-note">
          Prob. {s.winner_abbr}: la que le daba el simulador de ganar la serie antes de cada partido, en{' '}
          {int(odds.n_sims)} simulaciones con los resultados hasta el día anterior (modelo {odds.model_version}). Si
          la ganó en todas o en ninguna, &gt;99,9 % o &lt;0,1 %: la serie aún no estaba decidida.{' '}
          <Link to={to.playoffs(season)}>Probabilidades de todos los equipos</Link>
        </p>
      )}
      <SeriesPlayersSection seriesId={s.series_id} season={season} />
    </>
  )
}

export function SeriesPage() {
  const params = useParams()
  const season = parseSeason(params.season)
  const seriesId = params.seriesId ?? ''
  const state = useApi<PlayoffBracket>(season ? endpoints.playoffs(season) : null)
  const series = state.status === 'success' ? state.data.series.find((s) => s.series_id === seriesId) : undefined
  useTitle(series && season ? `${series.winner_abbr}-${series.loser_abbr}, ${roundLabel(series.round_name)} ${seasonLabel(season)}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'La temporada tiene que ser un año entre 1947 y 2100.')} />
  return (
    <Async state={state}>
      {() => (series
        ? <SeriesView s={series} season={season} />
        : <ErrorView error={new ApiError(404, `No existe la serie ${seriesId} en la temporada ${seasonLabel(season)}.`)} />)}
    </Async>
  )
}
