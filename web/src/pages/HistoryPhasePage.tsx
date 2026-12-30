import { useEffect } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { ApiError, endpoints } from '../api/client'
import type { CareerLeadersPage, CareerLeadersSummary, GameHighsPage, GameHighsSummary, SeasonHighsPage, SeasonHighsSummary }
  from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async, ErrorView } from '../components/Async'
import { PhaseTabs, ScopeTabs } from '../components/History'
import { RecordCards, RecordTable, StatSelect } from '../components/Records'
import { int } from '../lib/format'
import { careerNote, gameNote, HISTORY_STATS, isDoubles, isPhase, phaseLabel, readHistoryQuery, RECORDS_PER_PAGE, seasonNote,
  whereLabel, type HistoryStat, type Phase, type Scope } from '../lib/history'
import { to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const TOP_FIVES: Record<Scope, string> = {
  career: 'Los cinco primeros de la historia en cada estadística, con el total de su carrera.',
  season: 'Los cinco mejores promedios por partido de la historia en una temporada, de cada estadística. De triples-dobles '
    + 'y dobles-dobles, los que más hicieron.',
  game: 'Las cinco mejores marcas de la historia en un solo partido, de cada estadística.',
}

/** Los cinco primeros de la historia en cada estadística. */
function TopFives({ phase, scope }: { phase: Phase; scope: Scope }) {
  const state = useApi<CareerLeadersSummary | SeasonHighsSummary | GameHighsSummary>(endpoints.historySummary(scope, phase))
  useTitle(`Históricos: récords en ${whereLabel(scope, phase)}`)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow"><Link to={to.history(undefined, { scope })}>Históricos</Link></p>
        <h1>Récords en {phaseLabel(phase)}</h1>
        <p className="muted">{TOP_FIVES[scope]}</p>
      </header>
      <div className="filters">
        <ScopeTabs phase={phase} scope={scope} />
        <PhaseTabs phase={phase} scope={scope} />
      </div>
      <Async state={state}>
        {(summary) => (
          <RecordCards scope={scope} summary={summary} href={(stat) => to.history(phase, { scope, stat })} />
        )}
      </Async>
    </>
  )
}

function listNote(page: CareerLeadersPage | SeasonHighsPage | GameHighsPage, scope: Scope, phase: Phase,
  stat: HistoryStat): string {
  if ('complete_since' in page) return `Las ${int(page.total)} mejores marcas en un partido. ${gameNote(phase, stat, page.complete_since)}`
  if (scope === 'season') {
    const what = isDoubles(stat) ? `Las ${int(page.total)} temporadas con más ${HISTORY_STATS[stat].toLowerCase()}`
      : `Los ${int(page.total)} mejores promedios de una temporada`
    return `${what}. ${seasonNote(phase, stat, page)}`
  }
  return `Total de toda su carrera en la NBA y la BAA, sin contar la ABA. ${careerNote(stat, page)}`
}

/** La lista completa de una estadística, de 50 en 50. */
function RecordList({ phase, scope, stat, offset }: { phase: Phase; scope: Scope; stat: HistoryStat; offset: number }) {
  const navigate = useNavigate()
  const state = useApi<CareerLeadersPage | SeasonHighsPage | GameHighsPage>(endpoints.history(scope, phase, stat, RECORDS_PER_PAGE, offset))
  const label = HISTORY_STATS[stat] + (scope === 'season' && !isDoubles(stat) ? ' por partido' : '')
  const where = whereLabel(scope, phase)
  useTitle(`Históricos: ${label.toLowerCase()} en ${where}`)
  return (
    <>
      <header className="page-header">
        <p className="eyebrow">
          <Link to={to.history(undefined, { scope })}>Históricos</Link> ·{' '}
          <Link to={to.history(phase, { scope })}>Récords en {phaseLabel(phase)}</Link>
        </p>
        <h1>{label} en {where}</h1>
      </header>
      <div className="filters">
        <StatSelect scope={scope} stat={stat} onChange={(s) => navigate(to.history(phase, { scope, stat: s }))} />
        <ScopeTabs phase={phase} scope={scope} stat={stat} />
        <PhaseTabs phase={phase} scope={scope} stat={stat} />
      </div>
      <Async state={state}>
        {(page) => (
          <>
            <p className="section-note">{listNote(page, scope, phase, stat)}</p>
            <RecordTable scope={scope} stat={stat} page={page} offset={offset} caption={`${label} en ${where}`}
              href={(from) => to.history(phase, { scope, stat, offset: from })} />
          </>
        )}
      </Async>
    </>
  )
}

/**
 * /historicos/playoffs: los récords de una fase; con ?stat=pts, la lista completa de esa estadística. Los de toda la
 * carrera o, con ?en=temporada o ?en=partido, los de una temporada o un solo partido.
 */
export function HistoryPhasePage() {
  const { phase } = useParams()
  const { scope, stat, offset } = readHistoryQuery(useSearchParams()[0])
  const isList = stat !== null
  // el título lo ponen las páginas de dentro; si la fase no existe, que no quede el de la página anterior
  useTitle(isPhase(phase) ? undefined : null)
  // de los récords a una lista (y al volver) la dirección es la misma, pero es otra página: se empieza por arriba
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [isList])
  if (!isPhase(phase)) {
    return <ErrorView error={new ApiError(404, 'Los históricos son de temporada regular o de playoffs.')} />
  }
  return stat ? <RecordList phase={phase} scope={scope} stat={stat} offset={offset} />
    : <TopFives phase={phase} scope={scope} />
}
