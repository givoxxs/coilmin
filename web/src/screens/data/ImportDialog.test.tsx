import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useSyncExternalStore } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { Batch, BatchPatch, CoilRow, ImportKind, Inspection, ReadError, ReadResult, RunRow } from '../../api/types'
import { BatchStore } from '../../app/batchStore'
import { SessionContext } from '../../app/session'
import { demo } from '../../fixtures/demo'
import { show } from '../../testing/render'
import { type Call, fakeServer, session, someBatch } from '../../testing/server'
import { NEW_ROW } from './fields'
import { ImportDialog } from './ImportDialog'

const coil = (id: string, price_per_kg: number | null) =>
  ({ ...NEW_ROW.coils, id, grade: 'SPHC', thickness_mm: 2, width_mm: 1250, weight_kg: 10_000, price_per_kg }) as CoilRow
const bad = (row: number, column = 'kg'): ReadError =>
  ({ row, column, value: 'abc', code: 'not_a_number', message: 'This is not a number.', params: {} })

let count = 0

/** The dialog after a file was chosen, with prices in `currency`, over a batch that counts in euros. */
async function open({ kind = 'coils', rows = [coil('C1', 18_900), coil('C2', null), coil('C3', 16_800)], errors = [], doubts = [], currency = null, coils = [], lang = 'en' }: {
  kind?: ImportKind
  rows?: CoilRow[] | RunRow[]
  errors?: ReadError[]
  doubts?: Inspection['doubts']
  currency?: string | null
  coils?: CoilRow[]
  lang?: 'en' | 'vi'
} = {}) {
  const id = `i${++count}` // undo is kept per batch
  const inspection: Inspection = {
    sheets: [], sheet: null, header_row: 1, rows: 3,
    columns: [{ index: 0, name: 'No', samples: ['C1'], currency: null }, { index: 1, name: 'Price', samples: ['18900'], currency }],
    fields: [{ name: 'id', required: true }, { name: 'price_per_kg', required: false }],
    mapping: { id: 0, price_per_kg: 1 },
    width_unit: 'mm', thickness_unit: 'mm', weight_unit: 'kg', price_unit: 'kg', decimal: '.', date_order: 'ymd',
    guessed_from: 'header', doubts,
  }
  const result: ReadResult = { rows, errors, count: rows.length, skipped_blank: 0, skipped_totals: [], hidden_rows: 0 }
  const kept: { batch: Batch; patches: BatchPatch[] } = { batch: someBatch({ id, coils }), patches: [] }
  fakeServer({
    [`GET /batches/${id}`]: () => kept.batch,
    [`PATCH /batches/${id}`]: ({ body }: Call) => {
      const { rev, ...patch } = body as BatchPatch & { rev: number }
      kept.patches.push(patch)
      kept.batch = { ...kept.batch, ...patch, rev: rev + 1 }
      return kept.batch
    },
    'POST /import/inspect': () => inspection,
    'POST /import/read': () => result,
  })
  const store = new BatchStore(id)
  await store.load()
  const onClose = vi.fn()
  function Tab() {
    const { batch } = useSyncExternalStore(store.subscribe, store.getState)
    return batch && <ImportDialog kind={kind} batch={batch} save={store.save} onClose={onClose} />
  }
  show(<SessionContext value={session}><Tab /></SessionContext>, { lang })
  const user = userEvent.setup()
  await user.upload(document.querySelector('input[type=file]') as HTMLInputElement, new File(['x'], 'list.csv'))
  await waitFor(() => expect(button(/^(Import|Nhập) \d/).disabled).toBe(false))
  return { kept, onClose, user }
}

const cheap = [coil('C1', 1.2), coil('C2', null), coil('C3', 1)]

const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>('button', { name })
const box = (name: string) => screen.getByRole<HTMLInputElement>('textbox', { name: new RegExp(`^${name}`) })
const importNow = /^Import \d+ coils?$/

