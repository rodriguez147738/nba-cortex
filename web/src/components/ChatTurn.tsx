import { memo } from 'react'
import Markdown, { type Components } from 'react-markdown'
import { Link } from 'react-router'
import remarkGfm from 'remark-gfm'

import { endpoints } from '../api/client'
import type { PlayerDetail } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { withName, type Step, type Turn } from '../lib/chat'

// La respuesta la escribe un modelo con lo que le llega: no se pinta nada que lleve fuera de la web (enlaces, imágenes) ni
// HTML. De un enlace queda su texto
const ALLOWED = ['p', 'strong', 'em', 'del', 'code', 'br', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre',
  'table', 'thead', 'tbody', 'tr', 'th', 'td', 'section', 'sup']

const heading: Components['h1'] = ({ children }) => <p className="strong">{children}</p>
const COMPONENTS: Components = {
  section: () => null, sup: () => null, // las notas al pie, que ponen un título en inglés
  h1: heading, h2: heading, h3: heading, h4: heading, h5: heading, h6: heading,
  table: ({ children }) => (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Tabla de la respuesta">
      <table className="stat-table">{children}</table>
    </div>
  ),
}
// una sola virgulilla no tacha: «~30 puntos»
const PLUGINS = [[remarkGfm, { singleTilde: false }] satisfies [typeof remarkGfm, object]]

const STEP_MARKS: Record<Step['state'], string> = { running: '…', ok: '✓', failed: '–', note: '' }

function StepLabel({ step }: { step: Step }) {
  // el agente solo manda el ID; la misma petición deja lista la ficha a la que lleva el enlace
  const found = useApi<PlayerDetail>(step.playerId && step.state === 'ok' ? endpoints.player(step.playerId) : null)
  const label = found.status === 'success' ? withName(step.label, found.data.player_name) : step.label
  return step.href && step.state === 'ok' ? <Link to={step.href}>{label}</Link> : label
}

/** Las consultas, en el orden en que las hizo: las que dieron datos llevan a la página de la web que los tiene. */
function Steps({ steps, busy }: { steps: Step[]; busy: boolean }) {
  return (
    <ul className="chat-steps" aria-label="Datos consultados">
      {steps.map((s, i) => (
        <li key={i} className={s.state === 'running' && !busy ? 'failed' : s.state}>
          {s.state !== 'note' && <span className="step-mark" aria-hidden="true">{STEP_MARKS[s.state]}</span>}
          <StepLabel step={s} />
          {s.state === 'failed' && <span className="muted"> (sin resultado)</span>}
        </li>
      ))}
    </ul>
  )
}

function waitingLabel({ steps }: Turn): string {
  if (steps.some((s) => s.state === 'running')) return 'Consultando los datos…'
  return steps.length > 0 ? 'Preparando la respuesta…' : 'Pensando…'
}

interface Props {
  turn: Turn
  /** Solo en la última */
  onRetry?: () => void
}

/** `memo`: pintar el Markdown cuesta, y las respuestas anteriores no cambian al escribir ni al llegar más texto. */
export const ChatTurn = memo(function ChatTurn({ turn, onRetry }: Props) {
  const busy = turn.status === 'running'
  return (
    <li className="chat-turn">
      <p className="chat-question"><span className="visually-hidden">Tú: </span>{turn.question}</p>
      <div className="chat-answer" aria-busy={busy}>
        {turn.steps.length > 0 && <Steps steps={turn.steps} busy={busy} />}
        {turn.text && (
          <Markdown remarkPlugins={PLUGINS} allowedElements={ALLOWED} unwrapDisallowed skipHtml
            components={COMPONENTS}>
            {turn.text}
          </Markdown>
        )}
        {busy && !turn.text && <p className="chat-waiting">{waitingLabel(turn)}</p>}
        {turn.status === 'stopped' && <p className="muted">Has parado la respuesta.</p>}
        {turn.error && (
          <div className="chat-error" role={onRetry && 'alert'}>
            <p>{turn.error.message}</p>
            {turn.error.canRetry && onRetry && (
              <button type="button" className="button secondary" onClick={onRetry}>Volver a intentarlo</button>
            )}
          </div>
        )}
      </div>
    </li>
  )
})
