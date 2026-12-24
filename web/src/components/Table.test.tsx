import { act, fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useMemo, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { show } from '../testing/render'
import { NumberInput } from './NumberField'
import { type Column, Table } from './Table'

type Row = { id: string; width: number | null }

function Harness({ count, onOpen }: { count: number; onOpen?: (row: Row) => void }) {
  const [rows, setRows] = useState<Row[]>(() => Array.from({ length: count }, (_, i) => ({ id: `C-${i + 1}`, width: (i * 7) % count })))
  const columns = useMemo(
    (): Column<Row>[] => [
      { key: 'id', header: 'Coil', sort: (r) => r.id, cell: (r) => r.id },
      {
        key: 'width',
        header: 'Width',
        unit: 'mm',
        sort: (r) => r.width,
        control: true,
        cell: (r) => (
          <NumberInput
            bare
            kind="width"
            aria-label={`Width of ${r.id}`}
            value={r.width}
            onCommit={(width) => setRows((old) => old.map((o) => (o.id === r.id ? { ...o, width } : o)))}
          />
        ),
      },
    ],
    [],
  )
  return <Table label="Coils" columns={columns} rows={rows} rowKey={(r) => r.id} onOpen={onOpen} height={400} />
}

const names = () => screen.getAllByText(/^C-\d+$/).map((e) => e.textContent)
const widthOf = (id: string) => screen.getByLabelText<HTMLInputElement>(`Width of ${id}`)

describe('Table', () => {
  it('sorts by a column, then the other way round, and says so', async () => {
    show(<Harness count={12} />)
    const user = userEvent.setup()
    const header = () => screen.getByRole('columnheader', { name: /Coil/ })
    await user.click(within(header()).getByRole('button'))
    expect(names().slice(0, 3)).toEqual(['C-1', 'C-2', 'C-3'])
    expect(header().getAttribute('aria-sort')).toBe('ascending')
    await user.click(within(header()).getByRole('button'))
    expect(names().slice(0, 3)).toEqual(['C-12', 'C-11', 'C-10'])
    expect(header().getAttribute('aria-sort')).toBe('descending')
  })

  it('does not move a row away while its sorted column is edited', async () => {
    show(<Harness count={12} />)
    const user = userEvent.setup()
    await user.click(within(screen.getByRole('columnheader', { name: /Width/ })).getByRole('button'))
    const before = names()
    await user.type(widthOf(before[0] as string), '999{Enter}')
    expect(names()).toEqual(before)
  })

  it('goes to the same column of the next row on Enter and arrow keys, as in Excel', async () => {
    show(<Harness count={12} />)
    const user = userEvent.setup()
    await user.click(widthOf('C-1'))
    await user.keyboard('55{Enter}')
    expect(document.activeElement).toBe(widthOf('C-2'))
    expect(widthOf('C-1').value).toBe('55')
    await user.keyboard('{ArrowDown}{ArrowDown}{ArrowUp}')
    expect(document.activeElement).toBe(widthOf('C-3'))
    await user.keyboard('x{Enter}')
    expect(document.activeElement).toBe(widthOf('C-3')) // unreadable: stay
  })

  it('goes to the next cell with left and right only while the whole text is selected', async () => {
    const columns: Column<Row>[] = ['a', 'b'].map((key) => ({
      key, header: key, control: true, cell: (r) => <input aria-label={`${key} of ${r.id}`} defaultValue="12" />,
    }))
    show(<Table label="Coils" columns={columns} rows={[{ id: 'C-1', width: 1 }]} rowKey={(r) => r.id} />)
    const user = userEvent.setup()
    const input = (key: string) => screen.getByLabelText<HTMLInputElement>(`${key} of C-1`)
    input('a').focus()
    input('a').select()
    await user.keyboard('{ArrowRight}')
    expect(document.activeElement).toBe(input('b'))
    expect([input('b').selectionStart, input('b').selectionEnd]).toEqual([0, 2])
    await user.keyboard('{F2}{ArrowLeft}')
    expect(document.activeElement).toBe(input('b'))
    input('b').select()
    await user.keyboard('{ArrowLeft}')
    expect(document.activeElement).toBe(input('a'))
  })

  it('jumps to a cell far down when told to, once for every request', async () => {
    const jump = { row: 'C-900', column: 'width' }
    const columns: Column<Row>[] = [{ key: 'width', header: 'Width', control: true, cell: (r) => <input aria-label={`Width of ${r.id}`} /> }]
    const rows = Array.from({ length: 1000 }, (_, i): Row => ({ id: `C-${i + 1}`, width: i }))
    const table = (goTo: { row: string; column: string } | null, shown = rows) => (
      <Table label="Coils" columns={columns} rows={shown} rowKey={(r) => r.id} height={400} goTo={goTo} />
    )
    const { rerender } = show(table(null))
    expect(screen.queryByLabelText('Width of C-900')).toBeNull()
    rerender(table(jump))
    expect(document.activeElement).toBe(widthOf('C-900'))
    act(() => widthOf('C-900').blur())
    rerender(table(jump, [...rows]))
    expect(document.activeElement).toBe(document.body)
    rerender(table({ ...jump }))
    expect(document.activeElement).toBe(widthOf('C-900'))
  })

  it('brings a row of a long list into view when told to go there, not only near it', () => {
    const columns: Column<Row>[] = [{ key: 'width', header: 'Width', control: true, cell: (r) => <input aria-label={`Width of ${r.id}`} /> }]
    const rows = Array.from({ length: 1000 }, (_, i): Row => ({ id: `C-${i + 1}`, width: i }))
    const seen: string[] = []
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(function (this: Element) {
      seen.push(`${this.tagName} ${this.querySelector('input')?.getAttribute('aria-label')}`)
    })
    show(<Table label="Coils" columns={columns} rows={rows} rowKey={(r) => r.id} height={400} goTo={{ row: 'C-900', column: 'width' }} />)
    expect(document.activeElement).toBe(widthOf('C-900'))
    expect(seen).toContain('TR Width of C-900')
    scroll.mockRestore()
  })

  it('opens rows with the mouse and with the keyboard', async () => {
    const open = vi.fn()
    show(<Harness count={12} onOpen={open} />)
    const user = userEvent.setup()
    await user.click(screen.getByText('C-5'))
    expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'C-5' }))
    const row = screen.getByText('C-5').closest('tr') as HTMLElement
    act(() => row.focus())
    await user.keyboard('{ArrowDown}{Enter}')
    expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'C-6' }))
    await user.click(widthOf('C-7')) // typing in a cell is not opening the row
    expect(open).toHaveBeenCalledTimes(2)
  })

  it('draws only a window of 2000 rows, but tells how many there are', () => {
    show(<Harness count={2000} />)
    expect(names().length).toBeLessThan(80)
    expect(screen.getByRole('table').getAttribute('aria-rowcount')).toBe('2001')
    const area = screen.getByRole('table').parentElement as HTMLElement
    area.scrollTop = 34_000
    fireEvent.scroll(area)
    expect(screen.getByText('C-1001')).toBeInstanceOf(HTMLElement)
    expect(screen.queryByText('C-20')).toBeNull()
  })

  it('keeps a half-typed number when its row is scrolled out of view', async () => {
    show(<Harness count={2000} />)
    const user = userEvent.setup()
    await user.type(widthOf('C-3'), '12')
    const area = screen.getByRole('table').parentElement as HTMLElement
    area.scrollTop = 34_000
    fireEvent.scroll(area)
    expect(widthOf('C-3').value).toBe('12')
    expect(document.activeElement).toBe(widthOf('C-3'))
  })

  it('says that it is empty', () => {
    show(<Harness count={0} />)
    expect(screen.getByText('No rows')).toBeInstanceOf(HTMLElement)
  })

  it('brings a list that gets the focus out from under a column that stays in place', async () => {
    const shown = vi.spyOn(Element.prototype, 'scrollIntoView')
    const list = (name: string): Column<Row> => ({
      key: name, header: name, control: true, cell: (r) => <select aria-label={`${name} of ${r.id}`}><option>1</option></select>,
    })
    show(<Table label="Coils" columns={[list('Kind'), list('State')]} rows={[{ id: 'C-1', width: 1 }]} rowKey={(r) => r.id} />)
    const user = userEvent.setup()
    screen.getByLabelText('Kind of C-1').focus()
    shown.mockClear()
    await user.tab()
    expect(shown.mock.contexts).toEqual([screen.getByLabelText('State of C-1').closest('td')])
    shown.mockRestore()
  })
})
