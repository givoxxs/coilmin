import type { Batch, CoilRow, OrderRow, Plan, RunRow, View } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { someBatch } from '../../testing/server'

/** The coils, orders and runs behind the pictures of the demo, so that tests work on a day of real size. */

const rowsOf = (view: View): RunRow[] =>
  view.runs.map((run) => ({
    coil: run.coil,
    strips: run.strips,
    consumed_kg: run.whole ? null : run.consumed_kg,
    keep_remnant: run.keep_remnant,
  }))

export const demoCoils: CoilRow[] = [
  ...new Map(
    [...demo.plan.runs, ...demo.hand.runs].map((run) => [
      run.coil,
      {
        id: run.coil, grade: run.grade, thickness_mm: run.thickness_mm, width_mm: run.width_mm, weight_kg: run.gross_kg,
        location: run.location, finish: '', price_per_kg: null, edge_trim_mm: null,
      } as CoilRow,
    ]),
  ).values(),
]

export const demoOrders: OrderRow[] = demo.plan.orders.map(
  (o) =>
    ({
      id: o.id, customer: o.customer, grade: o.grade, thickness_mm: o.thickness_mm, width_mm: o.width_mm, weight_kg: o.target_kg,
      due: o.due, kind: o.kind, priority: o.priority, finish: '',
    }) as OrderRow,
)

export function somePlan(change: Partial<Plan> = {}): Plan {
  return {
    id: 'p1', batch_id: 'b1', name: 'Plan 1', kind: 'search', created_at: '2026-12-21T09:00:00Z', stale: false, stopped: 'time',
    seconds: 15, feasible: true, verified: true, totals: demo.plan.totals, runs: rowsOf(demo.plan), view: demo.plan, issues: [],
    groups: { all: 7, settled: 2 }, width_unit: 'mm', weight_unit: 'kg',
    ...change,
  }
}

export const handRuns = rowsOf(demo.hand)

export function demoBatch(change: Partial<Batch> = {}): Batch {
  return someBatch({ coils: demoCoils, orders: demoOrders, issues: demo.issues, ...change })
}

/** The entry of a plan in its batch: the plan without its content. */
export function summaryOf({ runs: _runs, view: _view, issues: _issues, groups: _groups, ...summary }: Plan) {
  return summary
}
