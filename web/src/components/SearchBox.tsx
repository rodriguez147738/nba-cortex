import { useEffect, useId, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router'

import { endpoints } from '../api/client'
import type { Page, PlayerSearchItem } from '../api/types.gen'
import { useApi } from '../api/useApi'
import { to } from '../lib/routes'
import { alnumCount } from '../lib/text'

const DEBOUNCE_MS = 250
const SUGGESTIONS = 8

function years(item: PlayerSearchItem): string {
  if (item.from_season === null) return ''
  return item.from_season === item.to_season ? `${item.from_season}` : `${item.from_season}–${item.to_season ?? ''}`
}

/**
 * Buscador de jugadores con sugerencias mientras se escribe (combobox accesible con el teclado). `initialValue`: la
 * búsqueda actual, en /buscar (cambiar de búsqueda exige montarlo de nuevo, con `key`).
 */
export function SearchBox({ large = false, initialValue = '' }: { large?: boolean; initialValue?: string }) {
  const [text, setText] = useState(initialValue)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const navigate = useNavigate()
  const listId = useId()

  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [text])

  const ready = alnumCount(query) >= 2
  // solo se piden sugerencias mientras se escribe (no por el texto inicial de /buscar)
  const state = useApi<Page<PlayerSearchItem>>(ready && open ? endpoints.players(query, SUGGESTIONS) : null)
  const items = ready && state.status === 'success' ? state.data.items : []
  const showList = open && items.length > 0 && text.trim() === query

  function reset() {
    setText('')
    setQuery('')
    setOpen(false)
    setActive(-1)
  }

  function choose(item: PlayerSearchItem) {
    reset()
    navigate(to.player(item.player_id))
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (showList && active >= 0) return choose(items[active])
    // con menos de 2 letras también: la página de búsqueda explica el mínimo
    const q = text.trim()
    // el de la página conserva lo buscado, que se ve debajo (también al repetir la búsqueda); el de la cabecera se vacía
    if (large) {
      setOpen(false)
      setActive(-1)
    } else {
      reset()
    }
    navigate(to.search(q))
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Escape') {
      setOpen(false)
      setActive(-1)
    } else if (showList && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      event.preventDefault()
      // de -1 (el cuadro de texto) a la última sugerencia, dando la vuelta
      const n = items.length
      setActive((i) => (event.key === 'ArrowDown' ? (i + 1 < n ? i + 1 : -1) : (i > -1 ? i - 1 : n - 1)))
    }
  }

  return (
    // la portada y /buscar tienen dos buscadores (cabecera y página): cada uno con su nombre
    <form role="search" aria-label={large ? 'Búsqueda de jugadores' : 'Buscador de la cabecera'}
      className={large ? 'search search-large' : 'search'} onSubmit={submit}>
      <input
        type="search"
        value={text}
        placeholder="Busca un jugador: curry, o'neal, pleiss…"
        aria-label={large ? 'Nombre del jugador' : 'Buscar jugador'}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={listId}
        aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
        autoComplete="off"
        spellCheck={false}
        maxLength={60}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
          setActive(-1)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      <button type="submit">Buscar</button>
      <ul id={listId} role="listbox" className="suggestions" hidden={!showList} aria-label="Sugerencias">
        {items.map((item, i) => (
          <li key={item.player_id} id={`${listId}-${i}`} role="option" aria-selected={i === active}
            className={i === active ? 'active' : undefined}
            onMouseDown={(e) => e.preventDefault()} onClick={() => choose(item)}>
            <span className="suggestion-name">{item.player_name}</span>
            <span className="suggestion-meta">{[item.position, years(item)].filter(Boolean).join(' · ')}</span>
          </li>
        ))}
      </ul>
    </form>
  )
}
