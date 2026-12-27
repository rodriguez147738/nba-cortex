import { useId, useMemo, useState, type ReactNode } from 'react'

import { compareValues, isEmptyValue as isEmpty } from '../lib/text'

type Value = number | string | boolean | null | undefined

export interface Column<R> {
  key: string
  /** Cabecera corta (PTS) */
  label: string
  /** Nombre completo: tooltip y lectores de pantalla */
  title?: string
  /** Valor para ordenar y para saber si la columna está vacía */
  value: (row: R) => Value
  /** Cómo se pinta; por defecto, el valor */
  render?: (row: R) => ReactNode
  numeric?: boolean
  /** No ocultarla aunque todos sus valores sean nulos */
  keep?: boolean
}

interface Props<R> {
  caption: ReactNode
  columns: Column<R>[]
  rows: R[]
  rowKey: (row: R, index: number) => string
  rowClassName?: (row: R) => string | undefined
  /** Ordenar al pulsar una cabecera (no en tablas cuyo orden tiene significado, como TOT y sus equipos) */
  sortable?: boolean
  /** Ocultar las columnas sin ningún dato (estadísticas que no existían en esa época) */
  hideEmptyColumns?: boolean
  /** Fila de totales, por clave de columna */
  footer?: Partial<Record<string, ReactNode>>
  /** La leyenda existe para los lectores de pantalla pero no se ve (cuando ya hay un título encima) */
  hideCaption?: boolean
  /** Columnas más juntas, para las tablas con muchas */
  dense?: boolean
}

type Sort = { key: string; dir: 'asc' | 'desc' }

export function StatTable<R>({ caption, columns, rows, rowKey, rowClassName, sortable = true,
  hideEmptyColumns = true, footer, hideCaption = false, dense = false }: Props<R>) {
  const [sort, setSort] = useState<Sort | null>(null)
  const captionId = useId()

  const visible = useMemo(
    () => (hideEmptyColumns ? columns.filter((c) => c.keep || rows.some((r) => !isEmpty(c.value(r)))) : columns),
    [columns, rows, hideEmptyColumns],
  )

  const sorted = useMemo(() => {
    const column = sort && visible.find((c) => c.key === sort.key)
    if (!sort || !column) return rows
    // sort estable: a igualdad de valor se mantiene el orden de la API
    return rows.map((row, i) => ({ row, i }))
      .sort((a, b) => compareValues(column.value(a.row), column.value(b.row), sort.dir) || a.i - b.i)
      .map(({ row }) => row)
  }, [rows, sort, visible])

  function toggle(column: Column<R>) {
    setSort((current) => {
      if (current?.key === column.key) return { key: column.key, dir: current.dir === 'asc' ? 'desc' : 'asc' }
      return { key: column.key, dir: column.numeric ? 'desc' : 'asc' }
    })
  }

  // el contenedor se desplaza en horizontal: se puede enfocar con el teclado para moverlo con las flechas
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-labelledby={captionId}>
      <table className={dense ? 'stat-table dense' : 'stat-table'}>
        <caption id={captionId} className={hideCaption ? 'visually-hidden' : undefined}>{caption}</caption>
        <thead>
          <tr>
            {visible.map((c) => {
              const direction = sort?.key === c.key ? sort.dir : null
              const header = <abbr title={c.title ?? c.label}>{c.label}</abbr>
              return (
                <th key={c.key} scope="col" className={c.numeric ? 'num' : undefined}
                  aria-sort={direction === null ? undefined : direction === 'asc' ? 'ascending' : 'descending'}>
                  {sortable ? (
                    <button type="button" className="sort" onClick={() => toggle(c)}
                      aria-label={`Ordenar por ${c.title ?? c.label}`}>
                      {header}
                      <span className="sort-mark" aria-hidden="true">{direction === 'asc' ? '▲' : direction === 'desc' ? '▼' : ''}</span>
                    </button>
                  ) : header}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((row, i) => (
            <tr key={rowKey(row, i)} className={rowClassName?.(row)}>
              {visible.map((c, j) => {
                const content = c.render ? c.render(row) : String(c.value(row) ?? '—')
                const cls = c.numeric ? 'num' : undefined
                return j === 0
                  ? <th key={c.key} scope="row" className={cls}>{content}</th>
                  : <td key={c.key} className={cls}>{content}</td>
              })}
            </tr>
          ))}
        </tbody>
        {footer && (
          <tfoot>
            <tr>
              {visible.map((c, j) => (j === 0
                ? <th key={c.key} scope="row">{footer[c.key] ?? ''}</th>
                : <td key={c.key} className={c.numeric ? 'num' : undefined}>{footer[c.key] ?? ''}</td>))}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  )
}
