import { createContext, useContext } from 'react'

import type { Turn } from './chat'

export interface Chat {
  turns: Turn[]
  /** Hay una respuesta en marcha: hasta que acabe o se pare, no se puede preguntar otra cosa */
  busy: boolean
  ask: (question: string) => void
  /** Vuelve a hacer la última pregunta, que se quedó sin respuesta */
  retry: () => void
  stop: () => void
  /** Empieza otra conversación */
  reset: () => void
}

export const ChatContext = createContext<Chat | null>(null)

export function useChat(): Chat {
  const chat = useContext(ChatContext)
  if (chat === null) throw new Error('useChat necesita un ChatProvider por encima')
  return chat
}
