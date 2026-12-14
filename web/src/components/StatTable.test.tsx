import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { StatTable, type Column } from './StatTable'

interface Row {
  name: string
  pts: number | null
  stl: number | null
}

const rows: Row[] = [
  { name: 'Ana', pts: 10, stl: null },
  { name: 'Bea', pts: null, stl: null },
  { name: 'Carla', pts: 30, stl: null },
]

const columns: Column<Row>[] = [
  { key: 'name', label: 'Jugadora', value: (r) => r.name },
  { key: 'pts', label: 'PTS', title: 'Puntos', numeric: true, value: (r) => r.pts },
  { key: 'stl', label: 'ROB', title: 'Robos', numeric: true, value: (r) => r.stl },
]

const names = () => screen.getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('rowheader')[0].textContent)

describe('StatTable', () => {
  it('oculta las columnas sin ningún dato (estadísticas que no existían en esa época)', () => {
    render(<StatTable caption="Prueba" columns={columns} rows={rows} rowKey={(r) => r.name} />)
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers).toEqual(['Jugadora', 'PTS'])
    expect(screen.getByRole('table', { name: 'Prueba' })).toBeInTheDocument()
  })

  it('ordena por una columna con los nulos siempre al final', async () => {
    const user = userEvent.setup()
    render(<StatTable caption="Prueba" columns={columns} rows={rows} rowKey={(r) => r.name} />)
    expect(names()).toEqual(['Ana', 'Bea', 'Carla'])
    await user.click(screen.getByRole('button', { name: 'Ordenar por Puntos' }))
    expect(names()).toEqual(['Carla', 'Ana', 'Bea'])
    expect(screen.getByRole('columnheader', { name: /PTS/ })).toHaveAttribute('aria-sort', 'descending')
    await user.click(screen.getByRole('button', { name: 'Ordenar por Puntos' }))
    expect(names()).toEqual(['Ana', 'Carla', 'Bea'])
  })

  it('sin ordenación ni ocultar columnas cuando se pide', () => {
    render(<StatTable caption="Prueba" columns={columns} rows={rows} rowKey={(r) => r.name} sortable={false}
      hideEmptyColumns={false} footer={{ name: 'Total', pts: '40' }} />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getAllByRole('columnheader')).toHaveLength(3)
    const footer = screen.getAllByRole('row').at(-1)!
    expect(within(footer).getByText('Total')).toBeInTheDocument()
    expect(within(footer).getByText('40')).toBeInTheDocument()
  })
})
