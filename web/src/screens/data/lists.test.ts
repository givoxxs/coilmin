import { describe, expect, it } from 'vitest'
import type { Batch, CoilRow, OrderRow, RunRow } from '../../api/types'
import { someBatch } from '../../testing/server'
import { coverage } from './coverage'
import { NEW_ROW, type Values } from './fields'
import { revert } from './history'
import { fileFromCopied, isTable, parseCopied } from './paste'
import {
  checkRow, copyId, forbidPair, type ImportMode, importRows, putRow, removeRows, skipRows, type Twins, unknownIds,
} from './rows'

const coil = (id: string, more: Partial<CoilRow> = {}) =>
  ({ ...NEW_ROW.coils, id, grade: 'DC01', thickness_mm: 1, width_mm: 1250, weight_kg: 10_000, ...more }) as CoilRow
const order = (id: string, more: Partial<OrderRow> = {}) =>
  ({ ...NEW_ROW.orders, id, grade: 'DC01', thickness_mm: 1, width_mm: 100, weight_kg: 2000, ...more }) as OrderRow

const values = (row: CoilRow | OrderRow) => row as unknown as Values
const ids = (rows: readonly { id: string }[] = []) => rows.map((r) => r.id)

const batch = someBatch({
  coils: [coil('C1'), coil('C2')],
  orders: [order('O1'), order('O2')],
  constraints: { forbidden: [{ coil: 'C1', order: 'O1' }], skip_coils: ['C1'], skip_orders: ['O2'] },
  actual: [{ coil: 'C1', strips: [{ order: 'O1', count: 3 }], consumed_kg: null, keep_remnant: false }],
})
/** What the server would hold after a patch. */
const after = (patch: Partial<Batch>, base = batch): Batch => ({ ...base, ...patch })

describe('rows', () => {
  it('finds what keeps a row from being saved', () => {
    expect(checkRow('coils', NEW_ROW.coils, new Set())).toEqual({
      id: 'required', grade: 'required', thickness_mm: 'required', width_mm: 'required', weight_kg: 'required',
    })
    expect(checkRow('coils', values(coil('C1')), new Set(['C1']))).toEqual({ id: 'duplicate' })
    expect(checkRow('orders', values(order('O9', { min_strip_kg: 500, max_strip_kg: 400 })), new Set())).toEqual({
      max_strip_kg: 'stripLimits',
    })
    expect(checkRow('orders', values(order('O9')), new Set(['O1']))).toEqual({})
  })

  it('names copies with the next free number', () => {
    expect(copyId('SO-1', new Set(['SO-1']))).toBe('SO-1-2')
    expect(copyId('SO-1', new Set(['SO-1', 'SO-1-2']))).toBe('SO-1-3')
  })

  it('takes a new id over into the exclusions and the plan that was run', () => {
    const patch = putRow(batch, 'coils', 'C1', values(coil('X1')))
    expect(ids(patch.coils)).toEqual(['X1', 'C2'])
    expect(patch.constraints).toEqual({ forbidden: [{ coil: 'X1', order: 'O1' }], skip_coils: ['X1'], skip_orders: ['O2'] })
    expect(patch.actual?.[0]?.coil).toBe('X1')
    expect(putRow(batch, 'orders', 'O1', values(order('X2'))).actual?.[0]?.strips).toEqual([{ order: 'X2', count: 3 }])
  })

  it('leaves everything else alone when only a value changes', () => {
    expect(Object.keys(putRow(batch, 'coils', 'C1', values(coil('C1', { weight_kg: 5 }))))).toEqual(['coils'])
  })

  it('cleans up the exclusions of deleted rows', () => {
    expect(removeRows(batch, 'coils', new Set(['C1']))).toEqual({
      coils: [batch.coils[1]],
      constraints: { forbidden: [], skip_coils: [], skip_orders: ['O2'] },
    })
  })

  it('imports: replaces, or adds and lets the user say which twin stays', () => {
    const table = after({ coils: [coil('C1'), coil('C2', { location: 'A5' })] })
    const read = (mode: ImportMode, twins: Twins) =>
      importRows(table, {
        kind: 'coils', rows: [coil('C2', { weight_kg: 7 }), coil('C3')], given: ['id', 'grade', 'weight_kg'], mode, twins,
      })
    expect(ids(read('replace', 'file').coils)).toEqual(['C2', 'C3'])
    expect(read('replace', 'file').constraints?.skip_coils).toEqual([])
    expect(ids(read('append', 'file').coils)).toEqual(['C1', 'C2', 'C3'])
    // the file says nothing about locations, so the known one stays
    expect(read('append', 'file').coils?.[1]).toMatchObject({ weight_kg: 7, location: 'A5' })
    expect(read('append', 'table').coils?.[1]?.weight_kg).toBe(10_000)
  })

  it('imports a plan that was run in place of the old one or behind it', () => {
    const run: RunRow = { coil: 'C2', strips: [], consumed_kg: null, keep_remnant: true }
    const read = (mode: ImportMode) => importRows(batch, { kind: 'actual', rows: [run], given: ['coil'], mode, twins: 'file' })
    expect(read('append').actual).toHaveLength(2)
    expect(read('replace').actual).toEqual([run])
  })

  it('names coils and orders of a plan that the batch does not have, each once', () => {
    const run = (c: string, o: string): RunRow => ({ coil: c, strips: [{ order: o, count: 1 }], consumed_kg: null, keep_remnant: false })
    expect(unknownIds(batch, [run('C1', 'O1'), run('C9', 'O9'), run('C9', 'O2')])).toEqual(['C9', 'O9'])
  })
})

