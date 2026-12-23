import { describe, expect, it } from 'vitest'
import type { Piece, Totals, ViewRun } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { demoCoils, demoOrders } from '../plan/testData'
import { compareTotals, costliestRuns, leftOut, reasonsFor } from './comparison'

const totals = (metal_cost: number, shortage: number, floor: number | undefined, total_cost = metal_cost + 1000): Totals => ({
  ...demo.plan.totals,
  metal_cost, total_cost, metal_value: 100_000, metal_floor: floor,
  breakdown: { ...demo.plan.totals.breakdown, shortage },
})

describe('compareTotals', () => {
  it('splits the avoidable part into metal and the charge for short orders', () => {
    const c = compareTotals(totals(8000, 3000, 2000, 12_000), totals(2500, 100, undefined, 5000), 'EUR')
    expect(c).toMatchObject({ avoidable: 5500, atMost: 6000, shortage: 2900, metal: 2600, metalPerDay: 2600, headTail: 0, total: 7000 })
    expect(c.avoidableShare).toBeCloseTo(68.75, 6)
    expect(c.best).toMatchObject({ floor: 2000, open: 500 }) // the floor holds for both sides
  })

  it('never projects a gain in metal that is not there', () => {
    expect(compareTotals(totals(8000, 6000, 1000), totals(3000, 0, 1000), 'EUR').metalPerDay).toBe(0)
    const worse = compareTotals(totals(2000, 0, 1000), totals(2500, 0, 1000), 'EUR')
    expect(worse).toMatchObject({ avoidable: -500, metalPerDay: 0 })
  })

  it('counts head and tail as metal saved in a year only, not in the part that has a floor', () => {
    const day = (cost: number, shortage: number, head_tail: number) => {
      const t = totals(cost, shortage, 1000)
      return { ...t, breakdown: { ...t.breakdown, head_tail } }
    }
    expect(compareTotals(day(8000, 3000, 900), day(2500, 100, 1300), 'EUR')).toMatchObject({ avoidable: 5500, metal: 2600, headTail: -400, metalPerDay: 2200 })
    expect(compareTotals(day(2000, 0, 900), day(2100, 0, 100), 'EUR')).toMatchObject({ avoidable: -100, metal: 0, headTail: 800, metalPerDay: 700 })
  })

  it('works without a floor and without any loss', () => {
    expect(compareTotals(totals(8000, 0, undefined), totals(2500, 0, undefined), 'EUR').atMost).toBeNull()
    expect(compareTotals(totals(0, 0, 0), totals(0, 0, 0), 'EUR')).toMatchObject({ avoidable: 0, avoidableShare: 0, atMost: 0 })
  })
})

describe('reasonsFor', () => {
  const { settings } = demo
  const orders = new Map(demoOrders.map((o) => [o.id, o]))

  it('explains the whole loss of real runs', () => {
    // the pictures do not tell the price of a coil, but a split like the planner's gives the same price for all its runs
    const prices = new Map<string, number[]>()
    const runs = [...demo.plan.runs, ...demo.hand.runs]
    for (const run of runs.filter((r) => r.metal_cost > 50)) { // weights are rounded to 100 g, too coarse for less
      const all = reasonsFor({ ...run, metal_cost: 0 }, { ...settings, price_per_kg: 1 }, undefined, orders)
      const price = run.metal_cost / all.reduce((sum, r) => sum + r.cost, 0)
      prices.set(run.coil, [...(prices.get(run.coil) ?? []), price])
    }
    const often = [...prices].filter(([, list]) => list.length > 1)
    expect(often.length).toBeGreaterThan(5)
    for (const [coil, list] of often) for (const price of list) expect(price / (list[0] ?? 0), coil).toBeCloseTo(1, 2)
  })

  it('names only what matters, the largest first', () => {
    const piece = (kind: Piece['kind'], kg: number, order?: string): Piece => ({ kind, kg, width_mm: kg / 10, from_mm: 0, to_mm: 0, order })
    const run = { ...demo.plan.runs[0], metal_cost: 1000, pieces: [piece('edge', 1), piece('strip', 900, 'S'), piece('scrap', 500), piece('strip', 5000, 'A')] } as ViewRun
    const kinds = reasonsFor(run, { ...settings, price_per_kg: 1, scrap_value_pct: 0, stock_strip_cost_pct: 100 }, undefined, new Map([['S', { kind: 'stock' }], ['A', { kind: 'order' }]]))
    expect(kinds.map((r) => [r.kind, r.kg])).toEqual([['stock', 900], ['trim', 501]])
    const tiny = reasonsFor({ ...run, pieces: [piece('edge', 100)] }, settings, undefined, new Map())
    expect(tiny).toEqual([]) // 10 % of the loss is not worth a line
  })
})

it('leftOut counts the orders without a single strip, not those that only lack some weight', () => {
  const order = (state: 'none' | 'short' | 'ok' | 'stock', short_kg: number, cost: number) => ({ state, short_kg, cost })
  expect(leftOut([order('none', 900, 4500), order('none', 100, 500), order('short', 50, 250), order('ok', 0, 0), order('stock', 0, 0)])).toEqual({ count: 2, cost: 5000 })
  expect(leftOut([])).toEqual({ count: 0, cost: 0 })
})

it('costliestRuns lists the worst runs with the same coil in the other plan', () => {
  const worst = costliestRuns(demo.hand.runs, demo.plan.runs, 5, { settings: demo.settings, coils: demoCoils, orders: demoOrders })
  expect(worst).toHaveLength(5)
  const costs = worst.map((w) => w.run.metal_cost)
  expect(costs).toEqual(costs.toSorted((a, b) => b - a))
  expect(costs[0]).toBe(Math.max(...demo.hand.runs.map((r) => r.metal_cost)))
  for (const { run, same, reasons } of worst) {
    expect(reasons.length).toBeGreaterThan(0)
    expect(same.map((r) => r.n)).toEqual(demo.plan.runs.filter((r) => r.coil === run.coil).map((r) => r.n))
  }
})
