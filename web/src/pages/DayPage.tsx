import { Link, useNavigate, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { GameDays, GameSummary, Page } from '../api/types.gen'
import { useApi, type ApiState } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { SeasonLink, TeamLink } from '../components/links'
import { day, isIsoDay, longDay } from '../lib/format'
import { gameTag, winnerSide } from '../lib/games'
import { to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

function TeamRow({ abbr, pts, won, season }: { abbr: string | null; pts: number | null; won: boolean;
  season: number }) {
  return (
    <div className={won ? 'score-row winner' : 'score-row'}>
      <span className="score-team"><TeamLink abbr={abbr} season={season} /></span>
      <span className="score-pts">{pts ?? '—'}</span>
    </div>
  )
}

function GameCard({ game }: { game: GameSummary }) {
  const { home, away } = game
  const winner = winnerSide(game)
  // un partido normal de la regular no lleva etiqueta: solo los de playoffs, play-in o especiales (Copa, Londres…)
  const plain = game.season_type === 'regular' && !game.game_label
  return (
    <article className="card game-card">
      {!plain && <p className="game-tag">{gameTag(game)}</p>}
      <TeamRow abbr={away.team_abbr} pts={away.pts} won={winner === 'away'} season={game.season} />
      <TeamRow abbr={home.team_abbr} pts={home.pts} won={winner === 'home'} season={game.season} />
      <p className="game-links">
        <Link to={to.game(game.game_id)} aria-label={`Box score: ${away.team_abbr} en ${home.team_abbr}`}>Box score</Link>
        {game.series_id && <Link to={to.series(game.season, game.series_id)}>Serie</Link>}
      </p>
    </article>
  )
}

const FIRST_DAY = '1946-11-01'  // primera jornada de la BAA

/**
 * Salto a otro día. Navega al enviar (botón «Ir» o Enter), no en cada cambio: al teclear la fecha por partes, cada
 * paso intermedio ya es una fecha válida y la página cambiaría antes de terminar de escribirla.
 */
function DatePicker({ date }: { date: string }) {
  const navigate = useNavigate()
  return (
    <form className="date-picker" onSubmit={(e) => {
      e.preventDefault()
      const value = new FormData(e.currentTarget).get('date')
      if (typeof value === 'string' && isIsoDay(value) && value >= FIRST_DAY && value !== date) navigate(to.day(value))
    }}>
      <label>
        <span className="visually-hidden">Ir a otro día</span>
        <input type="date" name="date" defaultValue={date} min={FIRST_DAY} required />
      </label>
      <button type="submit" className="button secondary">Ir</button>
    </form>
  )
}

function DayNav({ date, state }: { date: string; state: ApiState<GameDays> }) {
  const days = state.status === 'success' ? state.data : null
  return (
    <>
      <nav className="pager day-nav" aria-label="Otros días">
        {days?.previous ? <Link to={to.day(days.previous)} rel="prev">← {day(days.previous)}</Link> : <span />}
        <DatePicker date={date} />
        {days?.next ? <Link to={to.day(days.next)} rel="next">{day(days.next)} →</Link> : <span />}
      </nav>
      {state.status === 'error' && (
        <p className="muted" role="status">
          No se han podido cargar el día anterior y el siguiente con partidos: elige otro día con el selector.
        </p>
      )}
    </>
  )
}

export function DayPage() {
  const { date = '' } = useParams()
  const valid = isIsoDay(date)
  const state = useApi<Page<GameSummary>>(valid ? endpoints.games(date) : null)
  const days = useApi<GameDays>(valid ? endpoints.adjacentDays(date) : null)
  const hasNeighbours = days.status === 'success' && (days.data.previous !== null || days.data.next !== null)
  useTitle(valid ? longDay(date) : null)
  if (!valid) return <ErrorView error={new ApiError(404, 'La fecha tiene que ir en formato AAAA-MM-DD.')} />
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Partidos del día</p>
        <h1>{longDay(date)}</h1>
      </header>
      <DayNav date={date} state={days} />
      <Async state={state}>
        {(page) => {
          if (page.items.length === 0) {
            return (
              <p className="status empty">
                No hay partidos registrados este día.
                {hasNeighbours && ' Las flechas llevan al día con partidos más cercano.'}
              </p>
            )
          }
          const seasons = [...new Set(page.items.map((g) => g.season))]
          return (
            <>
              <p className="muted">
                {page.total} {page.total === 1 ? 'partido' : 'partidos'} · temporada{' '}
                {seasons.map((s, i) => <span key={s}>{i > 0 && ', '}<SeasonLink season={s} /></span>)}
              </p>
              <div className="game-grid">
                {page.items.map((g) => <GameCard key={g.game_id} game={g} />)}
              </div>
            </>
          )
        }}
      </Async>
    </>
  )
}