describe('revert', () => {
  const step = (patch: Partial<Batch>, base = batch) => ({
    before: Object.fromEntries(Object.keys(patch).map((k) => [k, base[k as keyof Batch]])),
    after: patch,
  })

  it('takes back an edit, a new row and a deletion, in place', () => {
    for (const patch of [
      putRow(batch, 'coils', 'C1', values(coil('C1', { weight_kg: 5 }))),
      putRow(batch, 'coils', 'C1', values(coil('X1'))),
      putRow(batch, 'orders', null, values(order('O3'))),
      removeRows(batch, 'coils', new Set(['C1'])),
      importRows(batch, {
        kind: 'coils', rows: [coil('C2', { weight_kg: 7 }), coil('C3')], given: ['id', 'weight_kg'], mode: 'append', twins: 'file',
      }),
      skipRows(batch, 'orders', ['O1'], true),
      forbidPair(batch, 'C1', 'O1', false),
    ]) {
      const now = after(patch)
      expect(after(revert(now, step(patch)), now)).toEqual(batch)
    }
  })

  it('does not care in which order the server sends the fields of a row', () => {
    const patch = putRow(batch, 'orders', null, values(order('O3')))
    const reversed = patch.orders?.map((o) => Object.fromEntries(Object.entries(o).toReversed()) as unknown as OrderRow)
    expect(ids(revert(after({ orders: reversed }), step(patch)).orders)).toEqual(['O1', 'O2'])
  })

  it('leaves alone what has been changed again since', () => {
    const first = putRow(batch, 'coils', 'C1', values(coil('C1', { weight_kg: 5 })))
    const between = after(first)
    const second = after(putRow(between, 'coils', 'C2', values(coil('C2', { weight_kg: 6 }))), between)
    expect(revert(second, step(first)).coils?.map((c) => c.weight_kg)).toEqual([10_000, 6])
    const again = after(putRow(between, 'coils', 'C1', values(coil('C1', { weight_kg: 9 }))), between)
    expect(revert(again, step(first))).toEqual({})
  })

  it('puts back only the settings that the step had changed', () => {
    const now = { ...batch.settings, width_unit: 'in' as const }
    const change = { before: { settings: batch.settings }, after: { settings: now } }
    const later = after({ settings: { ...now, price_per_kg: 9 } })
    expect(revert(later, change).settings).toEqual({ ...batch.settings, price_per_kg: 9 })
  })

  it('never leaves an amount behind in another currency than its own', () => {
    const switched = { ...batch.settings, currency: 'VND', price_per_kg: 17_500, line_cost_per_hour: 1_500_000 }
    const change = { before: { settings: batch.settings }, after: { settings: switched } }
    const dearer = after({ settings: { ...switched, price_per_kg: 18_000, setup_minutes: 7 } })
    expect(revert(dearer, change).settings).toEqual({ ...batch.settings, setup_minutes: 7 })
    // on to a third currency since: that one stays, and so do the amounts, also one that is the same number by chance
    const third = after({ settings: { ...switched, currency: 'JPY', price_per_kg: 110 } })
    expect(revert(third, change)).toEqual({})
  })
})

