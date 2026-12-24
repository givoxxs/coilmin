import { act, cleanup, renderHook, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { type ReactNode, useSyncExternalStore } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Batch, BatchPatch, CoilRow, Inspection, OrderRow, ReadResult } from '../../api/types'
import { BatchStore } from '../../app/batchStore'
import { SessionContext } from '../../app/session'
import { ToastProvider } from '../../components/Toast'
import { type Call, fakeServer, refuse as no, session, someBatch } from '../../testing/server'
import { show } from '../../testing/render'
import { I18nProvider, useI18n } from '../../i18n'
import { parseRoute, useRoute } from '../../lib/router'
import { UnitsProvider, useFormat } from '../../lib/useFormat'
import { DataTab } from './DataTab'
import { NEW_ROW, SHEET_FIELDS, type Values } from './fields'
import { rowFinder } from './find'
import { useChanges } from './history'

const coil = (id: string, more: Partial<CoilRow> = {}) =>
  ({ ...NEW_ROW.coils, id, grade: 'DC01', thickness_mm: 1, width_mm: 1250, weight_kg: 10_000, ...more }) as CoilRow
const order = (id: string, more: Partial<OrderRow> = {}) =>
  ({ ...NEW_ROW.orders, id, grade: 'DC01', thickness_mm: 1, width_mm: 100, weight_kg: 2000, ...more }) as OrderRow

let count = 0

/** The tab with a server behind it that keeps the batch; `refuse` lets it say no to a patch. */
async function open(change: Partial<Batch> = {}, { view = 'coils', refuse: refused, more = {}, lang }: {
  view?: string
  refuse?: (patch: BatchPatch) => string | null
  more?: Record<string, (call: Call) => unknown>
  lang?: 'en' | 'vi'
} = {}) {
  // drafts and undo are kept per batch for as long as the page is open
  const id = `b${++count}`
  const kept = { batch: someBatch({ id, coils: [coil('C1'), coil('C2')], orders: [order('O1')], ...change }) }
  fakeServer({
    [`GET /batches/${id}`]: () => kept.batch,
    [`PATCH /batches/${id}`]: ({ body }: Call) => {
      const { rev, ...patch } = body as BatchPatch & { rev: number }
      const path = refused?.(patch)
      if (path) return no(422, 'validation_failed', { fields: [{ path, message: 'The server does not like this.' }] })
      kept.batch = { ...kept.batch, ...patch, rev: rev + 1 }
      return kept.batch
    },
    ...more,
  })
  const store = new BatchStore(id)
  await store.load()
  location.hash = `#/batches/${id}/data?view=${view}`
  function Tab() {
    const { batch } = useSyncExternalStore(store.subscribe, store.getState)
    const route = useRoute()
    return batch && route.screen === 'batch' ? (
      <DataTab batch={batch} save={store.save} saving={false} reload={store.load} query={route.query} />
    ) : null
  }
  show(<SessionContext value={session}><Tab /></SessionContext>, { lang })
  return { kept, user: userEvent.setup() }
}

const cell = (name: string) => screen.getByRole<HTMLInputElement>('textbox', { name })

const filePicker = () => document.querySelector('input[type=file]') as HTMLInputElement

beforeEach(() => {
  location.hash = ''
  localStorage.clear() // hidden columns and the like
})

