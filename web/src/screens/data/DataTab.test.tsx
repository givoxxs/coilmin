import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useSyncExternalStore } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { Batch, BatchPatch, CoilRow, Inspection, OrderRow, ReadResult } from '../../api/types'
import { BatchStore } from '../../app/batchStore'
import { SessionContext } from '../../app/session'
import { type Call, fakeServer, refuse as no, session, someBatch } from '../../testing/server'
import { show } from '../../testing/render'
import { parseRoute, useRoute } from '../../lib/router'
import { DataTab } from './DataTab'
import { NEW_ROW } from './fields'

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
})

describe('coils and orders', () => {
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

describe('problems', () => {
  const issues: Batch['issues'] = [
    { level: 'error', scope: 'order', id: 'O2', code: 'order_no_grade', message: '', params: { grade: 'AISI 304' } },
    { level: 'info', scope: 'coil', id: 'C2', code: 'coil_no_order', message: '', params: {} },
  ]

  it('says how many orders cannot be planned and leads to them', async () => {
    const { user } = await open({ orders: [order('O1'), order('O2')], issues })
    expect(screen.getByText('1 of 2 orders cannot be planned')).toBeTruthy()
    await user.click(within(screen.getByRole('region', { name: 'Problems with the data' })).getByRole('button', { name: 'O2' }))
    await waitFor(() => expect(document.activeElement).toBe(cell('Order of O2')))
    expect(parseRoute(location.hash)).toMatchObject({ query: { view: 'orders' } })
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
