import type { CSSProperties } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { PlayoffBracket, Series } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { TeamLink } from '../components/links'
import { day, seasonLabel } from '../lib/format'
import { bracketOrder, rounds } from '../lib/playoffs'
import { parseSeason, to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

function SeriesCard({ s, season, champion }: { s: Series; season: number; champion: string | null }) {
  const isFinal = s.round_name === 'Finals' && s.winner_abbr === champion
  return (
    <li className={isFinal ? 'card series-card final' : 'card series-card'}>
      <div className="series-team winner">
        <TeamLink abbr={s.winner_abbr} season={season} />
        <span className="series-wins">{s.winner_wins ?? ''}</span>
      </div>
      <div className="series-team">
        <TeamLink abbr={s.loser_abbr} season={season} />
        <span className="series-wins">{s.loser_wins ?? ''}</span>
      </div>
      <Link className="series-more" to={to.series(season, s.series_id)}
        aria-label={`Serie ${s.winner_abbr}-${s.loser_abbr}: partidos`}>
        {s.start_date ? `${day(s.start_date)} · ` : ''}{s.games.length} {s.games.length === 1 ? 'partido' : 'partidos'}
      </Link>
    </li>
  )
}

function BracketView({ b }: { b: PlayoffBracket }) {
  const list = bracketOrder(rounds(b.series))
  return (
    <>
      <header className="page-header">
        <p className="eyebrow"><Link to={to.season(b.season)}>Temporada {seasonLabel(b.season)}</Link></p>
        <h1>Playoffs {seasonLabel(b.season)}</h1>
        {b.champion_abbr && (
          <p className="champion-line">Campeón: <strong><TeamLink abbr={b.champion_abbr} season={b.season} /></strong></p>
        )}
        {list.some((r) => r.series.some((s) => s.stage === 'round_robin')) && (
          <p className="muted">
            En 1954 la primera fase fue una liguilla de tres equipos por división: cada fila es un enfrentamiento,
            no una eliminatoria.
          </p>
        )}
      </header>
      {list.length === 0 ? (
        <p className="status empty">
          {b.season_complete ? 'No hay series de playoffs para esta temporada.' : 'Los playoffs de esta temporada aún no han empezado.'}
        </p>
      ) : (
        // se desplaza en horizontal en pantallas estrechas: enfocable con el teclado
        <div className="bracket" style={{ '--rounds': list.length } as CSSProperties} tabIndex={0} role="region"
          aria-label="Cuadro de playoffs">
          {list.map((r) => (
            <section key={r.num} className="bracket-round" aria-labelledby={`ronda-${r.num}`}>
              <h2 id={`ronda-${r.num}`}>{r.name}</h2>
              <ol className="bracket-series">
                {r.series.map((s) => <SeriesCard key={s.series_id} s={s} season={b.season} champion={b.champion_abbr} />)}
              </ol>
            </section>
          ))}
        </div>
      )}
    </>
  )
}

export function PlayoffsPage() {
  const season = parseSeason(useParams().season)
  const state = useApi<PlayoffBracket>(season ? endpoints.playoffs(season) : null)
  useTitle(season ? `Playoffs ${seasonLabel(season)}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'La temporada tiene que ser un año entre 1947 y 2100.')} />
  return <Async state={state}>{(b) => <BracketView b={b} />}</Async>
}
