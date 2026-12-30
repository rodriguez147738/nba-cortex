import type { FranchiseDetail } from '../api/types.gen'
import { AWARD_CODES, RETIRED_ALL_STAR, RETIRED_ALL_STAR_NOTE, ROY_NOTE, ROY_OFFICIAL_SINCE, SELECTION_KINDS, SELECTION_NAMES,
  type SelectionKind } from '../lib/awards'
import { awardedPlayers, winSeasons, type AwardedPlayer } from '../lib/franchises'
import { awardLabel, lineupLabel } from '../lib/labels'
import { PlayerLink, SeasonList } from './links'
import { StatTable, type Column } from './StatTable'

const playerColumn: Column<AwardedPlayer> = { key: 'player', label: 'Jugador', value: (p) => p.player_name,
  render: (p) => <PlayerLink id={p.player_id} name={p.player_name} /> }
const timesColumn: Column<AwardedPlayer> = { key: 'times', label: 'Veces', numeric: true, value: (p) => p.wins.length,
  render: (p) => <strong>{p.wins.length}</strong> }
const seasonsColumn: Column<AwardedPlayer> = { key: 'seasons', label: 'Temporadas', value: (p) => p.wins[0].season,
  render: (p) => <span className="award-seasons"><SeasonList seasons={winSeasons(p.wins)} /></span> }

const inLineup = (p: AwardedPlayer, team: number) => p.wins.filter((w) => w.team_number === team).length

/** Cuántas veces en cada quinteto: con 0, nada; el tercero se oculta en las listas que no lo tienen. */
const lineupColumns = [1, 2, 3].map((team): Column<AwardedPlayer> => ({
  key: `team${team}`, label: `${team}.º`, title: `Veces en el ${lineupLabel(team).toLowerCase()}`, numeric: true,
  value: (p) => inLineup(p, team) || null, render: (p) => inLineup(p, team) || '',
}))

/** Al quinteto de novatos solo se llega una vez, y en el All-Star no hay quintetos. */
const selectionColumns = (kind: SelectionKind) => [
  playerColumn, ...(kind === 'all_rookie' ? [] : [timesColumn]), ...(kind === 'all_star' ? [] : lineupColumns), seasonsColumn,
]

/** Los premios individuales, los quintetos y los All-Star de los jugadores mientras jugaban en la franquicia. */
export function FranchiseAwards({ f }: { f: FranchiseDetail }) {
  const awards = AWARD_CODES.map((code) => ({ code, players: awardedPlayers(f.awards, code) })).filter((a) => a.players.length > 0)
  const selections = SELECTION_KINDS.map((kind) => ({ kind, players: awardedPlayers(f.awards, kind) }))
    .filter((s) => s.players.length > 0)
  if (f.awards.length === 0) return <p className="status empty">Ningún jugador ganó un premio con este equipo.</p>
  const shared = f.awards.some((a) => a.teams.length > 1)
  const oldRoy = f.awards.some((a) => a.kind === 'roy' && a.season < ROY_OFFICIAL_SINCE)
  const retired = f.awards.some((a) => a.kind === 'all_star' && a.season === RETIRED_ALL_STAR.season
    && a.player_id === RETIRED_ALL_STAR.player_id)
  return (
    <>
      <p className="section-note">
        Lo que ganaron sus jugadores en las temporadas en las que jugaron con el equipo.
        {shared && ' Con dos equipos entre paréntesis: jugó con los dos esa temporada y el premio, que es de la temporada '
          + 'entera, cuenta para ambos.'}
        {' '}El MVP de las Finales y el All-Star cuentan solo para el equipo en el que estaba en ese momento.
        {retired && ` ${RETIRED_ALL_STAR_NOTE}`}
        {oldRoy && ` ${ROY_NOTE}`}
      </p>
      {awards.length > 0 && (
        <section aria-labelledby="premios">
          <h2 id="premios">Premios</h2>
          <div className="leader-cards records-grid">
            {awards.map(({ code, players }) => (
              <section key={code} className="card leader-card" aria-label={awardLabel(code)}>
                <h3>{awardLabel(code)}</h3>
                <ul className="award-list">
                  {players.map((p) => (
                    <li key={p.player_id}>
                      {p.wins.length > 1 && <span className="leader-value">{p.wins.length}×</span>}
                      <PlayerLink id={p.player_id} name={p.player_name} />
                      <span className="record-when"><SeasonList seasons={winSeasons(p.wins)} /></span>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </section>
      )}
      {selections.map(({ kind, players }) => (
        <section key={kind} aria-labelledby={kind}>
          <h2 id={kind}>{SELECTION_NAMES[kind]}</h2>
          <StatTable caption={SELECTION_NAMES[kind]} hideCaption columns={selectionColumns(kind)} rows={players}
            rowKey={(p) => p.player_id} />
        </section>
      ))}
    </>
  )
}
