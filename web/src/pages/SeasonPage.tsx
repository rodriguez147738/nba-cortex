import { Fragment } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { AwardWinner, LeadersPage, Page, SeasonDetail, Standing } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PlayerLink, TeamLink } from '../components/links'
import { SeasonPager } from '../components/SeasonPager'
import { StatTable, type Column } from '../components/StatTable'
import { AWARD_CODES, ROY_NOTE, ROY_OFFICIAL_SINCE, winnersBySeason } from '../lib/awards'
import { int, num, ordinal, pct, seasonLabel, signed } from '../lib/format'
import { awardLabel, eraNote, STATS } from '../lib/labels'
import { parseSeason, to } from '../lib/routes'
import { standingGroups, teamsWithoutRecord } from '../lib/teams'
import { useTitle } from '../lib/useTitle'

function standingColumns(season: number, byConference: boolean): Column<Standing>[] {
  return [
    { key: 'team', label: 'Equipo', value: (t) => t.team_name,
      render: (t) => <TeamLink abbr={t.team_abbr} season={season}>{t.team_name}</TeamLink> },
    { key: 'rank', label: 'Pto.', title: `Puesto en la ${byConference ? 'conferencia' : 'división'}, con los desempates`,
      numeric: true, value: (t) => (byConference ? t.conference_rank : t.division_rank),
      render: (t) => ordinal(byConference ? t.conference_rank : t.division_rank) },
    { key: 'w', label: 'V', title: 'Victorias', numeric: true, value: (t) => t.w, render: (t) => int(t.w) },
    { key: 'l', label: 'D', title: 'Derrotas', numeric: true, value: (t) => t.l, render: (t) => int(t.l) },
    { key: 'pct', label: '%V', title: 'Porcentaje de victorias', numeric: true, value: (t) => t.win_pct,
      render: (t) => pct(t.win_pct) },
    { key: 'srs', label: 'SRS', title: 'Simple Rating System: diferencia de puntos ajustada por el calendario',
      numeric: true, value: (t) => t.srs, render: (t) => signed(t.srs, 2) },
    { key: 'league', label: 'Liga', title: 'Puesto en la liga por % de victorias (los empatados lo comparten)', numeric: true, value: (t) => t.league_rank,
      render: (t) => ordinal(t.league_rank) },
    { key: 'po', label: 'PO', title: 'Jugó los playoffs', value: (t) => (t.made_playoffs ? 1 : t.played_play_in ? 0.5 : null),
      render: (t) => (t.made_playoffs ? <span className="badge ok">Playoffs</span>
        : t.played_play_in ? <span className="badge">Play-in</span> : '') },
  ]
}

type CardStat = 'pts' | 'trb' | 'ast'
const REBOUNDS_SINCE = 1951  // los rebotes se registran desde 1950-51

function LeaderCard({ season, stat }: { season: number; stat: CardStat }) {
  const state = useApi<LeadersPage>(endpoints.leaders(season, { stat, limit: 5 }))
  // 422: la estadística no se registraba esa temporada; sin nadie: aún no hay quien llegue al mínimo
  const unrecorded = state.status === 'error' && state.error.status === 422
  if (unrecorded || (state.status === 'success' && state.data.items.length === 0)) return null
  return (
    <section className="card leader-card" aria-label={`Líderes en ${STATS[stat].label.toLowerCase()}`}>
      <h3>{STATS[stat].label} por partido</h3>
      {state.status === 'success' ? (
        <ol>
          {/* value: el puesto de la API, para que los empatados lo compartan (1, 2, 2, 4) */}
          {state.data.items.map((l) => (
            <li key={l.player_id} value={l.rank}>
              <PlayerLink id={l.player_id} name={l.player_name} />
              <span className="leader-value">{num(l.value, 1)}</span>
            </li>
          ))}
        </ol>
      ) : state.status === 'error' ? (
        <p className="muted" role="status">No se han podido cargar los líderes.</p>
      ) : <p className="muted">Cargando…</p>}
      <Link className="more" to={to.leaders(season, `?stat=${stat}`)}>Ver todos</Link>
    </section>
  )
}

