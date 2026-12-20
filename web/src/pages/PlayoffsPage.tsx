import type { CSSProperties } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { PlayoffBracket, PlayoffOdds, Series, TeamOdds } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView, Loading } from '../components/Async'
import { TeamLink } from '../components/links'
import { StatTable, type Column } from '../components/StatTable'
import { day, int, prob, seasonLabel } from '../lib/format'
import { bracketOrder, cutoffOption, laterCutoffs, oddsHeader, rounds } from '../lib/playoffs'
import { isGameId, parseSeason, to } from '../lib/routes'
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

function oddsColumns(odds: PlayoffOdds, champion: string | null): Column<TeamOdds>[] {
  return [
    { key: 'team', label: 'Equipo', value: (t) => t.team_abbr, render: (t) => (
      <>
        <TeamLink abbr={t.team_abbr} season={odds.season} />
        {t.team_abbr === champion && <span className="muted"> · campeón</span>}
      </>
    ) },
    ...odds.rounds.map((r, i): Column<TeamOdds> => ({
      key: `r${r.depth_from_finals}`, ...oddsHeader(r), numeric: true, value: (t) => t.p_win[i],
      render: (t) => prob(t.p_win[i]),
    })),
  ]
}

function OddsTable({ odds, champion }: { odds: PlayoffOdds; champion: string | null }) {
  return (
    <StatTable caption="Probabilidad de superar cada ronda" hideCaption columns={oddsColumns(odds, champion)}
      rows={odds.teams} rowKey={(t) => t.team_abbr} hideEmptyColumns={false} />
  )
}

/**
 * Aviso, no error de la página, cuando no hay probabilidades: sin simulación de esa temporada (1946-47) o desde ese
 * partido, el mensaje de la API; sin la salida del simulador o mientras se genera (503, con un mensaje para quien
 * mantiene la API), uno para el lector.
 */
function oddsError(error: Error): string {
  return error instanceof ApiError && error.status === 503
    ? 'Las probabilidades del simulador no están disponibles ahora.' : error.message
}

/** Probabilidades del simulador desde el inicio de los playoffs o desde un día (`?desde=<primer partido del día>`). */
function Simulation({ season, champion }: { season: number; champion: string | null }) {
  const [params, setParams] = useSearchParams()
  const desde = params.get('desde')
  const fromGame = desde !== null && isGameId(desde) ? desde : null
  // la del inicio trae los días que se pueden elegir: se queda aunque se elija otro
  const start = useApi<PlayoffOdds>(endpoints.playoffOdds(season))
  const chosen = useApi<PlayoffOdds>(fromGame ? endpoints.playoffOdds(season, fromGame) : null)
  const shown = fromGame ? chosen : start
  if (start.status !== 'success') {
    return (
      <section aria-labelledby="simulacion">
        <h2 id="simulacion">Probabilidades del simulador</h2>
        {start.status !== 'error' ? <Loading /> : <p className="status empty">{oddsError(start.error)}</p>}
      </section>
    )
  }
  const later = laterCutoffs(start.data.cutoffs)
  const selected = cutoffOption(start.data.cutoffs, fromGame, shown.status === 'success' ? shown.data.cutoff_date : null)
  return (
    <section aria-labelledby="simulacion">
      <h2 id="simulacion">Probabilidades del simulador</h2>
      <p className="section-note">
        Probabilidad de superar cada ronda en {int(start.data.n_sims)} simulaciones de los playoffs partido a partido
        (modelo {start.data.model_version}). Desde un día, los resultados de los anteriores quedan fijados. 100 % y 0 %:
        en todas o en ninguna de las simulaciones (una ronda ya ganada, un equipo ya eliminado o uno que no llegó en
        ninguna). Una raya: el equipo entró directamente en una ronda posterior.
      </p>
      <div className="filters">
        <label className="field">
          <span>Simular desde</span>
          <select value={selected} onChange={(e) => setParams(e.target.value ? { desde: e.target.value } : {})}>
            <option value="">el inicio de los playoffs</option>
            {/* un ?desde= que no es ningún día de la lista (de otra temporada, o aún sin saber de qué día es) */}
            {selected !== '' && !later.some((c) => c.game_id === selected) &&
              <option value={selected} disabled>el partido {selected}</option>}
            {later.map((c) => (
              <option key={c.game_id} value={c.game_id}>el {day(c.game_date)}, con lo jugado antes</option>
            ))}
          </select>
        </label>
      </div>
      {shown.status === 'success' ? <OddsTable odds={shown.data} champion={champion} />
        : shown.status === 'error' ? <p className="status empty">{oddsError(shown.error)}</p> : <Loading />}
    </section>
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
      {list.length > 0 && <Simulation season={b.season} champion={b.champion_abbr} />}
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
