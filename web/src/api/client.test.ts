import { describe, expect, it, vi } from 'vitest'

import { mockApi } from '../test/api'
import { validationError } from '../test/fixtures'
import { ApiError, apiGet, apiPath, endpoints } from './client'

describe('rutas de la API', () => {
  it('omite los parámetros vacíos y codifica los demás', () => {
    expect(apiPath('/players', { q: "o'neal ñ", limit: 8, offset: undefined, x: null, y: '' }))
      .toBe('/players?q=o%27neal+%C3%B1&limit=8')
    expect(apiPath('/seasons')).toBe('/seasons')
    expect(endpoints.leaders(2016, { stat: 'per', season_type: 'playoffs' }))
      .toBe('/leaders/2016?stat=per&season_type=playoffs')
    expect(endpoints.player('o/x')).toBe('/players/o%2Fx')
  })
})

describe('errores', () => {
  it('404: el detalle de la API', async () => {
    mockApi({})
    await expect(apiGet('/players/nadie99')).rejects.toEqual(new ApiError(404, 'No existe /players/nadie99'))
  })

  it('422: los mensajes de la lista de validación', async () => {
    mockApi({ '/leaders/1960': validationError('Los robos no se registraban antes de 1974') })
    const error = await apiGet('/leaders/1960').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 422, message: 'Los robos no se registraban antes de 1974' })
  })

  it('500 sin cuerpo y sin conexión', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('boom', { status: 500 })))
    await expect(apiGet('/seasons')).rejects.toMatchObject({ status: 500, message: expect.stringContaining('servidor') })
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
    await expect(apiGet('/seasons')).rejects.toMatchObject({ status: 0, message: expect.stringContaining('uvicorn') })
  })

  it('con la API parada, el proxy de Vite da 502 sin cuerpo: es «sin conexión»', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 502 })))
    await expect(apiGet('/seasons')).rejects.toMatchObject({ status: 0, message: expect.stringContaining('uvicorn') })
    // un 503 con su JSON es de la propia API: se muestra su mensaje
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Gold no está construido' }, { status: 503 })))
    await expect(apiGet('/seasons')).rejects.toMatchObject({ status: 503, message: 'Gold no está construido' })
  })

  it('una petición cancelada no se convierte en error de conexión', async () => {
    const controller = new AbortController()
    vi.stubGlobal('fetch', vi.fn(async () => { throw new DOMException('aborted', 'AbortError') }))
    controller.abort()
    await expect(apiGet('/seasons', controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
  })
})