/** Ganadores de los premios de una temporada terminada (la misma petición que la página de premios). */
function SeasonAwards({ season }: { season: number }) {
  const state = useApi<Page<AwardWinner>>(endpoints.awardWinners())
  const won = state.status === 'success' ? winnersBySeason(state.data.items).get(season) : undefined
  if (state.status === 'loading' || (state.status === 'success' && !won)) return null
  return (
    <section aria-labelledby="premios">
      <h2 id="premios">Premios</h2>
      {/* lista de definiciones: el premio (dt) y su ganador, o los dos si empataron (dd) */}
      {won ? (
        <dl className="season-awards">
          {AWARD_CODES.filter((code) => won.has(code)).map((code) => (
            <div key={code} className="card">
              <dt>{awardLabel(code)}</dt>
              {won.get(code)?.map((w) => (
                <dd key={w.player_id}>
                  <strong><PlayerLink id={w.player_id} name={w.player_name} /></strong>
                  {w.teams.length > 0 && (
                    <span className="muted"> · {w.teams.map((t, i) => (
                      <Fragment key={t}>{i > 0 && ', '}<TeamLink abbr={t} season={season} /></Fragment>))}
                    </span>
                  )}
                </dd>
              ))}
            </div>
          ))}
        </dl>
      ) : <p className="muted" role="status">No se han podido cargar los premios.</p>}
      {won?.has('roy') && season < ROY_OFFICIAL_SINCE && <p className="section-note">{ROY_NOTE}</p>}
      <p><Link className="more" to={to.awards()}>Todos los campeones y premios</Link></p>
    </section>
  )
}

function SeasonView({ s }: { s: SeasonDetail }) {
  const groups = standingGroups(s.standings)
  const missing = teamsWithoutRecord(s.standings)
  const byConference = s.standings.some((t) => t.conference)
  const columns = standingColumns(s.season, byConference)
  const cards: CardStat[] = s.season < REBOUNDS_SINCE ? ['pts', 'ast'] : ['pts', 'trb', 'ast']
  const ranked = s.standings.some((t) => t.league_rank !== null)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">{s.league} · {s.n_teams} equipos</p>
        <h1>Temporada {seasonLabel(s.season)}</h1>
        <p className="muted">{eraNote(s.era, s.era_name)}</p>
        {s.season_complete && s.champion_abbr ? (
          <p className="champion-line">
            Campeón: <strong><TeamLink abbr={s.champion_abbr} season={s.season} /></strong>
            {s.runner_up_abbr && <> · final {s.finals_result ?? ''} contra <TeamLink abbr={s.runner_up_abbr} season={s.season} /></>}
          </p>
        ) : <p><span className="badge live">En curso</span> Los datos llegan hasta el último día descargado.</p>}
        <p className="actions">
          <Link className="button" to={to.playoffs(s.season)}>Cuadro de playoffs</Link>
          <Link className="button secondary" to={to.leaders(s.season)}>Líderes</Link>
          {/* el draft de ese año se celebra al acabar la temporada */}
          {s.season_complete && <Link className="button secondary" to={to.draft(s.season)}>Draft de {s.season}</Link>}
        </p>
      </header>
      <div className="leader-cards">
        {cards.map((stat) => <LeaderCard key={stat} season={s.season} stat={stat} />)}
      </div>
      {s.season_complete && <SeasonAwards season={s.season} />}
      <h2>Clasificación</h2>
      {ranked && (
        <p className="section-note">
          {byConference
            ? 'Puestos por porcentaje de victorias. En la conferencia, con los desempates oficiales de la NBA '
              + '(enfrentamientos directos, campeón de división, balance en la división y en la conferencia…); el '
              + 'campeón de división es el de cada temporada. '
            : 'Puestos por porcentaje de victorias. En la división, con los desempates de la época. '}
          En la liga, los empatados comparten puesto. No son las cabezas de serie de los playoffs.
        </p>
      )}
      <div className="standings">
        {groups.map((g) => (
          <StatTable key={g.name} caption={g.name} columns={columns} rows={g.teams} rowKey={(t) => t.team_abbr} />
        ))}
      </div>
      {missing.length > 0 && (
        <p className="muted">
          Sin balance en los datos:{' '}
          {missing.map((t, i) => (
            <Fragment key={t.team_abbr}>
              {i > 0 && ', '}
              <TeamLink abbr={t.team_abbr} season={s.season}>{t.team_name}</TeamLink>
            </Fragment>
          ))}.
        </p>
      )}
      <SeasonPager season={s.season} href={to.season} />
    </>
  )
}

export function SeasonPage() {
  const season = parseSeason(useParams().season)
  const state = useApi<SeasonDetail>(season ? endpoints.season(season) : null)
  useTitle(season ? `Temporada ${seasonLabel(season)}` : null)
  if (!season) return <ErrorView error={new ApiError(404, 'La temporada tiene que ser un año entre 1947 y 2100.')} />
  return <Async state={state}>{(s) => <SeasonView s={s} />}</Async>
}
