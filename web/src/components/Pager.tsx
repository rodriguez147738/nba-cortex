import { Link } from 'react-router'

interface Props {
  offset: number
  pageSize: number
  total: number
  /** Dirección de la página que empieza en `offset` */
  href: (offset: number) => string
}

/** Anteriores / «51-100 de 271» / Siguientes. No se pinta si todo cabe en una página. */
export function Pager({ offset, pageSize, total, href }: Props) {
  if (total <= pageSize) return null
  return (
    <nav className="pager" aria-label="Más resultados">
      {offset > 0 ? <Link to={href(Math.max(0, offset - pageSize))}>← Anteriores</Link> : <span />}
      <span className="muted">{offset + 1}-{Math.min(offset + pageSize, total)} de {total}</span>
      {offset + pageSize < total ? <Link to={href(offset + pageSize)}>Siguientes →</Link> : <span />}
    </nav>
  )
}
