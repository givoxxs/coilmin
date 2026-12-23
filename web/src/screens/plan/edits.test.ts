import { describe, expect, it } from 'vitest'
import type { Problem, RunProblem, RunRow, ViewRun } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { addRun, changes, matchRuns, removeRun, reuse, setConsumed, setCount, setLeftover, sortProblems, startDraft, toRows } from './edits'

const plan: RunRow[] = [
  { coil: 'C1', strips: [{ order: 'A', count: 2 }, { order: 'B', count: 1 }], consumed_kg: null, keep_remnant: false },
  { coil: 'C2', strips: [{ order: 'A', count: 3 }], consumed_kg: 4000, keep_remnant: true },
  { coil: 'C2', strips: [{ order: 'B', count: 4 }], consumed_kg: 5000, keep_remnant: false },
]
const start = startDraft(plan)

describe('changing runs', () => {
  it('changes one count and leaves every other run the same object', () => {
    const after = setCount(start, 'p0', 'A', 3)
    expect(after[0]?.strips).toEqual([{ order: 'A', count: 3 }, { order: 'B', count: 1 }])
    expect(after[1]).toBe(start[1])
    expect(start[0]?.strips[0]?.count).toBe(2)
  })

  it('takes an order out at 0 and adds one that was not on the coil', () => {
    expect(setCount(start, 'p0', 'A', 0)[0]?.strips).toEqual([{ order: 'B', count: 1 }])
    expect(setCount(start, 'p1', 'Z', 1)[1]?.strips).toEqual([{ order: 'A', count: 3 }, { order: 'Z', count: 1 }])
  })

  it('never sends counts the server refuses', () => {
    expect(setCount(start, 'p1', 'A', -4)[1]?.strips).toEqual([])
    expect(setCount(start, 'p1', 'A', 9999)[1]?.strips).toEqual([{ order: 'A', count: 500 }])
    expect(setCount(start, 'p1', 'A', 2.4)[1]?.strips).toEqual([{ order: 'A', count: 2 }])
  })

  it('gives a new run a key nobody has, also after another one was removed', () => {
    const one = addRun(start, 'C8')
    const two = addRun(one.runs, 'C9')
    const three = addRun(removeRun(two.runs, one.key), 'C10')
    expect(new Set(three.runs.map((r) => r.key)).size).toBe(three.runs.length)
    expect(three.runs.at(-1)).toMatchObject({ coil: 'C10', strips: [], consumed_kg: null, keep_remnant: false })
  })
})

describe('changes', () => {
  it('finds nothing when a change was taken back', () => {
    const there = setLeftover(setConsumed(setCount(start, 'p0', 'A', 5), 'p1', null), 'p1', false)
    expect([...changes(plan, there).keys]).toEqual(['p0', 'p1'])
    const back = setLeftover(setConsumed(setCount(there, 'p0', 'A', 2), 'p1', 4000), 'p1', true)
    expect(changes(plan, back)).toEqual({ keys: new Set(), removed: 0 })
  })

  it('does not care in which order the strips are listed', () => {
    const swapped = setCount(setCount(start, 'p0', 'A', 0), 'p0', 'A', 2)
    expect(swapped[0]?.strips[0]?.order).toBe('B')
    expect(changes(plan, swapped).keys.size).toBe(0)
  })

  it('counts removed and new runs', () => {
    const { runs, key } = addRun(removeRun(start, 'p2'), 'C9')
    expect(changes(plan, runs)).toEqual({ keys: new Set([key]), removed: 1 })
  })
})

it('leaves coils without strips out of what is sent', () => {
  const { runs } = addRun(start, 'C9')
  expect(toRows(runs)).toEqual({ rows: plan, keys: ['p0', 'p1', 'p2'] })
  expect(toRows(setCount(start, 'p1', 'A', 0)).keys).toEqual(['p0', 'p2'])
})

describe('answers of the server', () => {
  const picture = (n: number, coil: string) => ({ n, coil }) as ViewRun
  const lost = (run: number, code: string, params: object = {}) => ({ run, code, message: '', params }) as RunProblem

  it('belong to the right runs when some were left out', () => {
    // run 0 has an unknown coil, run 2 lost its only order: the server answers with one picture for run 1
    const check = {
      view: { ...demo.plan, runs: [picture(1, 'C2')] },
      run_problems: [lost(0, 'run_unknown_coil', { coil: 'C1' }), lost(2, 'run_unknown_order', { order: 'B' })],
    }
    const { byKey, keyOf } = matchRuns(plan, ['p0', 'p1', 'p2'], check)
    expect(keyOf).toEqual(['p1'])
    expect(byKey).toEqual(new Map([['p1', picture(1, 'C2')]]))
  })

  it('keep a run that only lost one of its orders', () => {
    const check = {
      view: { ...demo.plan, runs: [picture(1, 'C1'), picture(2, 'C2'), picture(3, 'C2')] },
      run_problems: [lost(0, 'run_unknown_order', { order: 'A' })],
    }
    expect(matchRuns(plan, ['p0', 'p1', 'p2'], check).keyOf).toEqual(['p0', 'p1', 'p2'])
  })

  it('are sorted to runs, coils and orders', () => {
    const problem = (code: Problem['code'], where: string): Problem => ({ code, where, message: '' })
    const byKey = new Map([['p0', picture(1, 'C1')], ['p1', picture(2, 'C2')], ['p2', picture(3, 'C2')]])
    const { byRun, byOrder } = sortProblems(
      [problem('R3', 'run 1, coil C1'), problem('R6', 'coil C2'), problem('R8', 'order A 7'), problem('R1', 'run 9')],
      ['p0', 'p1', 'p2'],
      byKey,
    )
    const codes = (key: string) => byRun.get(key)?.map((p) => p.code)
    expect([codes('p0'), codes('p1'), codes('p2')]).toEqual([['R3'], ['R6'], ['R6']])
    expect([...byOrder.keys()]).toEqual(['A 7'])
  })

  it('reuse the pictures that did not change, so they need no new drawing', () => {
    const old = new Map([['p0', picture(1, 'C1')], ['p1', picture(2, 'C2')]])
    const now = reuse(old, new Map([['p0', picture(1, 'C1')], ['p1', picture(3, 'C2')]]))
    expect(now.get('p0')).toBe(old.get('p0'))
    expect(now.get('p1')).toEqual(picture(3, 'C2'))
  })
})
