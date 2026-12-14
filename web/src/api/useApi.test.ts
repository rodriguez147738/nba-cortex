import { renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { mockApi } from '../test/api'
import { season2016 } from '../test/fixtures'
import { clearApiCache, useApi } from './useApi'

describe('useApi', () => {
  it('la segunda vez sale de la caché, sin pedirla otra vez', async () => {
    const fetchMock = mockApi({ '/seasons/2016': season2016 })
    const first = renderHook(() => useApi('/seasons/2016'))
    await waitFor(() => expect(first.result.current.status).toBe('success'))
    first.unmount()
    const second = renderHook(() => useApi('/seasons/2016'))
    expect(second.result.current).toEqual({ status: 'success', data: season2016 })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('si la caché expulsa la respuesta que se está mostrando, la vuelve a pedir', async () => {
    const fetchMock = mockApi({ '/seasons/2016': season2016 })
    const first = renderHook(() => useApi('/seasons/2016'))
    await waitFor(() => expect(first.result.current.status).toBe('success'))
    first.unmount()
    // esta la recibe de la caché, sin guardarla en su estado
    const { result, rerender } = renderHook(() => useApi('/seasons/2016'))
    expect(result.current.status).toBe('success')
    clearApiCache()  // como si se hubiera expulsado por llenarse
    rerender()
    await waitFor(() => expect(result.current).toEqual({ status: 'success', data: season2016 }))
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('null no pide nada', () => {
    const fetchMock = mockApi({})
    const { result } = renderHook(() => useApi(null))
    expect(result.current).toEqual({ status: 'idle' })
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
