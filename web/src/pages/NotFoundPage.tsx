import { Link } from 'react-router'

import { useTitle } from '../lib/useTitle'

export function NotFoundPage() {
  useTitle('Página no encontrada')
  return (
    <div className="status error" role="alert">
      <p className="status-title">Esta página no existe</p>
      <p>Puede que la dirección esté mal escrita. <Link to="/">Volver al inicio</Link></p>
    </div>
  )
}
