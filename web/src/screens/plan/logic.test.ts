import { describe, expect, it } from 'vitest'
import type { Constraints, Issue, JobEvent } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { nearest } from './ChartFrame'
import { startDraft } from './edits'
import { asWritten, bestPlan, figures, lossOf, scrapOf, standingPlan, steelOf } from './figures'
import { bandFor, edgeOf, mayServe, runnable } from './fits'
import { addEvent, NO_TRACK, startOf, steps, topOf } from './liveTrack'
import { groupRuns, runItems } from './runGroups'
import { scopeOf } from './scope'
import { demoBatch, demoCoils, demoOrders, somePlan } from './testData'
import { sortCheck } from './useDraft'

describe('figures', () => {
  it('always add up as written: loss = floor + open', () => {
    for (const [cost, floor] of [[12570.4, 9950.6], [12570.5, 9949.49], [512.347, 100.999], [0.004, 0]] as const) {
      const { loss, floor: shown, open } = figures(cost, floor, 500_000, 'EUR')
      expect(loss).toBeCloseTo((shown ?? 0) + (open ?? 0), 9)
      expect(shown).toBeLessThanOrEqual(floor)
    }
  })

  it('say nothing about a floor of zero unless nothing was lost', () => {
    expect(figures(5000, 0, 100_000, 'EUR')).toMatchObject({ floor: null, open: null })
    expect(figures(5000, undefined, 100_000, 'EUR').floor).toBeNull()
    expect(figures(0, 0, 100_000, 'EUR')).toMatchObject({ floor: 0, open: 0 })
  })

  it('leave nothing open for a plan on its floor, whatever the cents', () => {
    expect(figures(13_167.6, 13_167.6, 500_000, 'EUR')).toMatchObject({ loss: 13168, floor: 13168, open: 0 })
    expect(figures(13_167.6, 13_167.2, 500_000, 'EUR')).toMatchObject({ floor: 13167, open: 1 })
  })

  it('do not promise a gain when broken rules put the plan below the floor', () => {
    expect(figures(9000, 9950, 500_000, 'EUR').open).toBeNull()
  })

  it('know currencies without cents and data without value', () => {
    expect(figures(512.6, 100.9, 0, 'JPY')).toEqual({ loss: 513, pct: null, floor: 100, floorPct: null, open: 413 })
  })

  it('match the planner for the demo', () => {
    const loss = lossOf(demo.plan.totals, 'EUR')
    expect(loss).toMatchObject({ loss: 13168, floor: 9949, open: 3219 })
    expect(loss.pct).toBeCloseTo(demo.plan.totals.metal_pct ?? 0, 6)
  })
})

it('asWritten rounds the way amounts are shown: cents only below 1000', () => {
  expect([999.994, 999.996, 1234.5, -1234.4, 12.345, -0.126].map((x) => asWritten(x, 'EUR'))).toEqual([999.99, 1000, 1235, -1234, 12.35, -0.13])
  expect(asWritten(12.6, 'VND')).toBe(13)
})

it('steelOf leaves out the charge for short orders, which nobody has paid', () => {
  const { breakdown } = demo.plan.totals
  const totals = { metal_cost: 12_000, metal_value: 400_000, metal_floor: 9000, breakdown: { ...breakdown, shortage: 2000 } }
  expect(steelOf(totals, 'EUR')).toMatchObject({ loss: 10_000, pct: 2.5, floor: 9000, open: 1000 })
  expect(steelOf({ ...totals, metal_cost: 10_500 }, 'EUR').open).toBeNull() // less metal than the floor: only because orders are short
})

it('scrapOf weighs head and tail on both sides of the share, and gives none where they were not weighed', () => {
  expect(scrapOf({ trim_kg: 2000, head_tail_kg: 1000, consumed_kg: 99_000 })).toEqual({ kg: 2000, headTailKg: 1000, pct: 3 })
  expect(scrapOf({ trim_kg: 2000, head_tail_kg: undefined, consumed_kg: 99_000 })).toEqual({ kg: 2000, headTailKg: undefined, pct: null })
  expect(scrapOf({ trim_kg: 0, head_tail_kg: 0, consumed_kg: 0 }).pct).toBeNull()
})