describe('rows with errors', () => {
  it('are counted beside the import button, which leads to them', async () => {
    const { user } = await open({ errors: [bad(26), bad(26, 'mm'), bad(27)] })
    const footer = within(button(importNow).parentElement as HTMLElement)
    expect(footer.getByRole('status').textContent).toBe('3 coils can be imported. 2 rows have errors and will be left out. Show the errors')
    await user.click(footer.getByRole('button', { name: 'Show the errors' }))
    expect(document.activeElement).toBe(screen.getByRole('group', { name: 'Errors in the file' }))
  })

  it('are named after the import in a message that can still take it back', async () => {
    const { kept, onClose, user } = await open({ rows: cheap, errors: [bad(26), bad(27)], lang: 'vi' })
    await user.click(button('Nhập 3 cuộn'))
    await screen.findByText('Đã nhập 3 cuộn, bỏ qua 2 dòng có lỗi (dòng 26, 27)')
    expect(onClose).toHaveBeenCalled()
    expect(kept.batch.coils).toHaveLength(3)
    await user.click(button('Hoàn tác'))
    await waitFor(() => expect(kept.batch.coils).toHaveLength(0))
  })

  it('are not all named when there are many', async () => {
    const { user } = await open({ errors: [9, 2, 3, 4, 5, 6, 7].map((row) => bad(row)) })
    await user.click(button(importNow))
    await screen.findByText(/, left out 7 rows with errors \(rows 2, 3, 4, 5, 6 and 2 more\)$/)
  })

  it('take their whole run with them, and only the rows that are wrong are named', async () => {
    const run: RunRow = { coil: 'C1', strips: [{ order: 'O1', count: 3 }], consumed_kg: null, keep_remnant: false }
    const errors = [bad(3), { ...bad(2), code: 'run_left_out' }, { ...bad(4), code: 'run_left_out' }]
    const { kept, user } = await open({ kind: 'actual', rows: [run], errors, lang: 'vi' })
    expect(screen.getByText('1 dòng có lỗi. Lần xả nào có dòng lỗi thì bị bỏ qua cả lần.')).toBeTruthy()
    expect(screen.getByText(/^Lần xả nào có dòng lỗi thì cả lần đó không được nhập\./)).toBeTruthy()
    await user.click(button(/^Nhập 1/))
    await screen.findByText(/, bỏ qua cả những lần xả có dòng lỗi \(dòng 3\)$/)
    expect(kept.batch.actual).toEqual([run])
  })

  it('are counted as errors when the server has not sent all of them', async () => {
    await open({ errors: [bad(2), bad(3), { ...bad(0), code: 'more_errors', params: { count: 40 } }] })
    expect(screen.getByText('42 errors in the file.')).toBeTruthy()
  })
})

it('says what the plan can read when it has no use for how much is left over', async () => {
  const run: RunRow = { coil: 'C1', strips: [{ order: 'O1', count: 3 }], consumed_kg: null, keep_remnant: false }
  await open({ kind: 'actual', rows: [run], doubts: [{ code: 'not_used', columns: ['Băng dư (mm)'] }] })
  expect(screen.getByText(/^Not used: Băng dư \(mm\)\. For the leftover the plan only needs yes or no/)).toBeTruthy()
})

describe('prices without a currency', () => {
  it('that can only be dong are asked about before they get into a batch in euros', async () => {
    const { kept, user } = await open({ lang: 'vi' })
    screen.getByText('Tệp không ghi loại tiền, và đơn giá trong tệp không giống giá tính bằng EUR.')
    expect(screen.getByRole<HTMLInputElement>('radio', { name: /^Chuyển lô này sang VND/ }).checked).toBe(true)
    await user.click(button('Nhập 3 cuộn'))
    expect(kept.patches).toEqual([]) // the cost of an hour is still missing
    await user.type(box('Chi phí một giờ chạy máy'), '1500000')
    await user.click(button('Nhập 3 cuộn'))
    await waitFor(() => expect(kept.batch.settings).toMatchObject({ currency: 'VND', price_per_kg: 17_850, line_cost_per_hour: 1_500_000 }))
  })

  it('that cannot be right are pointed out when nobody can guess the currency', async () => {
    await open()
    const notice = screen.getByText(/^The coils have prices around/).closest('[role=status]')
    expect(notice?.textContent).toContain('17,850')
    expect(screen.queryByRole('radio', { name: /^Switch this batch/ })).toBeNull()
  })

  it('that fit the batch are no question', async () => {
    await open({ rows: cheap, lang: 'vi' })
    expect(document.body.textContent).not.toMatch(/loại tiền/)
  })
})

