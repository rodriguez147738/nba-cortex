import { useEffect } from 'react'

/** Título de la pestaña: "Stephen Curry · NBA Cortex". Con `undefined` no lo toca: lo pone otro componente. */
export function useTitle(title: string | null | undefined): void {
  useEffect(() => {
    if (title === undefined) return
    document.title = title ? `${title} · NBA Cortex` : 'NBA Cortex'
  }, [title])
}
