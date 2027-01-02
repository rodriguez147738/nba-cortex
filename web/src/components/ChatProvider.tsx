import { useEffect, useRef, useState, type ReactNode } from 'react'

import { streamChat } from '../api/chat'
import { applyEvent, CUT, fail, newTurn, readFailure, toMessages, type Turn } from '../lib/chat'
import { ChatContext } from '../lib/useChat'

/**
 * La conversación con el agente. Está por encima de las páginas: se puede ir a ver un dato y volver sin perderla, y la
 * respuesta sigue llegando mientras tanto. No se guarda en ningún sitio: al recargar, se empieza de cero.
 */
export function ChatProvider({ children }: { children: ReactNode }) {
  const [turns, setTurns] = useState<Turn[]>([])
  const running = useRef<AbortController | null>(null)

  useEffect(() => () => running.current?.abort(), [])

  async function send(question: string, previous: Turn[]) {
    const controller = new AbortController()
    running.current = controller
    let turn = newTurn(question)
    const show = (next: Turn) => {
      turn = next
      if (running.current !== controller) return // mientras tanto se ha empezado otra conversación
      setTurns([...previous, turn])
      if (turn.status !== 'running') running.current = null
    }
    show(turn)
    try {
      for await (const event of streamChat(toMessages(previous, question), controller.signal)) show(applyEvent(turn, event))
      if (turn.status === 'running') show(fail(turn, CUT))
    } catch (error) {
      // si ya había acabado, da igual que después se rompa la conexión
      if (turn.status === 'running') {
        show(controller.signal.aborted ? { ...turn, status: 'stopped' } : fail(turn, readFailure(error)))
      }
    }
  }

  // `running` y no `turns`: dos envíos seguidos llegan antes de que React repinte, y cada pregunta gasta saldo
  const chat = {
    turns,
    busy: turns.at(-1)?.status === 'running',
    ask: (question: string) => {
      if (!running.current && question.trim()) void send(question.trim(), turns)
    },
    retry: () => {
      const last = turns.at(-1)
      if (!running.current && last) void send(last.question, turns.slice(0, -1))
    },
    stop: () => running.current?.abort(),
    reset: () => {
      running.current?.abort()
      running.current = null
      setTurns([])
    },
  }
  return <ChatContext value={chat}>{children}</ChatContext>
}