describe('coils and orders', () => {
  it('uses slash to find a row without intercepting typed slashes', async () => {
    const { user } = await open()
    await user.keyboard('/')
    const search = screen.getByRole<HTMLInputElement>('searchbox')
    expect(document.activeElement).toBe(search)
    await user.keyboard('DC/01')
    expect(search.value).toBe('DC/01')
  })

  it('jumps from the list preview to the matching editable row', async () => {
    const { user } = await open()
    await user.click(screen.getByRole('button', { name: 'More for coils' }))
    await user.click(screen.getByRole('menuitem', { name: 'List preview' }))
    const dialog = screen.getByRole('dialog', { name: 'List preview' })
    await user.click(within(dialog).getByRole('button', { name: /C2/ }))
    await waitFor(() => expect(document.activeElement).toBe(cell('Coil of C2')))
  })

  it('saves a changed cell, moves on with Enter and takes the change back with Ctrl+Z', async () => {
    const { kept, user } = await open()
    await user.click(cell('Weight of C1'))
    await user.keyboard('12.5t{Enter}')
    await waitFor(() => expect(kept.batch.coils[0]?.weight_kg).toBe(12_500))
    expect(document.activeElement).toBe(cell('Weight of C2'))
    await user.keyboard('{Control>}z{/Control}')
    await waitFor(() => expect(kept.batch.coils[0]?.weight_kg).toBe(10_000))
    expect(screen.getByText('Undone: Weight of C1 changed')).toBeTruthy()
  })

  it('moves with the arrow keys and leaves Ctrl+Z to the text that is being typed', async () => {
    const { kept, user } = await open()
    await user.click(cell('Weight of C1'))
    await user.keyboard('5{Enter}')
    await waitFor(() => expect(kept.batch.coils[0]?.weight_kg).toBe(5))
    await user.keyboard('{ArrowLeft}')
    expect(document.activeElement).toBe(cell('Width of C2'))
    await user.keyboard('9{Control>}z{/Control}')
    expect(kept.batch.coils[0]?.weight_kg).toBe(5)
  })

  it('does not save a row whose id is taken', async () => {
    const { kept, user } = await open()
    await user.click(cell('Coil of C2'))
    await user.keyboard('C1{Enter}')
    expect(screen.getByText(/^Not saved\. Another row already has this name/)).toBeTruthy()
    expect(kept.batch.coils.map((c) => c.id)).toEqual(['C1', 'C2'])
  })

  it('keeps a new row on the page until it is complete', async () => {
    const { kept, user } = await open({ coils: [] })
    await user.click(screen.getByRole('button', { name: 'Add a row' }))
    expect(document.activeElement).toBe(cell('Coil of new row'))
    await user.keyboard('N1{Tab}S235JR{Tab}2{Tab}1250{Tab}')
    expect(kept.batch.coils).toEqual([])
    expect(screen.getByText('Not saved yet. Fill in: Weight')).toBeTruthy()
    await user.keyboard('18t{Tab}')
    await waitFor(() => expect(kept.batch.coils).toMatchObject([{ id: 'N1', grade: 'S235JR', thickness_mm: 2, weight_kg: 18_000 }]))
  })

  it('shows what the server says at the cell and loses nothing', async () => {
    const { kept, user } = await open({}, { refuse: (p) => (p.coils?.[1]?.width_mm === 4000 ? 'coils.1.width_mm' : null) })
    await user.click(cell('Width of C2'))
    await user.keyboard('4000{Enter}')
    await waitFor(() => expect(cell('Width of C2').getAttribute('aria-invalid')).toBe('true'))
    expect(cell('Width of C2').value).toBe('4,000')
    expect(kept.batch.coils[1]?.width_mm).toBe(1250)
    expect(screen.getByText('Not saved. The server does not like this.')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Discard the unsaved change to C2' }))
    expect(cell('Width of C2').value).toBe('1,250')
  })

  it('duplicates and deletes rows', async () => {
    const { kept, user } = await open()
    await user.click(screen.getByRole('button', { name: 'Duplicate C1' }))
    await waitFor(() => expect(kept.batch.coils.map((c) => c.id)).toEqual(['C1', 'C2', 'C1-2']))
    await user.click(screen.getByRole('button', { name: 'Delete C1' }))
    await waitFor(() => expect(kept.batch.coils.map((c) => c.id)).toEqual(['C2', 'C1-2']))
  })

  it('leaves a coil out of the plan and takes it in again', async () => {
    const { kept, user } = await open()
    await user.click(screen.getByRole('checkbox', { name: 'Plan C2' }))
    await waitFor(() => expect(kept.batch.constraints.skip_coils).toEqual(['C2']))
    expect(screen.getByText('Left out of the plan')).toBeTruthy()
    await user.click(screen.getByRole('tab', { name: /Exclusions/ }))
    await user.click(screen.getByRole('button', { name: 'Plan it again' }))
    await waitFor(() => expect(kept.batch.constraints.skip_coils).toEqual([]))
  })

  it('finds rows by any text in them', async () => {
    const { user } = await open({ coils: [coil('C1', { location: 'A15' }), coil('C2')] })
    await user.type(screen.getByRole('searchbox', { name: 'Find coils' }), 'a15')
    expect(screen.getAllByRole('checkbox', { name: /^Plan / })).toHaveLength(1)
  })
})

describe('search', () => {
  const orders = [
    order('O1', { customer: 'Ống thép An Phú', weight_kg: 15_000, width_mm: 386, due: '2026-12-17', priority: 'must' }),
    order('O2', { customer: 'Hòa Phát', thickness_mm: 1.5, due: '2027-01-05', under_pct: 8 }),
    order('O3', { customer: 'Cơ khí Minh Tâm', priority: 'low' }),
  ]
  const ids = (label: string) => screen.queryAllByRole<HTMLInputElement>('textbox', { name: new RegExp(`^${label} `) }).map((box) => box.value)

  it.each([
    ['17/12/2026', 'O1'], ['17/12', 'O1'], ['2026-12-17', 'O1'], ['17.12.26', 'O1'], ['5/1', 'O2'],
    ['15.000', 'O1'], ['15000', 'O1'], ['386', 'O1'], ['1,5', 'O2'], ['1.5', 'O2'], ['1,50', 'O2'],
    ['Phải giao', 'O1'], ['phai giao', 'O1'], ['must', 'O1'], ['giao sau', 'O3'],
    ['an phu', 'O1'], ['HOA PHAT', 'O2'], ['cơ khí', 'O3'],
  ])('finds what a cell shows and the value behind it in all columns: %s', async (typed, id) => {
    const { user } = await open({ orders: orders.map((o) => ({ ...o, due: o.due ?? '2026-11-30' })) }, { view: 'orders', lang: 'vi' })
    await user.type(screen.getByRole('searchbox', { name: 'Tìm đơn hàng' }), typed)
    expect(ids('Đơn hàng của')).toEqual([id])
  })

  it('looks only at the chosen column, and never at what the rules say for an empty cell', async () => {
    const { user } = await open({ orders }, { view: 'orders', lang: 'vi' })
    const search = screen.getByRole('searchbox', { name: 'Tìm đơn hàng' })
    const column = screen.getByRole('combobox', { name: 'Lọc theo cột' })
    await user.selectOptions(column, 'Ưu tiên')
    await user.type(search, 'binh thuong')
    expect(ids('Đơn hàng của')).toEqual(['O2'])
    await user.selectOptions(column, 'Dung sai thiếu')
    expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Dung sai thiếu của O1' }).placeholder).not.toBe('')
    await user.type(search, screen.getByRole<HTMLInputElement>('textbox', { name: 'Dung sai thiếu của O1' }).placeholder)
    expect(screen.getByText('Không tìm thấy dòng nào.')).toBeTruthy()
  })

  it('finds what stands in a column that the user has hidden', async () => {
    const { user } = await open({ orders }, { view: 'orders', lang: 'vi' })
    await user.click(screen.getByRole('button', { name: 'Cột' }))
    await user.click(screen.getByRole('checkbox', { name: 'Khách hàng' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('columnheader', { name: /Khách hàng/ })).toBeNull()
    await user.type(screen.getByRole('searchbox', { name: 'Tìm đơn hàng' }), 'hoa phat')
    expect(ids('Đơn hàng của')).toEqual(['O2'])
  })

  it('writes numbers in the units of the batch', () => {
    const wrapper = ({ children }: { children: ReactNode }) => (
      <I18nProvider lang="en">
        <UnitsProvider settings={{ width_unit: 'in', weight_unit: 't', currency: 'USD' }}>{children}</UnitsProvider>
      </I18nProvider>
    )
    const { f, t } = renderHook(() => ({ f: useFormat(), t: useI18n().t }), { wrapper }).result.current
    const fits = (typed: string) => rowFinder(f, t)(typed, SHEET_FIELDS.orders)(orders[0] as unknown as Values)
    expect(['15.00', '15,00', '15.197', '15000', 'dec 17', '12/17/2026', 'must ship'].filter((typed) => !fits(typed))).toEqual([])
    expect(fits('15.198')).toBe(false)
  })
})

describe('picking several rows', () => {
  const orders = [order('O1'), order('O2', { grade: 'S235' }), order('O3', { grade: 'S235' }), order('O4')]
  const begin = async () => {
    const opened = await open({ orders }, { view: 'orders' })
    await opened.user.click(screen.getByRole('button', { name: 'More for orders' }))
    await opened.user.click(screen.getByRole('menuitem', { name: 'Select rows' }))
    return { ...opened, search: screen.getByRole('searchbox', { name: 'Find orders' }) }
  }
  const says = (text: string) => expect(screen.getByText(text)).toBeTruthy()

  it('keeps the ticks while the search changes, counts those it hides and applies to all of them', async () => {
    const { kept, user, search } = await begin()
    await user.click(screen.getByRole('checkbox', { name: 'O1' }))
    says('1 row selected')
    await user.type(search, 's235')
    says('1 row selected, 1 hidden by the search')
    await user.click(screen.getByRole('button', { name: 'Select all (2)' }))
    says('3 rows selected, 1 hidden by the search')
    await user.clear(search)
    says('3 rows selected')
    expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'O4' }).checked).toBe(false)
    await user.type(search, 'O4')
    await user.click(screen.getByRole('button', { name: 'Exclude (3)' }))
    await waitFor(() => expect(kept.batch.constraints.skip_orders).toEqual(['O1', 'O2', 'O3']))
  })

  it('unticks all, and forgets rows that are gone', async () => {
    const { user } = await begin()
    await user.click(screen.getByRole('button', { name: 'Select all (4)' }))
    await user.click(screen.getByRole('button', { name: 'Delete O2' }))
    await waitFor(() => says('3 rows selected'))
    await user.click(screen.getByRole('button', { name: 'Clear all ticks' }))
    says('0 rows selected')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Exclude (0)' }).disabled).toBe(true)
  })
})

