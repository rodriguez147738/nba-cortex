import { Link } from 'react-router'

import { day, seasonLabel } from '../lib/format'
import { hasStat, isGameHigh, isSeasonHigh, PHASES, SCOPES, type HistoryRecord, type HistoryStat, type Phase, type Scope }
  from '../lib/history'
import { seasonTypeLabel } from '../lib/labels'
import { to } from '../lib/routes'
import { PlayerLink } from './links'

/** Pestañas que son enlaces: cada una es otra página, no un filtro. */
export function LinkTabs({ label, tabs }: { label: string; tabs: { href: string; text: string; active: boolean }[] }) {
  return (
    <nav className="segmented" aria-label={label}>
      {tabs.map((t) => (
        <Link key={t.href} to={t.href} className={t.active ? 'active' : undefined}
          aria-current={t.active ? 'page' : undefined}>{t.text}</Link>
      ))}
    </nav>
  )
}

interface TabsProps {
  phase?: Phase
  scope: Scope
  stat?: HistoryStat
}

/** En toda la carrera | En una temporada | En un partido. Conserva la estadística si también existe en la otra (las victorias, no). */
export function ScopeTabs({ phase, scope, stat }: TabsProps) {
  return <LinkTabs label="Récords de carrera, de una temporada o de un partido" tabs={SCOPES.map((s) => ({
    href: to.history(phase, { scope: s.key, stat: stat && hasStat(s.key, stat) ? stat : undefined }),
    text: s.label, active: s.key === scope,
  }))} />
}

/** Temporada regular | Playoffs. */
export function PhaseTabs({ phase, scope, stat }: TabsProps) {
  return <LinkTabs label="Temporada regular o playoffs" tabs={PHASES.map((p) => ({
    href: to.history(p, { scope, stat }), text: seasonTypeLabel(p), active: p === phase,
  }))} />
}

/** El jugador y, debajo, de qué temporada o partido es la marca, con su enlace. */
export function RecordHolder({ record }: { record: HistoryRecord }) {
  return (
    <>
      <PlayerLink id={record.player_id} name={record.player_name} />
      {isSeasonHigh(record) && (
        <Link className="record-when" to={to.season(record.season)}>
          {seasonLabel(record.season)}, {record.teams.join(' y ')}
        </Link>
      )}
      {isGameHigh(record) && (
        <Link className="record-when" to={to.game(record.game_id)}>
          {day(record.game_date)}, contra {record.opp_team_abbr}
        </Link>
      )}
    </>
  )
}
