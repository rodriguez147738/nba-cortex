import { useEffect } from 'react'

/** Título de la pestaña: "Stephen Curry · NBA Cortex". */
export function useTitle(title: string | null): void {
  useEffect(() => {
    document.title = title ? `${title} · NBA Cortex` : 'NBA Cortex'
  }, [title])
}