describe('prices in another currency', () => {
  it('asks for the two prices of the rules and saves them together with the rows', async () => {
    const { kept, user } = await open({ currency: 'VND' })
    expect(screen.getByRole<HTMLInputElement>('radio', { name: /^Switch this batch to VND/ }).checked).toBe(true)
    expect(box('Price of metal').value).toBe('17,850') // the middle of the prices in the file
    expect(screen.getByRole('cell', { name: /^18,900\sVND\/kg$/ })).toBeTruthy()

    await user.click(button(importNow))
    expect(kept.patches).toEqual([])
    expect(document.activeElement).toBe(box('One hour of the line'))
    expect(screen.getByRole('alert').textContent).toBe('Fill this in.')

    await user.type(box('One hour of the line'), '1500000')
    await user.click(button(importNow))
    await waitFor(() => expect(kept.patches).toHaveLength(1))
    expect(kept.patches[0]?.settings).toEqual({ ...demo.settings, currency: 'VND', price_per_kg: 17_850, line_cost_per_hour: 1_500_000 })
    expect(kept.patches[0]?.coils).toHaveLength(3)
  })

  it('forgets a text that was refused together with the box it stood in', async () => {
    const { kept, user } = await open({ currency: 'VND' })
    await user.type(box('One hour of the line'), '1500000')
    await user.clear(box('Price of metal'))
    await user.tab()
    await user.click(button(importNow))
    expect(kept.patches).toEqual([])
    expect(document.activeElement).toBe(box('Price of metal'))
    await user.click(screen.getByRole('radio', { name: /^Keep EUR/ }))
    await user.click(screen.getByRole('radio', { name: /^Switch this batch to VND/ }))
    expect(box('Price of metal').value).toBe('17,850')
    await user.click(button(importNow))
    await waitFor(() => expect(kept.patches[0]?.settings).toMatchObject({ price_per_kg: 17_850, line_cost_per_hour: 1_500_000 }))
  })

  it('leaves the rules alone when the numbers really are in the currency of the batch', async () => {
    const { kept, user } = await open({ currency: 'VND' })
    await user.click(screen.getByRole('radio', { name: /^Keep EUR/ }))
    expect(screen.queryByRole('textbox', { name: /^One hour of the line/ })).toBeNull()
    expect(screen.getByRole('cell', { name: /^18,900\sEUR\/kg$/ })).toBeTruthy()
    await user.click(button(importNow))
    await waitFor(() => expect(kept.patches).toHaveLength(1))
    expect(kept.patches[0]).not.toHaveProperty('settings')
  })

  it('says how many coils keep a price in the old currency', async () => {
    const note = () => screen.queryByText(/old prices? in EUR/)?.textContent
    const { user } = await open({ currency: '$', coils: [coil('C1', 1), coil('OLD', 1.2), coil('FREE', null)] })
    expect(screen.getByRole('radio', { name: /^Switch this batch to USD/ })).toBeTruthy()
    expect(note()).toMatch(/^1 coil in the table/) // C1 gets the price of the file
    await user.click(screen.getByRole('radio', { name: 'Keep the row in the table' }))
    expect(note()).toMatch(/^2 coils in the table/)
    await user.click(screen.getByRole('radio', { name: /^Replace all 3 coils/ }))
    expect(note()).toBeUndefined()
  })

  it('asks nothing when the currency is the same', async () => {
    await open({ currency: 'EUR' })
    expect(screen.queryByText(/^The prices in this file are in/)).toBeNull()
  })
})

it('does not start in a box, where a slip of the finger would change it', async () => {
  await open()
  expect(document.activeElement?.textContent).toContain('list.csv')
  expect(document.activeElement?.tagName).toBe('DIV')
})
