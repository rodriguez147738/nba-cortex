import { useEffect, useState } from 'react'

import { ApiError, apiGet } from './client'

export type ApiState<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; error: ApiError }

// Las respuestas de la API no cambian mientras Gold no se reconstruye: volver atrás es instantáneo.
const MAX_CACHED = 200
const cache = new Map<string, unknown>()

function remember(path: string, data: unknown): void {
  cache.set(path, data)
  if (cache.size > MAX_CACHED) cache.delete(cache.keys().next().value as string)
}

export function clearApiCache(): void {
  cache.clear()
}

function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(0, 'Error inesperado al leer la respuesta de la API.')
}

/** GET a la API (`path` de `endpoints`; `null` = no pedir nada todavía). Cancela la petición si cambia `path`. */
export function useApi<T>(path: string | null): ApiState<T> {
  const [result, setResult] = useState<{ path: string; state: ApiState<T> } | null>(null)
  // si la respuesta sale de la caché no se guarda en `result`: cuando la caché la expulsa, `cached` pasa a false y el
  // efecto la vuelve a pedir (si no, la página se quedaría en «Cargando…» al volver a pintarse)
  const cached = path !== null && cache.has(path)

  useEffect(() => {
    if (path === null || cached) return
    const controller = new AbortController()
    apiGet<T>(path, controller.signal).then(
      (data) => {
        remember(path, data)
        setResult({ path, state: { status: 'success', data } })
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setResult({ path, state: { status: 'error', error: asApiError(error) } })
      },
    )
    return () => controller.abort()
  }, [path, cached])

  if (path === null) return { status: 'idle' }
  if (cached) return { status: 'success', data: cache.get(path) as T }
  if (result?.path === path) return result.state
  return { status: 'loading' }
}