it('standingPlan takes the newest plan that keeps the rules, a broken one only when there is no other', () => {
  const plan = (id: string, feasible: boolean, verified: boolean | null) => ({ id, feasible, verified })
  const [broken, older, refused, good] = [plan('broken', false, null), plan('older', false, null), plan('refused', true, false), plan('good', true, true)]
  expect(standingPlan([refused, broken, good])?.id).toBe('good')
  expect(standingPlan([refused, broken, older])?.id).toBe('broken')
  expect(standingPlan([refused])?.id).toBe('refused')
  expect(standingPlan([])).toBeUndefined()
})

it('bestPlan takes the cheapest plan that can still be trusted', () => {
  const plan = (id: string, total_cost: number, change = {}) => ({
    id, stale: false, feasible: true, verified: true, totals: { ...demo.plan.totals, total_cost }, ...change,
  })
  const plans = [
    plan('dear', 300), plan('good', 200), plan('stale', 100, { stale: true }), plan('broken', 90, { feasible: false, verified: null }),
    plan('refuted', 80, { verified: false }),
  ]
  expect(bestPlan(plans)?.id).toBe('good')
  expect(bestPlan([plan('unchecked', 1, { verified: null })])?.id).toBe('unchecked')
  expect(bestPlan([])).toBeUndefined()
})

describe('what fits on a coil', () => {
  const { settings } = demo
  const none: Constraints = { forbidden: [], skip_coils: [], skip_orders: [] }
  const run = demo.plan.runs[0]
  const coil = demoCoils.find((c) => c.id === run?.coil)
  const order = demoOrders.find((o) => o.id === run?.strips[0]?.order)
  if (!coil || !order) throw new Error('the demo has a first run')

  it('accepts every pair the planner has used', () => {
    for (const { coil: id, strips } of demo.plan.runs) {
      const c = demoCoils.find((x) => x.id === id)
      for (const strip of strips) {
        const o = demoOrders.find((x) => x.id === strip.order)
        expect(c && o && mayServe(settings, none, c, o), `${strip.order} on ${id}`).toBe(true)
      }
    }
  })

  it('refuses what the rules refuse', () => {
    expect(mayServe(settings, { ...none, forbidden: [{ coil: coil.id, order: order.id }] }, coil, order)).toBe(false)
    expect(mayServe(settings, { ...none, skip_orders: [order.id] }, coil, order)).toBe(false)
    expect(mayServe(settings, none, coil, { ...order, grade: 'X999' })).toBe(false)
    expect(mayServe(settings, none, coil, { ...order, thickness_mm: order.thickness_mm + 1 })).toBe(false)
    expect(mayServe(settings, none, coil, { ...order, width_mm: coil.width_mm - 1 })).toBe(false)
    expect(mayServe(settings, none, { ...coil, finish: 'matt' }, { ...order, finish: 'gloss' })).toBe(false)
  })

  it('accepts other spellings, allowed substitutions and an order as wide as the coil', () => {
    expect(mayServe(settings, none, coil, { ...order, grade: ` ${order.grade.toLowerCase()}-` })).toBe(true)
    const swap = { ...settings, substitutions: [{ order_grade: 'X999', coil_grade: coil.grade }] }
    expect(mayServe(swap, none, coil, { ...order, grade: 'X999' })).toBe(true)
    expect(mayServe(settings, none, coil, { ...order, width_mm: coil.width_mm })).toBe(true)
  })

  it('uses the edge trim of the coil before that of the line', () => {
    expect(edgeOf(settings, coil)).toBe(bandFor(settings, coil.thickness_mm)?.edge_trim_mm)
    expect(edgeOf(settings, { ...coil, edge_trim_mm: 0 })).toBe(0)
  })

  it('leaves out coils the line cannot take', () => {
    expect(runnable(settings, none, coil)).toBe(true)
    expect(runnable(settings, { ...none, skip_coils: [coil.id] }, coil)).toBe(false)
    expect(runnable(settings, none, { ...coil, width_mm: settings.max_coil_width_mm + 1 })).toBe(false)
    expect(runnable({ bands: [], max_coil_width_mm: 9999 } as never, none, coil)).toBe(false)
  })
})

