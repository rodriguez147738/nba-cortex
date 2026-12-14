import { Link, useSearchParams } from 'react-router'

import { endpoints } from '../api/client'
import type { Page, PlayerSearchItem } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { Async } from '../components/Async'
import { Pager } from '../components/Pager'
import { SearchBox } from '../components/SearchBox'
import { seasonLabel } from '../lib/format'
import { parseOffset, to } from '../lib/routes'
import { alnumCount } from '../lib/text'
import { useTitle } from '../lib/useTitle'

const PAGE_SIZE = 50

function career(p: PlayerSearchItem): string {
  if (p.from_season === null) return ''
  return p.from_season === p.to_season || p.to_season === null
    ? seasonLabel(p.from_season)
    : `${seasonLabel(p.from_season)} a ${seasonLabel(p.to_season)}`
}

export function SearchPage() {
  const [params] = useSearchParams()
  const q = (params.get('q') ?? '').trim()
  const offset = parseOffset(params.get('desde'))
  const ready = alnumCount(q) >= 2
  const state = useApi<Page<PlayerSearchItem>>(ready ? endpoints.players(q, PAGE_SIZE, offset) : null)
  useTitle(q ? `Búsqueda: ${q}` : 'Búsqueda')
  const pageLink = (from: number) => `${to.search(q)}${from > 0 ? `&desde=${from}` : ''}`
  return (
    <>
      <header className="page-header">
        <h1>Buscar jugadores</h1>
        <SearchBox large initialValue={q} key={q} />
      </header>
      {!ready ? (
        <p className="status empty">Escribe al menos 2 letras o números del nombre.</p>
      ) : (
        <Async state={state}>
          {(page) => (
            <>
              <p className="muted">
                {page.total === 0 ? `Ningún jugador coincide con «${q}».` : `${page.total} ${page.total === 1 ? 'jugador coincide' : 'jugadores coinciden'} con «${q}».`}
                {page.total > 0 && page.items.length === 0 && offset > 0 && <> <Link to={pageLink(0)}>Ver desde el primero</Link></>}
              </p>
              <ul className="result-list">
                {page.items.map((p) => (
                  <li key={p.player_id}>
                    <Link to={to.player(p.player_id)} className="result-name">{p.player_name}</Link>
                    {p.hall_of_fame && <span className="badge gold">Hall of Fame</span>}
                    <span className="muted">{[p.position, career(p)].filter(Boolean).join(' · ')}</span>
                  </li>
                ))}
              </ul>
              {page.items.length > 0 && <Pager offset={offset} pageSize={PAGE_SIZE} total={page.total} href={pageLink} />}
            </>
          )}
        </Async>
      )}
    </>
  )
}
