import type { CoilRow, OrderRow, Settings, Totals, ViewOrder, ViewRun } from '../../api/types'
import { edgeOf } from '../plan/fits'
import { asWritten, type Loss, lossOf, percentOf } from '../plan/figures'

export type Comparison = {
  actual: Loss
  best: Loss
  /** Metal loss of what was run minus that of the plan; below zero when the plan loses more metal. */
  avoidable: number
  avoidableShare: number // percent of what was lost
  /** What a perfect plan could have saved: down to the floor. */
  atMost: number | null
  /** The part of `avoidable` that is the charge for short orders, not metal. */
  shortage: number
  /** The rest of `avoidable`: metal alone. */
  metal: number
  /** Head and tail scrap of what was run minus that of the plan. Not in `avoidable`, whose floor knows nothing of it. */
  headTail: number
  /** All costs, with coil handling and setups. */
  total: number
  /** For the projection: all metal, head and tail too. Charges for short orders weigh plans, nobody has spent them. */
  metalPerDay: number
}

const round = (value: number) => Math.round(value * 100) / 100

/** Both sides must be calculated on the same data, and `actual` must carry the floor. */
export function compareTotals(actual: Totals, best: Totals, currency: string): Comparison {
  const [a, b] = [lossOf(actual, currency), lossOf({ ...best, metal_floor: actual.metal_floor }, currency)]
  const avoidable = round(a.loss - b.loss)
  const shortage = round(actual.breakdown.shortage - best.breakdown.shortage)
  const headTail = round(asWritten(actual.breakdown.head_tail ?? 0, currency) - asWritten(best.breakdown.head_tail ?? 0, currency))
  return {
    actual: a,
    best: b,
    avoidable,
    avoidableShare: percentOf(avoidable, a.loss) ?? 0,
    atMost: a.open,
    shortage,
    metal: Math.max(0, round(avoidable - shortage)),
    headTail,
    total: round(actual.total_cost - best.total_cost),
    metalPerDay: Math.max(0, round(avoidable - shortage + headTail)),
  }
}

/** Orders that got no strip at all, often because they were for another day, and what the planner charges for them. */
export function leftOut(orders: readonly Pick<ViewOrder, 'state' | 'short_kg' | 'cost'>[]): { count: number; cost: number } {
  const none = orders.filter((o) => o.state === 'none' && o.short_kg > 0)
  return { count: none.length, cost: none.reduce((sum, o) => sum + o.cost, 0) }
}

export type Reason =
  | { kind: 'trim'; cost: number; kg: number; width_mm: number; needed_mm: number }
  | { kind: 'remnant'; cost: number; kg: number; width_mm: number }
  | { kind: 'stock'; cost: number; kg: number }

export type CostlyRun = { run: ViewRun; reasons: Reason[]; same: ViewRun[] } // same: this coil in the other plan

const MINOR = 0.15 // reasons below this share of the loss are left out

/** Splits the metal loss of one run the way the planner charges it. */
export function reasonsFor(
  run: ViewRun, settings: Settings, coil: CoilRow | undefined, orders: ReadonlyMap<string, Pick<OrderRow, 'kind'>>,
): Reason[] {
  const price = coil?.price_per_kg ?? settings.price_per_kg
  const lost = { trim: { kg: 0, width_mm: 0 }, remnant: { kg: 0, width_mm: 0 }, stock: { kg: 0, width_mm: 0 } }
  for (const piece of run.pieces) {
    const stock = piece.kind === 'strip' && piece.order !== undefined && orders.get(piece.order)?.kind === 'stock'
    const kind = piece.kind === 'remnant' ? 'remnant' : piece.kind === 'strip' ? (stock ? 'stock' : null) : 'trim'
    if (!kind) continue
    lost[kind].kg += piece.kg
    lost[kind].width_mm += piece.width_mm
  }
  const cost = (kg: number, percent: number) => kg * price * (percent / 100)
  const reasons: Reason[] = [
    {
      kind: 'trim',
      ...lost.trim,
      cost: cost(lost.trim.kg, 100 - settings.scrap_value_pct),
      needed_mm: coil ? 2 * edgeOf(settings, coil) : 0,
    },
    { kind: 'remnant', ...lost.remnant, cost: cost(lost.remnant.kg, 100 - settings.remnant_value_pct) },
    { kind: 'stock', kg: lost.stock.kg, cost: cost(lost.stock.kg, settings.stock_strip_cost_pct) },
  ]
  const least = run.metal_cost * MINOR
  return reasons.filter((r) => r.cost > 0.005 && r.cost >= least).toSorted((a, b) => b.cost - a.cost)
}

/** The runs that lost the most metal, the worst first. */
export function costliestRuns(
  actual: readonly ViewRun[], best: readonly ViewRun[], count: number,
  { settings, coils, orders }: { settings: Settings; coils: readonly CoilRow[]; orders: readonly OrderRow[] },
): CostlyRun[] {
  const coilById = new Map(coils.map((c) => [c.id, c]))
  const orderById = new Map(orders.map((o) => [o.id, o]))
  return actual
    .filter((run) => run.metal_cost > 0.005)
    .toSorted((a, b) => b.metal_cost - a.metal_cost)
    .slice(0, count)
    .map((run) => ({
      run,
      reasons: reasonsFor(run, settings, coilById.get(run.coil), orderById),
      same: best.filter((other) => other.coil === run.coil),
    }))
}
