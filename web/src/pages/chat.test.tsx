import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { ChatEvent } from '../api/types.gen'
import { renderAt } from '../test/api'
import './ChatPage' // la web la carga al entrar: aquí, ya cargada, para que los tests no dependan de lo que tarde

const done: ChatEvent = { type: 'done', model: 'x', input_tokens: 1, cached_tokens: 0, output_tokens: 1 }
const text = (delta: string): ChatEvent => ({ type: 'text', delta })

/** La API: un jugador y un chat que responde lo que se le va mandando. Cada pregunta abre una respuesta nueva. */
function mockChat() {
  const answers: { messages: unknown; signal: AbortSignal; send: (...events: ChatEvent[]) => Promise<void>; end: () => Promise<void> }[] = []
  const errors: Response[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith('/players/jamesle01')) return Response.json({ player_id: 'jamesle01', player_name: 'LeBron James' })
    if (url.endsWith('/franchises')) return Response.json([])
    if (!url.endsWith('/chat')) return Response.json({ total: 0, items: [] })
    const error = errors.shift()
    if (error) return error
    let out!: ReadableStreamDefaultController<Uint8Array>
    const body = new ReadableStream<Uint8Array>({ start: (controller) => { out = controller } })
    const signal = init.signal!
    signal.addEventListener('abort', () => out.error(new DOMException('aborted', 'AbortError')))
    answers.push({ messages: JSON.parse(String(init.body)).messages, signal,
      send: (...events) => act(async () => {
        for (const e of events) out.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(e)}\n\n`))
        await new Promise((r) => setTimeout(r))
      }),
      end: () => act(async () => { out.close(); await new Promise((r) => setTimeout(r)) }) })
    return new Response(body)
  }))
  return { answers, errors }
}

const box = () => screen.findByRole('textbox', { name: 'Tu pregunta' })
const conversation = () => screen.getByRole('list', { name: 'Conversación' })

describe('chat', () => {
  it('pregunta, enseña lo que consulta y va escribiendo la respuesta', async () => {
    const { answers } = mockChat()
    const user = userEvent.setup()
    renderAt('/')
    await user.click(within(screen.getByRole('navigation', { name: 'Principal' })).getByRole('link', { name: 'Chat' }))
    expect(await box()).toHaveFocus()
    expect(screen.getByRole('button', { name: 'Preguntar' })).toBeDisabled()
    await user.type(await box(), '¿Cuántos anillos{Shift>}{Enter}{/Shift}tiene LeBron?{Enter}')
    expect(answers[0].messages).toEqual([{ role: 'user', content: '¿Cuántos anillos\ntiene LeBron?' }])
    expect(await box()).toHaveValue('')
    expect(screen.getByText('Pensando…')).toBeInTheDocument()

    await answers[0].send({ type: 'tool_call', id: 'a', name: 'player_profile', arguments: { player_id: 'jamesle01' } })
    expect(screen.getByText('Consultando los datos…')).toBeInTheDocument()
    expect(screen.getByText('Ficha y palmarés del jugador').closest('a')).toBeNull() // sin enlace hasta que dé el dato
    await answers[0].send({ type: 'tool_result', id: 'a', ok: true })
    expect(await screen.findByRole('link', { name: 'Ficha y palmarés de LeBron James' })).toHaveAttribute('href', '/jugador/jamesle01')

    await answers[0].send(text('Tiene **4 ani'))
    expect(screen.getByText('Tiene **4 ani')).toBeInTheDocument()
    await answers[0].send(text('llos**.'), done)
    expect(screen.getByText('4 anillos').tagName).toBe('STRONG')
    expect(screen.getByRole('status')).toHaveTextContent('Respuesta lista')
  })

  it('la pregunta siguiente lleva la conversación, que sigue ahí al volver de otra página', async () => {
    const { answers } = mockChat()
    const user = userEvent.setup()
    renderAt('/chat')
    await user.click(await screen.findByRole('button', { name: /triples-dobles/ }))
    await answers[0].send({ type: 'tool_call', id: 'a', name: 'franchises', arguments: {} }, { type: 'tool_result', id: 'a', ok: true })
    // la respuesta sigue llegando mientras se mira otra página
    await user.click(screen.getByRole('link', { name: 'Historia de todos los equipos' }))
    await answers[0].send(text('Russell Westbrook, con 42.'), done)
    expect(answers[0].signal.aborted).toBe(false)
    await user.click(screen.getByRole('link', { name: 'Chat' }))
    expect(await screen.findByText('Russell Westbrook, con 42.')).toBeInTheDocument()
    await user.type(await box(), '¿Y en playoffs?{Enter}')
    expect(answers[1].messages).toEqual([{ role: 'user', content: expect.stringContaining('triples-dobles') },
      { role: 'assistant', content: 'Russell Westbrook, con 42.' }, { role: 'user', content: '¿Y en playoffs?' }])
    await answers[1].send(text('Magic Johnson.'), done)
    expect(within(conversation()).getAllByText(/^Tú/)).toHaveLength(2)
  })

  it('mientras responde no se puede preguntar, pero sí parar', async () => {
    const { answers } = mockChat()
    const user = userEvent.setup()
    renderAt('/chat')
    await user.type(await box(), 'Una{Enter}')
    await user.type(await box(), 'Otra{Enter}')
    expect(answers).toHaveLength(1)
    expect(await box()).toHaveValue('Otra')
    await answers[0].send(text('Empiezo'))
    await user.click(screen.getByRole('button', { name: 'Parar' }))
    expect(await screen.findByText('Has parado la respuesta.')).toBeInTheDocument()
    expect(answers[0].signal.aborted).toBe(true)
    expect(screen.getByText('Empiezo')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Preguntar' }))
    expect(answers).toHaveLength(2)
  })

  it('empezar otra conversación para la que había', async () => {
    const { answers } = mockChat()
    const user = userEvent.setup()
    renderAt('/chat')
    await user.type(await box(), 'Una{Enter}')
    await user.click(screen.getByRole('button', { name: 'Nueva conversación' }))
    await waitFor(() => expect(answers[0].signal.aborted).toBe(true))
    expect(screen.queryByRole('list', { name: 'Conversación' })).toBeNull()
    expect(await box()).toHaveFocus()
    await user.type(await box(), 'Otra{Enter}')
    expect(answers[1].messages).toEqual([{ role: 'user', content: 'Otra' }])
  })

  it('si falla, lo cuenta y deja volver a intentarlo cuando sirve de algo', async () => {
    const { answers, errors } = mockChat()
    errors.push(Response.json({ detail: 'El asistente no está configurado en este servidor' }, { status: 503 }))
    const user = userEvent.setup()
    renderAt('/chat')
    await user.type(await box(), 'Una{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('El asistente no está configurado en este servidor')
    expect(screen.queryByRole('button', { name: 'Volver a intentarlo' })).toBeNull()

    await user.type(await box(), 'Dos{Enter}')
    await answers[0].send(text('A med'))
    await answers[0].end() // sin `done`: se ha cortado
    expect(screen.getAllByRole('alert')[1]).toHaveTextContent('Se ha cortado la conexión')
    await user.click(screen.getByRole('button', { name: 'Volver a intentarlo' }))
    expect(answers[1].messages).toEqual([{ role: 'user', content: 'Dos' }])
    await answers[1].send(text('Entera'), done)
    expect(screen.getByText('Entera')).toBeInTheDocument()
    expect(screen.queryByText('A med')).toBeNull()
  })

  it('la respuesta no puede meter enlaces, imágenes ni HTML', async () => {
    const { answers } = mockChat()
    const user = userEvent.setup()
    renderAt('/chat')
    await user.type(await box(), 'Una{Enter}')
    await answers[0].send(text('# Título\n\n[pincha](https://malo.example) https://malo.example/2 ![foto](https://malo.example/3.png) '
      + '<img src=x onerror=alert(1)> [js](javascript:alert(1)) ~30 a ~40\n\n| Jugador | Puntos |\n|---|---:|\n| Curry | 30,1 |'), done)
    const answer = within(conversation())
    expect(answer.queryByRole('link')).toBeNull()
    expect(conversation().querySelectorAll('a, img, script, iframe, del')).toHaveLength(0)
    expect(answer.getByText(/pincha/)).toHaveTextContent('~30 a ~40')
    expect(answer.queryByRole('heading')).toBeNull()
    expect(within(answer.getByRole('table')).getByRole('cell', { name: '30,1' })).toBeInTheDocument()
  })
})
