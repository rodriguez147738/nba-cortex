import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'

import { AppRoutes } from '../App'

type Reply = unknown | { status: number; body: unknown }

const isReply = (r: Reply): r is { status: number; body: unknown } =>
  typeof r === 'object' && r !== null && 'status' in r && 'body' in r && Object.keys(r).length === 2

/**
 * Sustituye fetch por una API falsa. Las claves son rutas de la API sin el prefijo /api/v1, con o sin query string
 * ("/games/0041500407" o "/games?date=2007-11-14&limit=500"); primero se busca la ruta completa y luego sin query.
 * Lo que no esté devuelve 404 con el formato de la API.
 */
export function mockApi(routes: Record<string, Reply>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost')
    const path = url.pathname.replace(/^\/api\/v1/, '')
    const key = [path + url.search, path].find((k) => k in routes)
    const reply = key === undefined ? { status: 404, body: { detail: `No existe ${path}` } } : routes[key]
    const { status, body } = isReply(reply) ? reply : { status: 200, body: reply }
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

/** Pinta la web completa (con su Layout y sus rutas) en una dirección. */
export function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  )
}
