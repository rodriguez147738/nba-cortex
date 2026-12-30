import { Link } from 'react-router'

import { endpoints } from '../api/client'
import type { Franchise } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async } from '../components/Async'
import { StatTable, type Column } from '../components/StatTable'
import { int, pct, record, seasonLabel } from '../lib/format'
import { formerNames, yearsLabel } from '../lib/franchises'
import { to } from '../lib/routes'
import { useTitle } from '../lib/useTitle'

const teamColumn: Column<Franchise> = {
  key: 'team', label: 'Equipo', value: (f) => f.team_name,
  render: (f) => (
    <>
      <Link to={to.franchise(f.team_abbr)}>{f.team_name}</Link>
      {formerNames(f).length > 0 && <span className="former-names">antes, {formerNames(f).join(', ')}</span>}
    </>
  ),
}

const recordColumns: Column<Franchise>[] = [
  { key: 'titles', label: 'Campeonatos', numeric: true, value: (f) => f.championships.length, render: (f) => <strong>{f.championships.length}</strong> },
  { key: 'conference', label: 'Finales de conf.', title: 'Finales de conferencia ganadas (hasta 1969-70, la ronda anterior a la final)', numeric: true,
    value: (f) => f.conference_titles.length },
  { key: 'playoffs', label: 'Playoffs', title: 'Temporadas en las que jugó los playoffs', numeric: true, value: (f) => f.n_playoffs },
  { key: 'seasons', label: 'Temp.', title: 'Temporadas', numeric: true, value: (f) => f.n_seasons },
  { key: 'wins', label: 'V-D', title: 'Victorias y derrotas en temporada regular', numeric: true, value: (f) => f.w,
    render: (f) => `${int(f.w)}-${int(f.l)}` },
  { key: 'pct', label: '%V', title: 'Porcentaje de victorias en temporada regular', numeric: true, value: (f) => f.win_pct,
    render: (f) => pct(f.win_pct) },
  { key: 'po', label: 'V-D playoffs', title: 'Victorias y derrotas en playoffs', numeric: true, value: (f) => f.playoff_w,
    render: (f) => record(f.playoff_w, f.playoff_l) },
]

const activeColumns: Column<Franchise>[] = [teamColumn, ...recordColumns,
  { key: 'since', label: 'Desde', title: 'Primera temporada', numeric: true, value: (f) => f.first_season,
    render: (f) => seasonLabel(f.first_season) }]
const goneColumns: Column<Franchise>[] = [teamColumn, ...recordColumns,
  { key: 'years', label: 'Años', title: 'Primera y última temporada', value: (f) => f.first_season, render: yearsLabel }]

/** /equipos: las franquicias actuales y las que desaparecieron, con lo que han ganado. */
export function FranchisesPage() {
  const state = useApi<Franchise[]>(endpoints.franchises())
  useTitle('Equipos')
  return (
    <>
      <header className="page-header">
        <h1>Equipos</h1>
        <p className="muted">
          La historia completa de cada franquicia, también la de antes de cambiar de ciudad o de nombre. Entra en una para ver
          sus temporadas, sus líderes y los premios de sus jugadores.
        </p>
      </header>
      <Async state={state}>
        {(all) => (
          <>
            <section aria-labelledby="actuales">
              <h2 id="actuales">Los {all.filter((f) => f.active).length} equipos actuales</h2>
              <p className="section-note">Pulsa una cabecera para ordenar. La temporada en curso cuenta tal y como va.</p>
              <StatTable caption="Equipos actuales" hideCaption columns={activeColumns} rows={all.filter((f) => f.active)}
                rowKey={(f) => f.team_abbr} />
            </section>
            {all.some((f) => !f.active) && (
              <section aria-labelledby="desaparecidos">
                <h2 id="desaparecidos">Equipos que desaparecieron</h2>
                <StatTable caption="Equipos que desaparecieron" hideCaption columns={goneColumns}
                  rows={all.filter((f) => !f.active)} rowKey={(f) => f.team_abbr} />
              </section>
            )}
          </>
        )}
      </Async>
    </>
  )
}
