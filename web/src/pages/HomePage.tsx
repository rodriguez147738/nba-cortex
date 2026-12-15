import { Link } from 'react-router'

import { endpoints } from '../api/client'
import type { Page, Season } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async } from '../components/Async'
import { SearchBox } from '../components/SearchBox'
import { seasonLabel } from '../lib/format'
import { to } from '../lib/routes'
import { decadeOf } from '../lib/text'
import { useTitle } from '../lib/useTitle'

function SeasonGrid({ seasons }: { seasons: Season[] }) {
  const decades = new Map<number, Season[]>()
  for (const s of seasons) decades.set(decadeOf(s.season), [...(decades.get(decadeOf(s.season)) ?? []), s])
  return (
    <div className="decades">
      {[...decades].map(([decade, items]) => (
        <section key={decade} className="decade" aria-labelledby={`decada-${decade}`}>
          <h3 id={`decada-${decade}`}>Años {decade}</h3>
          <ul className="season-list">
            {items.map((s) => (
              <li key={s.season}>
                <Link to={to.season(s.season)} className="season-chip">
                  <span className="season-name">{seasonLabel(s.season)}</span>
                  <span className="season-champion">
                    {s.season_complete ? s.champion_abbr ?? '—' : <span className="badge live">En curso</span>}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

function QuickLinks({ seasons }: { seasons: Season[] }) {
  const latest = seasons.find((s) => s.season_complete)
  const current = seasons.find((s) => !s.season_complete)
  const item = (href: string, label: string, value: string) => (
    <li>
      <Link to={href}>
        <span className="quick-label">{label}</span>
        <span className="quick-value">{value}</span>
      </Link>
    </li>
  )
  return (
    <aside className="card quick" aria-labelledby="accesos">
      <h2 id="accesos">Accesos rápidos</h2>
      <ul>
        {latest && item(to.playoffs(latest.season), 'Último campeón',
          `${latest.champion_abbr ?? '—'} · ${seasonLabel(latest.season)}`)}
        {current && item(to.season(current.season), 'Temporada en curso', seasonLabel(current.season))}
        {item('/dia', 'Último día con partidos', 'Calendario')}
        {latest && item(to.leaders(latest.season), 'Líderes de la última temporada', seasonLabel(latest.season))}
        {latest && item(to.draft(latest.season), 'Último draft', String(latest.season))}
        {item(to.awards(), 'MVP, mejor defensor, mejor novato…', 'Campeones y premios')}
      </ul>
    </aside>
  )
}

export function HomePage() {
  useTitle(null)
  const state = useApi<Page<Season>>(endpoints.seasons())
  return (
    <>
      <section className="hero">
        <div>
          <p className="eyebrow">Enciclopedia de la NBA y la BAA</p>
          <h1>Toda la NBA desde 1947, partido a partido</h1>
          <p className="lead">
            Resultados de cada día, box scores, fichas de jugadores, equipos temporada a temporada y cuadros de
            playoffs.
          </p>
          <SearchBox large />
          <p className="examples">
            Para empezar: <Link to={to.day('2007-11-14')}>la jornada del 14 de noviembre de 2007</Link>,{' '}
            <Link to={to.game('0041500407')}>el séptimo partido de la final de 2016</Link>,{' '}
            <Link to={to.player('jamesle01')}>la ficha de LeBron James</Link> o{' '}
            <Link to={to.playoffs(1954)}>la liguilla de los playoffs de 1954</Link>.
          </p>
        </div>
        {state.status === 'success' && <QuickLinks seasons={state.data.items} />}
      </section>
      <section aria-labelledby="temporadas">
        <h2 id="temporadas">Temporadas</h2>
        <p className="section-note">Cada temporada, con su campeón. Pulsa una para ver la clasificación.</p>
        <Async state={state}>{(page) => <SeasonGrid seasons={page.items} />}</Async>
      </section>
    </>
  )
}