describe('problems', () => {
  const issues: Batch['issues'] = [
    { level: 'error', scope: 'order', id: 'O2', code: 'order_no_grade', message: '', params: { grade: 'AISI 304' } },
    { level: 'info', scope: 'coil', id: 'C2', code: 'coil_no_order', message: '', params: {} },
  ]

  it('says how many orders cannot be planned and leads to them', async () => {
    const { user } = await open({ orders: [order('O1'), order('O2')], issues })
    expect(screen.getByText('1 of 2 orders cannot be planned').closest('details')?.open).toBe(true)
    expect(screen.getByText('1 coil matches no order').closest('details')?.open).toBe(false) // only a note
    await user.click(within(screen.getByRole('region', { name: 'Problems with the data' })).getByRole('button', { name: 'O2' }))
    await waitFor(() => expect(document.activeElement).toBe(cell('Order of O2')))
    expect(parseRoute(location.hash)).toMatchObject({ query: { view: 'orders' } })
  })

  describe('on a laptop', () => {
    afterEach(() => {
      vi.restoreAllMocks()
    })
    const headings = () => screen.getAllByRole('columnheader').map((h) => h.textContent.trim())
    const shown = { orders: [order('O1'), order('O2')], issues }
    const reason = /AISI 304/

    it('puts a sign beside the id when there is no room for the column with the reasons', async () => {
      vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(900)
      const { user } = await open(shown, { view: 'orders' })
      expect(headings()).not.toContain('Notes')
      const sign = screen.getByRole('button', { name: 'What is wrong with O2' })
      const table = within(screen.getByRole('table'))
      expect(table.queryByText(reason)).toBeNull()
      await user.hover(sign)
      expect(table.getByText(reason)).toBeTruthy()
      await user.unhover(sign)
      expect(table.queryByText(reason)).toBeNull()
      await user.click(sign)
      await user.unhover(sign)
      expect(table.getByText(reason)).toBeTruthy()
      await user.keyboard('{Escape}')
      expect(table.queryByText(reason)).toBeNull()
      cell('Order of O2').focus()
      await user.tab() // typing goes on in the next cell, the sign comes before the id
      expect(document.activeElement).toBe(cell('Customer of O2'))
      cell('Order of O2').focus()
      await user.tab({ shift: true })
      expect(document.activeElement).toBe(sign)
      expect(table.getByText(reason)).toBeTruthy()
    })

    it('shows the reasons right behind the ids to whoever asks for the rows with problems', async () => {
      vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(900)
      const { user } = await open(shown, { view: 'orders' })
      await user.click(screen.getByRole('checkbox', { name: 'Orders with issues (1)' }))
      expect(headings().slice(1, 3)).toEqual(['Order', 'Notes'])
      expect(within(screen.getByRole('table')).getByText(reason)).toBeTruthy()
    })

    it('has a column for them where they fit', async () => {
      await open(shown, { view: 'orders' })
      expect(headings().slice(-2)).toEqual(['Notes', ''])
      expect(screen.queryByRole('button', { name: 'What is wrong with O2' })).toBeNull()
    })
  })

  it('says so when everything can be planned', async () => {
    await open()
    expect(screen.getByText('Every order can be planned.')).toBeTruthy()
  })
})

