import type { CoilRow, OrderRow, Settings, Totals, View, ViewOrder, ViewRun } from '../../api/types'
import { edgeOf } from '../plan/fits'
import { asWritten, type Loss, percentOf, steelOf } from '../plan/figures'

/** Metal alone: the charge for short orders is assumed, nobody has paid it. It stands beside these figures, never in them. */
export type Comparison = {
  actual: Loss
  best: Loss
  /** Metal loss of what was run minus that of the plan; below zero when the plan loses more metal. */
  avoidable: number
  avoidableShare: number // percent of what was lost
  /**
   * The floor, and what a perfect plan could have saved. The proof counts the charge for short orders, these figures do not:
   * without what the plan pays of it, it holds for all plans that deliver as well as this one.
   */
  floor: number | null
  atMost: number | null
  /** That floor when what was run lost less, because it delivered less or broke rules. */
  floorApart: number | null
  /** What the planner charges for short orders. */
  penalty: { ran: number; best: number }
  /** Head and tail scrap of what was run minus that of the plan. Not in `avoidable`, whose floor knows nothing of it. */
  headTail: number
  /** For the projection: all metal, head and tail too. */
  metalPerDay: number
}

const round = (value: number) => Math.round(value * 100) / 100

/** Both sides must be calculated on the same data, and `actual` must carry the floor. */
export function compareTotals(actual: Totals, best: Totals, currency: string): Comparison {
  const rest = (actual.metal_floor ?? -1) - best.breakdown.shortage
  const metal_floor = rest < 0 ? undefined : rest
  const [a, b] = [steelOf({ ...actual, metal_floor }, currency), steelOf({ ...best, metal_floor }, currency)]
  const avoidable = round(a.loss - b.loss)
  const holds = a.open !== null && b.open !== null
  const headTail = round(asWritten(actual.breakdown.head_tail ?? 0, currency) - asWritten(best.breakdown.head_tail ?? 0, currency))
  return {
    actual: a,
    best: b,
    avoidable,
    avoidableShare: percentOf(avoidable, a.loss) ?? 0,
    floor: holds ? a.floor : null,
    atMost: holds ? a.open : null,
    floorApart: holds || b.floor === null ? null : a.floor,
    penalty: { ran: asWritten(actual.breakdown.shortage, currency), best: asWritten(best.breakdown.shortage, currency) },
    headTail,
    metalPerDay: Math.max(0, round(avoidable + headTail)),
  }
}

const steel = ({ metal_cost, breakdown }: Totals) => metal_cost - breakdown.shortage

// of the ordered weight
const SAME = 0.02
const NEARLY_ALL = 0.002

/**
 * Whether both sides cut the same work: they lack about the same weight. Otherwise the one that cut less loses less metal
 * for that alone, so nearly nothing may be missing when it is the one that looks better. Not told by the delivered weight,
 * which differs by what may be delivered beyond the order.
 */
export function sameWork(ran: Pick<View, 'orders' | 'totals'>, best: Pick<View, 'totals'>): boolean {
  const ordered = ran.orders.reduce((sum, o) => sum + (o.kind === 'order' ? o.target_kg : 0), 0)
  const lacks = ran.totals.short_kg - best.totals.short_kg // more than the plan does
  const loses = steel(ran.totals) - steel(best.totals)
  const looksBetter = lacks * loses < 0
  return Math.abs(lacks) <= ordered * (looksBetter ? NEARLY_ALL : SAME)
}

/** Orders that got no strip at all, often because they were for another day, and what the planner charges for them. */
export function leftOut(orders: readonly Pick<ViewOrder, 'id' | 'state' | 'short_kg' | 'cost'>[]): { ids: string[]; cost: number } {
  const none = orders.filter((o) => o.state === 'none' && o.short_kg > 0)
  return { ids: none.map((o) => o.id), cost: none.reduce((sum, o) => sum + o.cost, 0) }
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
