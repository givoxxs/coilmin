import { describe, expect, it } from 'vitest'
import { compareBy, keepOrder, visibleRows } from './tableOrder'

const sorted = <T,>(values: T[], down = false) => values.toSorted(compareBy((v) => v as string | number | null, down, 'en'))

describe('compareBy', () => {
  it('sorts numbers by size and names with numbers as people expect', () => {
    expect(sorted([10, 9, 100])).toEqual([9, 10, 100])
    expect(sorted(['C-10', 'c-9', 'C-100'])).toEqual(['c-9', 'C-10', 'C-100'])
  })

  it('puts missing values last in both directions', () => {
    expect(sorted([null, 2, 1])).toEqual([1, 2, null])
    expect(sorted([null, 2, 1], true)).toEqual([2, 1, null])
    expect(sorted(['', 'b', 'a'], true)).toEqual(['b', 'a', ''])
  })
})

describe('keepOrder', () => {
  const before = ['c', 'a', 'b']

  it('leaves rows where they are when values change', () => expect(keepOrder(before, ['a', 'b', 'c'])).toEqual(before))
  it('closes the gap of a deleted row', () => expect(keepOrder(before, ['b', 'c'])).toEqual(['c', 'b']))
  it('puts a new row at the end', () => expect(keepOrder(before, ['a', 'b', 'c', 'n'])).toEqual([...before, 'n']))
  it('leaves a renamed row in place', () => expect(keepOrder(before, ['a2', 'b', 'c'])).toEqual(['c', 'a2', 'b']))
  it('asks to sort again when the data is replaced', () => expect(keepOrder(before, ['x', 'y', 'z'])).toBeNull())
})

describe('visibleRows', () => {
  const view = { count: 2000, rowHeight: 32, top: 3200, height: 320, keep: -1 }

  it('draws the rows in view and a few around them', () => {
    const rows = visibleRows(view)
    expect(rows).toContain(100)
    expect(rows).toContain(109)
    expect(rows.length).toBeLessThan(40)
  })

  it('keeps the row with the focus wherever it is', () => {
    expect(visibleRows({ ...view, keep: 3 })[0]).toBe(3)
    expect(visibleRows({ ...view, keep: 1500 }).at(-1)).toBe(1500)
    expect(visibleRows({ ...view, keep: 105 })).toEqual(visibleRows(view))
    expect(visibleRows({ ...view, keep: 5000 })).toEqual(visibleRows(view))
  })

  it('stays inside a short or empty list', () => {
    expect(visibleRows({ ...view, count: 3, top: 0 })).toEqual([0, 1, 2])
    expect(visibleRows({ ...view, count: 0, top: 0 })).toEqual([])
  })
})