describe('forbidden pairs', () => {
  it('adds a pair only when both exist and it is new', async () => {
    const { kept, user } = await open({}, { view: 'exclusions' })
    const [orderBox, coilBox] = [screen.getByLabelText('Order'), screen.getByLabelText('Not from coil')]
    await user.type(orderBox, 'O7')
    await user.type(coilBox, 'C1{Enter}')
    expect(screen.getByText('This batch has no such order.')).toBeTruthy()
    await user.clear(orderBox)
    await user.type(orderBox, 'O1{Enter}')
    await waitFor(() => expect(kept.batch.constraints.forbidden).toEqual([{ coil: 'C1', order: 'O1' }]))
    await user.click(screen.getByRole('button', { name: 'Allow O1 from C1 again' }))
    await waitFor(() => expect(kept.batch.constraints.forbidden).toEqual([]))
  })
})

describe('import', () => {
  const inspection: Inspection = {
    sheets: [], sheet: null, header_row: 1, rows: 3,
    columns: [
      { index: 0, name: 'No', samples: ['C2', 'N1'], currency: null },
      { index: 1, name: 'kg', samples: ['7', '8'], currency: null },
      { index: 2, name: 'Note', samples: ['x'], currency: 'VND' },
    ],
    fields: [{ name: 'id', required: true }, { name: 'weight_kg', required: true }, { name: 'location', required: false }],
    mapping: { id: 0, weight_kg: 1, location: null },
    width_unit: 'mm', thickness_unit: 'mm', weight_unit: 'kg', price_unit: 'kg', decimal: '.', date_order: 'ymd',
    guessed_from: 'header', doubts: [],
  }
  const read: ReadResult = {
    rows: [coil('C2', { weight_kg: 7 }), coil('N1', { weight_kg: 8 })],
    errors: [{ row: 4, column: 'kg', value: 'abc', code: 'not_a_number', message: 'This is not a number.', params: {} }],
    count: 2,
    skipped_blank: 0,
    skipped_totals: [],
    hidden_rows: 0,
  }
  const more = (result: ReadResult = read, seen: FormData[] = [], doubts: Inspection['doubts'] = []) => ({
    'POST /import/inspect': ({ body }: Call) => {
      seen.push(body as FormData)
      return { ...inspection, doubts }
    },
    'POST /import/read': ({ body }: Call) => {
      seen.push(body as FormData)
      return result
    },
  })

  it('takes cells pasted anywhere on the page, shows the errors by row and adds the good rows', async () => {
    const seen: FormData[] = []
    const { kept, user } = await open({}, { more: more(read, seen) })
    await user.click(cell('Coil of C1'))
    await user.paste('No\tkg\nC2\t7\nN1\t8')
    const dialog = await screen.findByRole('dialog', { name: 'Import coils' })
    await within(dialog).findByText('2 coils can be imported.')
    expect(seen[0]?.get('file')).toMatchObject({ name: 'Copied cells.csv' })
    const errors = within(within(dialog).getByRole('table', { name: 'Errors in the file' })).getAllByRole('row')
    expect(errors[1]?.textContent).toBe('4kgabcThis is not a number.')
    expect(within(dialog).getByText('Columns that are not used: C: Note.')).toBeTruthy()
    expect(within(dialog).getByRole<HTMLInputElement>('radio', { name: 'Keep the 2 coils and add these' }).checked).toBe(true)
    await user.click(within(dialog).getByRole('button', { name: 'Import 2 coils' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(kept.batch.coils.map((c) => [c.id, c.weight_kg])).toEqual([['C1', 10_000], ['C2', 7], ['N1', 8]])
  })

  describe('with rows that were left out', () => {
    const reminder = () => screen.queryByText(/^Coils: row 4 of list\.csv has errors and was left out\./)
    const importCoils = async (user: ReturnType<typeof userEvent.setup>, file = 'list.csv') => {
      await user.click(screen.getByRole('button', { name: 'Import coils' }))
      await user.upload(filePicker(), new File(['x'], file))
      await waitFor(() => expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Import 2 coils' }).disabled).toBe(false))
      await user.click(screen.getByRole('button', { name: 'Import 2 coils' }))
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    }

    it('names them above every sheet of this batch until somebody closes it', async () => {
      const { user } = await open({}, { more: more() })
      expect(reminder()).toBeNull()
      await importCoils(user)
      expect(reminder()).toBeTruthy()
      await user.click(screen.getByRole('tab', { name: /^Orders/ }))
      expect(reminder()).toBeTruthy()
      await user.click(screen.getByRole('tab', { name: /^Coils/ }))
      const notice = within(reminder()?.closest('[role=status]') as HTMLElement)
      await user.click(notice.getByRole('button', { name: 'Dismiss this message' }))
      expect(reminder()).toBeNull()
    })

    it('does not follow into another batch', async () => {
      const { user } = await open({}, { more: more() })
      await importCoils(user)
      cleanup()
      await open()
      expect(reminder()).toBeNull()
    })

    it('goes when the import is taken back, wherever that is done', async () => {
      const { kept, user } = await open({}, { more: more() })
      await importCoils(user)
      const notice = within(reminder()?.closest('[role=status]') as HTMLElement)
      await user.click(notice.getByRole('button', { name: 'Undo' }))
      await waitFor(() => expect(kept.batch.coils.map((c) => c.id)).toEqual(['C1', 'C2']))
      expect(reminder()).toBeNull()
      await importCoils(user)
      expect(reminder()).toBeTruthy()
      ;(document.activeElement as HTMLElement | null)?.blur()
      await user.keyboard('{Control>}z{/Control}')
      await waitFor(() => expect(kept.batch.coils).toHaveLength(2))
      expect(reminder()).toBeNull()
    })

    it('goes when the file is imported again without errors', async () => {
      const results = [read, { ...read, errors: [] }]
      let at = 0
      const { user } = await open({}, { more: { ...more(), 'POST /import/read': () => results[at] } })
      await importCoils(user)
      expect(reminder()).toBeTruthy()
      at = 1
      await importCoils(user)
      expect(reminder()).toBeNull()
    })

    it('stays when a file with other coils comes on top, and has a line for each file', async () => {
      const others = (read.rows as CoilRow[]).map((r) => ({ ...r, id: `X-${r.id}` }))
      const results = [read, { ...read, rows: others }, { ...read, rows: others, errors: [] }]
      let at = 0
      const { user } = await open({}, { more: { ...more(), 'POST /import/read': () => results[at] } })
      await importCoils(user)
      at = 1
      await importCoils(user, 'second.csv')
      const second = () => screen.queryByText(/^Coils: row 4 of second\.csv has errors/)
      expect([reminder(), second()].every(Boolean)).toBe(true)
      at = 2 // the second one again, corrected
      await importCoils(user, 'second.csv')
      expect(reminder()).toBeTruthy()
      expect(second()).toBeNull()
    })

    it('comes back when the import that made up for it is taken back', async () => {
      const results = [read, { ...read, errors: [] }]
      let at = 0
      const { user } = await open({}, { more: { ...more(), 'POST /import/read': () => results[at] } })
      await importCoils(user)
      at = 1
      await importCoils(user)
      expect(reminder()).toBeNull()
      ;(document.activeElement as HTMLElement | null)?.blur()
      await user.keyboard('{Control>}z{/Control}')
      await waitFor(() => expect(reminder()).toBeTruthy())
    })

    it('is still there after so many changes that the import cannot be taken back any more', async () => {
      const wrapper = ({ children }: { children: ReactNode }) => (
        <I18nProvider lang="en">
          <ToastProvider>{children}</ToastProvider>
        </I18nProvider>
      )
      const save = async () => ({ ok: true, batch: someBatch() }) as const
      const id = `b${++count}`
      const { result } = renderHook(() => useChanges(id, save), { wrapper })
      await act(async () => {
        await result.current.apply('Import', () => ({ coils: [] }), { imported: { kind: 'coils', ids: ['C1'], replaced: true, leftOut: 'Row 4' } })
        for (let i = 0; i < 60; i++) await result.current.apply(`Change ${i}`, () => ({ coils: [] }))
      })
      const [note] = result.current.leftOut
      expect(note?.text).toBe('Row 4')
      expect(note && result.current.has(note.step)).toBe(false)
    })
  })

  it('reads again with the corrected mapping and cannot import while a needed column is missing', async () => {
    const missing: ReadResult = {
      rows: [], count: 0, skipped_blank: 0, skipped_totals: [], hidden_rows: 0,
      errors: [{ row: 1, column: 'weight_kg', value: '', code: 'column_missing', message: '', params: {} }],
    }
    const seen: FormData[] = []
    const { user } = await open({}, { more: more(missing, seen) })
    await user.click(screen.getByRole('button', { name: 'Import coils' }))
    await user.upload(filePicker(), new File(['x'], 'list.csv'))
    const weight = await screen.findByRole('combobox', { name: /^Weight\s*needed/ })
    await waitFor(() => expect(weight.getAttribute('aria-invalid')).toBe('true'))
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Import' }).disabled).toBe(true)
    await user.selectOptions(weight, 'C: Note')
    await waitFor(() => expect(JSON.parse(String(seen.at(-1)?.get('options'))).mapping).toMatchObject({ weight_kg: 2 }))
  })

  it('warns when the prices of the file are in another currency than the batch', async () => {
    const priced = { ...inspection, fields: [...inspection.fields, { name: 'price_per_kg', required: false }] }
    const { user } = await open({}, { more: { ...more(), 'POST /import/inspect': () => priced } })
    await user.click(screen.getByRole('button', { name: 'Import coils' }))
    await user.upload(filePicker(), new File(['x'], 'list.csv'))
    const price = await screen.findByRole('combobox', { name: /price/i })
    expect(screen.queryByText(/^The prices in this file are in/)).toBeNull()
    await user.selectOptions(price, 'C: Note')
    await screen.findByText(/^The prices in this file are in VND, but this batch counts in [A-Z]{3}\.$/)
  })

  it('explains the errors in the language of the user', async () => {
    const { user } = await open({}, { more: more(), lang: 'vi' })
    await user.click(screen.getByRole('button', { name: 'Nhập cuộn từ tệp' }))
    await user.upload(filePicker(), new File(['x'], 'list.csv'))
    await screen.findByText('Ô này không phải là số.')
  })

  it('names the other row and the limits in the language of the user', async () => {
    const error = { row: 4, column: 'kg', value: '', message: 'In English.' }
    const result: ReadResult = {
      ...read,
      errors: [
        { ...error, code: 'duplicate_id', params: { other_row: 1002 } },
        { ...error, code: 'out_of_range', params: { limit: 'most', value_kg: 12_100_500, most_kg: 1_000_000 } },
        { ...error, code: 'out_of_range', params: { limit: 'above', above: 0 } },
        { ...error, code: 'bad_choice', params: { field: 'priority' } },
        { ...error, code: 'something_new', params: {} },
      ],
    }
    const { user } = await open({}, { more: more(result), lang: 'vi' })
    await user.click(screen.getByRole('button', { name: 'Nhập cuộn từ tệp' }))
    await user.upload(filePicker(), new File(['x'], 'list.csv'))
    await screen.findByText('Mã này đã có ở dòng 1002. Mỗi dòng phải có một mã riêng.')
    expect(screen.getByText(/đọc được là 12\.100\.500 kg, trong khi tối đa chỉ được 1\.000\.000 kg/)).toBeTruthy()
    expect(screen.getByText('Giá trị này phải lớn hơn 0.')).toBeTruthy()
    expect(screen.getByText('Hãy ghi “phải giao”, “bình thường” hoặc “giao sau”.')).toBeTruthy()
    expect(screen.getByText('In English.')).toBeTruthy()
  })

  it('says what is not certain, and which rows were skipped or hidden', async () => {
    const doubts: Inspection['doubts'] = [{ code: 'columns', columns: ['No', 'Note'] }, { code: 'decimal', columns: ['kg'] }]
    const result: ReadResult = {
      ...read, hidden_rows: 1, skipped_totals: [{ row: 5, text: 'Total S235' }, { row: 1009, text: 'Total' }],
    }
    const { user } = await open({}, { more: more(result, [], doubts) })
    await user.click(screen.getByRole('button', { name: 'Import coils' }))
    await user.upload(filePicker(), new File(['x'], 'list.csv'))
    await screen.findByText('Skipped as totals: rows 5 (Total S235), 1009 (Total).')
    expect(screen.getByText(/1 of the rows is hidden in the file\./)).toBeTruthy()
    expect(screen.getByText(/these are the right columns: No, Note\./)).toBeTruthy()
    expect(screen.getByText(/comma in kg can mean decimals or thousands\./)).toBeTruthy()
  })
})
