import { Link, useSearchParams } from 'react-router'

import { endpoints } from '../api/client'
import type { CareerLeadersSummary, GameHighsSummary, SeasonHighsSummary } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async } from '../components/Async'
import { RecordHolder, ScopeTabs } from '../components/History'
import { HISTORY_STATS, PHASES, phaseLabel, readHistoryQuery, recordKey, recordValue, SCOPE_STATS, type HistoryRecord,
  type Phase, type Scope } from '../lib/history'
import { to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

/** Una de las dos columnas: el número 1 de la historia en cada estadística principal (los cinco primeros, si empatan). */
function PhaseColumn({ phase, scope }: { phase: Phase; scope: Scope }) {
  const state = useApi<CareerLeadersSummary | SeasonHighsSummary | GameHighsSummary>(endpoints.historySummary(scope, phase))
  return (
    <section className="card records-column" aria-labelledby={`records-${phase}`}>
      <h2 id={`records-${phase}`}><Link to={to.history(phase, { scope })}>Récords en {phaseLabel(phase)}</Link></h2>
      <Async state={state}>
        {(summary) => {
          const records = SCOPE_STATS[scope].headline.flatMap((stat) => {
            const page = summary.stats.find((s) => s.stat === stat)
            const items: HistoryRecord[] = page?.items ?? []
            const first = items.filter((r) => r.rank === 1)
            // si empatan todos los del resumen, puede haber más
            const more = first.length === items.length ? page?.tied_after ?? 0 : 0
            return first.length > 0 ? [{ stat, first, more }] : []
          })
          return records.length === 0 ? (
            <p className="status empty">Aún no hay récords en {phaseLabel(phase)}.</p>
          ) : (
            <ul className="records">
              {records.map(({ stat, first, more }) => (
                <li key={stat}>
                  <Link className="record-stat" to={to.history(phase, { scope, stat })}>{HISTORY_STATS[stat]}</Link>
                  <span className="record-holders">
                    {first.map((r) => <span key={recordKey(r)}><RecordHolder record={r} /></span>)}
                    {more > 0 && <span className="muted">y {more} más</span>}
                  </span>
                  <strong className="record-value">{recordValue(scope, stat, first[0].value)}</strong>
                </li>
              ))}
            </ul>
          )
        }}
      </Async>
      <p className="actions">
        <Link className="button" to={to.history(phase, { scope })}>Ver todos los de {phaseLabel(phase)}</Link>
      </p>
    </section>
  )
}

const INTRO: Record<Scope, string> = {
  career: 'Los totales de toda una carrera en la NBA y la BAA, desde 1947. Lo jugado en la ABA no cuenta. Los de la '
    + 'temporada en curso pueden ir unos días por detrás de los partidos.',
  season: 'Los mejores promedios por partido de la historia en una temporada de la NBA o la BAA, desde 1947 hasta la '
    + 'última terminada. De triples-dobles y dobles-dobles, los que más hicieron.',
  game: 'Las mejores marcas de un jugador en un solo partido de la NBA o la BAA, desde 1947 hasta los últimos partidos '
    + 'descargados.',
}

/** Históricos: el número 1 de cada récord, en dos columnas (temporada regular y playoffs). */
export function HistoryPage() {
  const { scope } = readHistoryQuery(useSearchParams()[0])
  useTitle(scope === 'career' ? 'Históricos' : `Históricos: récords en ${scope === 'game' ? 'un partido' : 'una temporada'}`)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Toda la historia</p>
        <h1>Históricos</h1>
        <p className="muted">{INTRO[scope]}</p>
      </header>
      <ScopeTabs scope={scope} />
      <div className="records-columns">
        {PHASES.map((phase) => <PhaseColumn key={phase} phase={phase} scope={scope} />)}
      </div>
    </>
  )
}
