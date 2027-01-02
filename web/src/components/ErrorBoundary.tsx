import { Component, type ReactNode } from 'react'

/**
 * Si una página falla al pintarse, o no llega a descargarse (la del chat va aparte), se cuenta en su sitio: sin esto,
 * React quita la web entera.
 */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="status error" role="alert">
        <p className="status-title">No se ha podido abrir esta página</p>
        <p>Comprueba la conexión y vuelve a cargarla.</p>
        <button type="button" className="button secondary" onClick={() => window.location.reload()}>Volver a cargar</button>
      </div>
    )
  }
}
