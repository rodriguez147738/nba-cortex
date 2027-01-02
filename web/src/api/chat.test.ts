import { describe, expect, it, vi } from 'vitest'

import { streamChat } from './chat'
import type { ChatEvent, ChatMessage } from './types.gen'

const ASK: ChatMessage[] = [{ role: 'user', content: '¿Quién es Curry?' }]
const noSignal = new AbortController().signal

/** Una respuesta que llega en esos trozos (de bytes). */
function reply(chunks: Uint8Array[], onCancel = vi.fn()) {
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      const chunk = chunks.shift()
      if (chunk) controller.enqueue(chunk)
      else controller.close()
    },
    cancel: onCancel,
  })
  const fetchMock = vi.fn(async (_url: string, _init: RequestInit) => new Response(body))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

async function read(): Promise<ChatEvent[]> {
  const events = []
  for await (const event of streamChat(ASK, noSignal)) events.push(event)
  return events
}

describe('eventos del chat', () => {
  it('manda la conversación y da los eventos aunque lleguen partidos por cualquier sitio', async () => {
    const sent = ': ping\n\ndata: {"type":"text","delta":"Un base, sí"}\r\n\r\ndata: {"type":"text","delta":"…"}\n\n'
    const bytes = new TextEncoder().encode(sent)
    const expected = [{ type: 'text', delta: 'Un base, sí' }, { type: 'text', delta: '…' }]
    const fetchMock = reply([bytes])
    expect(await read()).toEqual(expected)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/chat')
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: 'POST', body: JSON.stringify({ messages: ASK }) })
    reply([...bytes].map((byte) => Uint8Array.of(byte))) // también en mitad de una tilde
    expect(await read()).toEqual(expected)
  })

  it('al dejar de leer, cierra la conexión: así para el agente', async () => {
    const onCancel = vi.fn()
    reply([new TextEncoder().encode('data: {"type":"text","delta":"a"}\n\n'), new Uint8Array(1), new Uint8Array(1)], onCancel)
    for await (const _ of streamChat(ASK, noSignal)) break
    expect(onCancel).toHaveBeenCalledOnce()
  })

  it('un error antes de empezar lleva cuánto hay que esperar', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'Demasiadas' }, { status: 429, headers: { 'Retry-After': '45' } })))
    await expect(read()).rejects.toMatchObject({ status: 429, message: 'Demasiadas', retryAfter: 45 })
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'No configurado' }, { status: 503 })))
    await expect(read()).rejects.toMatchObject({ status: 503, message: 'No configurado', retryAfter: null })
  })
})
