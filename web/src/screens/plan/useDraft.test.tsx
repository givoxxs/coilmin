import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { Check, RunRow } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { type Call, fakeServer, refuse } from '../../testing/server'
import { addRun, removeRun, setCount } from './edits'
import { demoBatch, somePlan } from './testData'
import { useDraft } from './useDraft'

const batch = demoBatch()
const plan = somePlan()
const first = plan.runs[0]?.strips[0]
if (!first) throw new Error('the demo has a first run')

/** Answers with the picture of the plan and as total cost the number of strips sent. */
const price = ({ body }: Call): Check => {
  const { runs } = body as { runs: RunRow[] }
  const strips = runs.flatMap((r) => r.strips).reduce((sum, s) => sum + s.count, 0)
  return { feasible: true, view: { ...demo.plan, totals: { ...demo.plan.totals, total_cost: strips } }, run_problems: [], issues: [] }
}
const strips = plan.runs.flatMap((r) => r.strips).reduce((sum, s) => sum + s.count, 0)

const useDemo = ({ rev }: { rev: number }) => useDraft({ name: 'b1.p1', batch: { ...batch, rev }, base: plan.runs, floorFrom: 'p1' })
const start = () => renderHook(useDemo, { initialProps: { rev: 1 } })

beforeEach(() => sessionStorage.clear())

describe('useDraft', () => {
  it('asks nothing while the plan is as it was', async () => {
    const calls = fakeServer({ 'POST /batches/b1/check': price })
    const { result } = start()
    await act(() => new Promise((done) => setTimeout(done, 250)))
    expect(result.current).toMatchObject({ active: false, priced: null, undo: null, checking: false })
    expect(calls).toHaveLength(0)
  })

  it('prices a change, compares it with the untouched plan and keeps the floor of the plan', async () => {
    const calls = fakeServer({ 'POST /batches/b1/check': price })
    const { result } = start()
    act(() => result.current.edit((runs) => setCount(runs, 'p0', first.order, first.count + 1)))
    expect(result.current).toMatchObject({ active: true, checking: true })
    await waitFor(() => expect(result.current.checking).toBe(false))
    await waitFor(() => expect(result.current.before?.total_cost).toBe(strips))
    expect(result.current.priced?.totals.total_cost).toBe(strips + 1)
    expect([...result.current.changed]).toEqual(['p0'])
    for (const { body } of calls) expect(body).toMatchObject({ floor_from: 'p1' })
  })

  it('asks once for quick clicks', async () => {
    const calls = fakeServer({ 'POST /batches/b1/check': price })
    const { result } = start()
    for (let more = 1; more <= 5; more++) act(() => result.current.edit((runs) => setCount(runs, 'p0', first.order, first.count + more)))
    await waitFor(() => expect(result.current.priced?.totals.total_cost).toBe(strips + 5))
    expect(calls).toHaveLength(2) // the change and the untouched plan
  })

  it('undoes step by step and ends when nothing is left', () => {
    fakeServer({ 'POST /batches/b1/check': price })
    const { result } = start()
    act(() => result.current.edit((runs) => setCount(runs, 'p0', first.order, first.count + 1)))
    act(() => result.current.edit((runs) => removeRun(runs, 'p1')))
    expect(result.current).toMatchObject({ removed: 1, active: true })
    act(() => result.current.undo?.())
    expect(result.current).toMatchObject({ removed: 0, active: true })
    act(() => result.current.undo?.())
    expect(result.current).toMatchObject({ active: false, undo: null })
  })

  it('ends by itself when a change is taken back by hand', () => {
    fakeServer({ 'POST /batches/b1/check': price })
    const { result } = start()
    act(() => result.current.edit((runs) => setCount(runs, 'p0', first.order, first.count + 1)))
    act(() => result.current.edit((runs) => setCount(runs, 'p0', first.order, first.count)))
    expect(result.current.active).toBe(false)
  })

  it('survives leaving the tab, and thrown away changes can be brought back', () => {
    fakeServer({ 'POST /batches/b1/check': price })
    const one = start()
    act(() => one.result.current.edit((runs) => addRun(runs, 'C-NEW').runs))
    one.unmount()
    const { result } = start()
    expect(result.current.runs.at(-1)?.coil).toBe('C-NEW')
    let bringBack = () => {}
    act(() => {
      bringBack = result.current.discard()
    })
    expect(result.current.active).toBe(false)
    act(() => bringBack())
    expect(result.current.runs.at(-1)?.coil).toBe('C-NEW')
  })

  it('checks again when the data of the batch changes', async () => {
    const calls = fakeServer({ 'POST /batches/b1/check': price })
    const { result, rerender } = start()
    act(() => result.current.edit((runs) => removeRun(runs, 'p1')))
    await waitFor(() => expect(result.current.checking).toBe(false))
    await waitFor(() => expect(result.current.before).not.toBeNull())
    const before = calls.length
    rerender({ rev: 2 })
    expect(result.current.checking).toBe(true)
    await waitFor(() => expect(result.current.checking).toBe(false))
    expect(calls.length).toBeGreaterThan(before)
  })

  it('tells about a failed check and recovers with the next change', async () => {
    let broken = true
    fakeServer({ 'POST /batches/b1/check': (call) => (broken ? refuse(500, 'internal') : price(call)) })
    const { result } = start()
    act(() => result.current.edit((runs) => removeRun(runs, 'p1')))
    await waitFor(() => expect(result.current.error?.code).toBe('internal'))
    expect(result.current.checking).toBe(false)
    broken = false
    act(() => result.current.edit((runs) => removeRun(runs, 'p2')))
    await waitFor(() => expect(result.current.priced).not.toBeNull())
    expect(result.current.error).toBeNull()
  })
})
