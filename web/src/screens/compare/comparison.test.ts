import { describe, expect, it } from 'vitest'
import type { Piece, Totals, ViewOrder, ViewRun } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { demoCoils, demoOrders } from '../plan/testData'
import { compareTotals, costliestRuns, leftOut, reasonsFor, sameWork } from './comparison'

const totals = (metal_cost: number, shortage: number, floor: number | undefined, total_cost = metal_cost + 1000): Totals => ({
  ...demo.plan.totals,
  metal_cost, total_cost, metal_value: 100_000, metal_floor: floor,
  breakdown: { ...demo.plan.totals.breakdown, shortage },
})

describe('compareTotals', () => {
  it('compares metal alone and keeps the charge for short orders beside it', () => {
    const c = compareTotals(totals(8000, 3000, 2000), totals(2500, 100, undefined), 'EUR')
    expect(c).toMatchObject({ actual: { loss: 5000 }, best: { loss: 2400 }, avoidable: 2600, penalty: { ran: 3000, best: 100 }, metalPerDay: 2600, headTail: 0 })
    expect(c.avoidableShare).toBeCloseTo(52, 6) // of the 5000 of metal
    // the proof counts the charge the plan pays for short orders, these figures do not
    expect(c).toMatchObject({ floor: 1900, atMost: 3100, floorApart: null })
  })

  it('leaves the same gap to the floor as the plan page, whatever the plan leaves short', () => {
    for (const shortage of [0, 300, 1900]) {
      const c = compareTotals(totals(8000, 0, 2000), totals(2500, shortage, 2000), 'EUR')
      expect(c.best.loss - (c.floor ?? NaN)).toBe(500)
    }
  })

  it('knows no floor for what was run when that lost less, because it delivered less', () => {
    expect(compareTotals(totals(8000, 7000, 2000), totals(2500, 0, 2000), 'EUR'))
      .toMatchObject({ avoidable: -1500, floor: null, atMost: null, floorApart: 2000 })
  })

  it('has no floor when all of it is the charge for orders that nobody can deliver', () => {
    const c = compareTotals(totals(8000, 3000, 2000), totals(4500, 3000, 2000), 'EUR')
    expect(c).toMatchObject({ floor: null, atMost: null, floorApart: null })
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
    expect(compareTotals(day(8000, 3000, 900), day(2500, 100, 1300), 'EUR')).toMatchObject({ avoidable: 2600, headTail: -400, metalPerDay: 2200 })
    expect(compareTotals(day(2000, 0, 900), day(2100, 0, 100), 'EUR')).toMatchObject({ avoidable: -100, headTail: 800, metalPerDay: 700 })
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

it('leftOut names the orders without a single strip, not those that only lack some weight', () => {
  const order = (id: string, state: 'none' | 'short' | 'ok' | 'stock', short_kg: number, cost: number) => ({ id, state, short_kg, cost })
  const orders = [order('A', 'none', 900, 4500), order('B', 'short', 50, 250), order('C', 'none', 100, 500), order('D', 'ok', 0, 0), order('E', 'stock', 0, 0)]
  expect(leftOut(orders)).toEqual({ ids: ['A', 'C'], cost: 5000 })
  expect(leftOut([])).toEqual({ ids: [], cost: 0 })
})

describe('sameWork', () => {
  const lacking = (short_kg: number, view = demo.hand) => ({ ...view, totals: { ...view.totals, short_kg } }) // demo.hand loses more
  const ordered = demo.hand.orders.filter((o) => o.kind === 'order').reduce((sum, o) => sum + o.target_kg, 0)

  it('holds for a usual day, whose two sides lack a little', () => {
    expect(sameWork(demo.hand, demo.plan)).toBe(true)
    expect(sameWork(lacking(0.019 * ordered), lacking(0, demo.plan))).toBe(true)
  })

  it('takes nearly no weight for nothing when the side that lacks it looks better for that', () => {
    expect(sameWork(lacking(0), lacking(0.001 * ordered, demo.plan))).toBe(true)
    expect(sameWork(lacking(0), lacking(0.003 * ordered, demo.plan))).toBe(false)
    expect(sameWork(lacking(0.003 * ordered, demo.plan), lacking(0))).toBe(false)
    expect(sameWork(lacking(0, demo.plan), lacking(0.003 * ordered))).toBe(true)
  })

  it('looks at metal alone, the charge for what is missing would hide it', () => {
    const ran = lacking(0.01 * ordered, demo.plan)
    const charged = { ...ran, totals: { ...ran.totals, metal_cost: ran.totals.metal_cost + 1e6, breakdown: { ...ran.totals.breakdown, shortage: ran.totals.breakdown.shortage + 1e6 } } }
    expect(sameWork(charged, lacking(0))).toBe(false)
  })

  it('does not hold when one side lacks much more, whichever it is', () => {
    expect(sameWork(lacking(0.021 * ordered), lacking(0, demo.plan))).toBe(false)
    expect(sameWork(lacking(0), lacking(0.021 * ordered, demo.plan))).toBe(false)
  })

  it('holds when both lack the same, and never asks for what is cut for stock', () => {
    expect(sameWork(lacking(0.5 * ordered), lacking(0.5 * ordered, demo.plan))).toBe(true)
    const stock = { ...(demo.hand.orders[0] as ViewOrder), kind: 'stock' as const, target_kg: 100 * ordered }
    expect(sameWork({ ...lacking(0.021 * ordered), orders: [...demo.hand.orders, stock] }, lacking(0, demo.plan))).toBe(false)
  })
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
