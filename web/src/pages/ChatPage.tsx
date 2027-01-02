import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

import { ChatTurn } from '../components/ChatTurn'
import { MAX_QUESTION, type Turn } from '../lib/chat'
import { useChat } from '../lib/useChat'
import { useTitle } from '../lib/useTitle'

const EXAMPLES = [
  '¿Quién tiene el récord de triples-dobles en una temporada?',
  'Compara los promedios de Michael Jordan y LeBron James en playoffs',
  '¿Qué probabilidad de ganar el título daba el simulador a los Warriors al empezar los playoffs de 2016?',
  '¿Qué es el TS% y para qué sirve?',
]

const NEAR_THE_END = 120 // píxeles

/** Sigue la respuesta según crece, salvo que se haya subido a leer otra cosa. Devuelve el final, para marcarlo. */
function useFollow(turns: Turn[]) {
  const end = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const count = turns.length

  useEffect(() => {
    const onScroll = () => {
      if (end.current) following.current = end.current.getBoundingClientRect().top <= window.innerHeight + NEAR_THE_END
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => {
    following.current = true // al entrar y con cada pregunta nueva
  }, [count])

  useEffect(() => {
    if (count === 0 || !following.current) return
    // en el siguiente fotograma: al entrar en una página, el Layout sube al principio
    const frame = requestAnimationFrame(() => end.current?.scrollIntoView({ block: 'end' }))
    return () => cancelAnimationFrame(frame)
  }, [turns, count])

  return end
}

/** Para quien usa un lector de pantalla: en qué está, sin leerle la respuesta a trozos. */
function announcement(turn: Turn | undefined): string {
  if (!turn) return ''
  if (turn.status === 'running') return 'Buscando la respuesta'
  return turn.status === 'done' ? 'Respuesta lista' : ''
}

export function ChatPage() {
  useTitle('Chat')
  const { turns, busy, ask, retry, stop, reset } = useChat()
  const [draft, setDraft] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const end = useFollow(turns)

  function submit(event?: FormEvent) {
    event?.preventDefault()
    if (busy || !draft.trim()) return
    ask(draft)
    setDraft('')
  }

  // Intro envía y Mayús + Intro pasa de línea; el Intro que acepta una letra compuesta no envía
  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    submit()
  }

  return (
    <div className="chat">
      <header className="page-header section-head">
        <h1>Pregunta a NBA Cortex</h1>
        {turns.length > 0 && (
          <button type="button" className="button secondary" onClick={() => { reset(); input.current?.focus() }}>
            Nueva conversación
          </button>
        )}
      </header>

      {turns.length === 0 ? (
        <section aria-labelledby="ejemplos">
          <p className="lead">Jugadores, equipos, récords, playoffs o qué significa una estadística. Responde con los datos de
            esta web y te enseña de dónde salen.</p>
          <h2 id="ejemplos" className="chat-examples-title">Por ejemplo</h2>
          <ul className="chat-examples">
            {EXAMPLES.map((q) => <li key={q}><button type="button" onClick={() => ask(q)}>{q}</button></li>)}
          </ul>
        </section>
      ) : (
        <ol className="chat-turns" aria-label="Conversación">
          {turns.map((t, i) => <ChatTurn key={i} turn={t} onRetry={i === turns.length - 1 ? retry : undefined} />)}
        </ol>
      )}
      <p className="visually-hidden" role="status">{announcement(turns.at(-1))}</p>

      <form className="chat-form" onSubmit={submit}>
        <div className="chat-box">
          <textarea ref={input} rows={1} value={draft} maxLength={MAX_QUESTION} aria-label="Tu pregunta" autoFocus
            placeholder="Escribe tu pregunta" onChange={(e) => setDraft(e.target.value)} onKeyDown={onKeyDown} />
          {busy ? <button type="button" className="button secondary" onClick={stop}>Parar</button>
            : <button type="submit" className="button" disabled={!draft.trim()}>Preguntar</button>}
        </div>
      </form>
      <p className="chat-note">
        Las respuestas las escribe una IA y pueden tener errores: comprueba lo importante en los enlaces. Lo que preguntas se
        envía a OpenAI; no pongas datos personales.
      </p>
      <div ref={end} />
    </div>
  )
}
