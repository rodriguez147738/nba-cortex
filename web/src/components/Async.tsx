import type { ReactNode } from 'react'
import { Link } from 'react-router'

import type { ApiState } from '../api/useApi'
import type { ApiError } from '../api/client'

export function Loading({ label = 'Cargando…' }: { label?: string }) {
  return <p className="status loading" role="status">{label}</p>
}

export function ErrorView({ error }: { error: ApiError }) {
  const title = error.status === 404 ? 'No encontrado' : error.status === 0 ? 'Sin conexión con la API' : 'No se ha podido cargar'
  return (
    <div className="status error" role="alert">
      <p className="status-title">{title}</p>
      <p>{error.message}</p>
      {error.status === 404 && <p><Link to="/">Volver al inicio</Link></p>}
    </div>
  )
}

/** Pinta el estado de una petición: cargando, error o los datos. */
export function Async<T>({ state, children }: { state: ApiState<T>; children: (data: T) => ReactNode }) {
  if (state.status === 'success') return <>{children(state.data)}</>
  if (state.status === 'error') return <ErrorView error={state.error} />
  if (state.status === 'loading') return <Loading />
  return null
}
