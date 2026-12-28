import { useNavigate } from 'react-router'

/**
 * Salto a cualquier año de una lista (un draft, una temporada), como el selector de día: navega al enviar (botón «Ir»
 * o Enter), no al cambiar la opción, para poder recorrer la lista con el teclado sin cargar cada año por el camino.
 */
export function YearPicker({ label, years, current, format = String, href }: {
  /** Nombre del selector para los lectores de pantalla («Ir a otra temporada») */
  label: string
  years: number[]
  current: number
  /** Texto de cada opción (la temporada 1986 es «1985-86») */
  format?: (year: number) => string
  href: (year: number) => string
}) {
  const navigate = useNavigate()
  return (
    <form className="date-picker" onSubmit={(e) => {
      e.preventDefault()
      const year = Number(new FormData(e.currentTarget).get('year'))
      if (years.includes(year) && year !== current) navigate(href(year))
    }}>
      <label>
        <span className="visually-hidden">{label}</span>
        {/* key: al cambiar de año (con las flechas o aquí), el selector enseña el nuevo aunque no se vuelva a montar */}
        <select key={current} name="year" defaultValue={years.includes(current) ? current : ''}>
          {/* un año que no está en la lista (All-Star de 1998-99): sin él, parecería que se ve el primero */}
          {!years.includes(current) && <option value="" disabled>Elegir…</option>}
          {years.map((y) => <option key={y} value={y}>{format(y)}</option>)}
        </select>
      </label>
      <button type="submit" className="button secondary">Ir</button>
    </form>
  )
}