describe('the track of a search', () => {
  const progress = (seconds: number, cost: number | null, floor: number): JobEvent => ({ type: 'progress', seconds, phase: 'improve', cost, floor })
  const events: JobEvent[] = [
    { type: 'queued', position: 2 }, { type: 'started', seconds: 60 }, progress(1, null, 10), progress(2, 9000, 50), progress(5, 100, 60),
  ]
  const track = events.reduce(addEvent, NO_TRACK)

  it('collects what the server says', () => {
    expect(track).toMatchObject({ state: 'running', limit: 60, phase: 'improve' })
    expect(track.points).toHaveLength(3)
    expect(addEvent(track, { type: 'result', plan_id: 'p', stopped: 'time' })).toBe(track)
  })

  it('does not let the first poor plans flatten the chart', () => {
    expect(topOf(track.points)).toBe(200)
    expect(topOf([{ s: 1, cost: null, floor: 10 }])).toBe(10)
    expect(topOf([])).toBe(0)
  })

  it('is drawn as a staircase that starts with the first value', () => {
    const cost = track.points.map(({ s, cost: value }) => ({ s, value }))
    expect(steps(cost, 8)).toEqual([
      { s: 2, value: 9000 }, { s: 5, value: 9000 }, { s: 5, value: 100 }, { s: 8, value: 100 },
    ])
    expect(steps([], 8)).toEqual([])
  })

  it('believes the clock of the server only when it agrees with the events', () => {
    const now = Date.parse('2026-12-21T10:00:30Z')
    const seen = [{ at: now - 1000, s: 20 }]
    expect(startOf(now, seen, '2026-12-21T10:00:08Z', 60)).toBe(Date.parse('2026-12-21T10:00:08Z'))
    expect(startOf(now, seen, '2026-12-21T12:00:08Z', 60)).toBe(now - 21_000) // clock of the server two hours ahead
    expect(startOf(now, [], null, 60)).toBe(now)
  })
})

describe('scopeOf', () => {
  it('counts what will be planned and what stays out', () => {
    const [coilA, coilB] = demoCoils
    const [orderA, orderB] = demoOrders
    if (!coilA || !coilB || !orderA || !orderB) throw new Error('the demo has coils and orders')
    const issue = (scope: Issue['scope'], id: string, code: Issue['code'], level: Issue['level']): Issue => ({ level, scope, id, code, message: '', params: {} })
    const batch = demoBatch({
      constraints: { forbidden: [], skip_coils: [coilA.id], skip_orders: [orderA.id] },
      issues: [issue('coil', coilB.id, 'coil_no_order', 'info'), issue('order', orderB.id, 'order_no_grade', 'error')],
      orders: [...demoOrders.filter((o) => o.kind === 'order'), { ...orderA, id: 'S1', kind: 'stock' }],
    })
    const scope = scopeOf(batch)
    expect(scope.coils.count).toBe(demoCoils.length - 2)
    expect(scope.orders.count).toBe(batch.orders.length - 3)
    expect(scope.stock.count).toBe(1)
    expect(scope.setAside).toEqual({ coils: 1, orders: 1 })
    expect(scope.unusable.coils).toBe(1)
    expect(scope.unusable.orders.map((i) => i.id)).toEqual([orderB.id])
  })
})

describe('groupRuns', () => {
  const plan = somePlan()
  const runs = startDraft(plan.runs)
  const saved = sortCheck({ view: plan.view, run_problems: [] }, plan.runs, runs.map((r) => r.key))
  const coils = new Map(demoCoils.map((c) => [c.id, c]))

  it('puts every run into the group of its material and its setup', () => {
    const groups = groupRuns(runItems(runs, saved, coils, new Set()))
    expect(groups.flatMap((g) => g.setups.flat())).toHaveLength(runs.length)
    expect(new Set(groups.map((g) => g.key)).size).toBe(groups.length)
    expect(groups.flatMap((g) => g.setups)).toHaveLength(plan.totals.setups)
    const loss = groups.reduce((sum, g) => sum + (g.loss ?? Number.NaN), 0)
    const { trim, remnant, stock_strips } = plan.totals.breakdown
    expect(loss).toBeCloseTo(trim + remnant + stock_strips, 0)
  })

  it('shows no loss for a group with strips wider than their coil', () => {
    const priced = new Map(saved.runs)
    const first = priced.get('p0')
    if (!first) throw new Error('the demo has a first run')
    priced.set('p0', { ...first, pieces: first.pieces.map((p) => (p.kind === 'edge' ? { ...p, width_mm: -20 } : p)) })
    const groups = groupRuns(runItems(runs, { ...saved, runs: priced }, coils, new Set()))
    expect(groups.filter((g) => g.loss === null)).toHaveLength(1)
  })
})

it('nearest finds the stop under the pointer', () => {
  expect(nearest([0, 10, 30], -5)).toBe(0)
  expect(nearest([0, 10, 30], 19)).toBe(1)
  expect(nearest([0, 10, 30], 21)).toBe(2)
  expect(nearest([0, 10, 30], 99)).toBe(2)
})
