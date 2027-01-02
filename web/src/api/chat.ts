// El chat con el agente (POST /chat, docs/contratos_api.md): manda la conversación y va dando los eventos de la
// respuesta según llegan. EventSource del navegador no sirve: solo hace GET.
import { apiFetch } from './client'
import type { ChatEvent, ChatMessage, ChatRequest } from './types.gen'

/**
 * Los eventos de la respuesta a la última pregunta. Si se corta la señal o se deja de leer, se cierra la conexión y el
 * agente para. Si acaba sin `done` ni `error`, es que se cortó.
 */
export async function* streamChat(messages: ChatMessage[], signal: AbortSignal): AsyncGenerator<ChatEvent> {
  const response = await apiFetch('/chat', {
    method: 'POST', signal, body: JSON.stringify({ messages } satisfies ChatRequest),
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
  })
  const reader = response.body!.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return
      // una línea (o una letra con tilde) puede llegar partida en dos trozos
      const lines = (pending + decoder.decode(value, { stream: true })).split(/\r?\n/)
      pending = lines.pop() ?? ''
      for (const line of lines) {
        // cada evento es un objeto en una sola línea `data:`; lo demás son avisos de que la conexión sigue viva
        if (line.startsWith('data:')) yield JSON.parse(line.slice(5)) as ChatEvent
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