describe('coverage', () => {
  const settings = {
    ...batch.settings,
    thickness_tolerance_mm: 0.02,
    substitutions: [{ order_grade: 'DC01', coil_grade: 'DC03' }],
  }
  const of = (change: Partial<Batch>) => coverage(someBatch({ settings, ...change }))

  it('compares per grade and thickness, whatever the spelling of the grade', () => {
    const lines = of({
      coils: [coil('A', { grade: 'dc 01', thickness_mm: 1.01 }), coil('B', { grade: 'DC03' }), coil('C', { thickness_mm: 2 })],
      orders: [order('1'), order('2', { kind: 'stock' }), order('3', { grade: 'S235JR' })],
    })
    expect(lines).toEqual([
      expect.objectContaining({ grade: 'DC01', thickness_mm: 1, orders: 2, ordered_kg: 2000, strips_kg: 2000, coils: 2, stock_kg: 20_000 }),
      expect.objectContaining({ grade: 'DC01', thickness_mm: 2, orders: 0, coils: 1 }),
      expect.objectContaining({ grade: 'S235JR', orders: 1, coils: 0, stock_kg: 0 }),
    ])
  })

  it('leaves out what is skipped or cannot be used', () => {
    const lines = of({
      coils: [coil('A'), coil('B'), coil('C')],
      orders: [order('1'), order('2')],
      constraints: { forbidden: [], skip_coils: ['A'], skip_orders: ['1'] },
      issues: [{ level: 'error', scope: 'coil', id: 'B', code: 'coil_too_wide', message: '', params: {} }],
    })
    expect(lines).toEqual([expect.objectContaining({ orders: 1, coils: 1, stock_kg: 10_000 })])
  })
})

describe('copied cells', () => {
  it('tells several cells from a single text', () => {
    expect(['S235JR', 'one line\n', '1,5'].map(isTable)).toEqual([false, false, false])
    expect(['a\tb', 'a\r\nb'].map(isTable)).toEqual([true, true])
  })

  it('reads quotes the way Excel writes them', () => {
    expect(parseCopied('id\tnote\r\nC1\t"two\nlines and ""quotes"""\r\nC2\t5" pipe\r\n')).toEqual([
      ['id', 'note'],
      ['C1', 'two\nlines and "quotes"'],
      ['C2', '5" pipe'],
    ])
    expect(parseCopied('a\t\nb\t')).toEqual([['a', ''], ['b', '']])
  })

  it('makes a file that keeps commas inside a cell', async () => {
    const file = fileFromCopied('Weight\tGrade\n1,234.5\tS235JR', 'Copied')
    expect(file.name).toBe('Copied.csv')
    expect(await file.text()).toBe('"Weight","Grade"\r\n"1,234.5","S235JR"')
    expect(await fileFromCopied('a;b\n1;2', 'x').text()).toBe('a;b\n1;2')
  })
})
