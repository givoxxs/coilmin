import type { Batch, Issue, PlanIssue } from '../../api/types'

type Amount = { count: number; kg: number }

export type Scope = {
  coils: Amount
  orders: Amount
  stock: Amount // stock strips that may fill up leftover width
  setAside: { coils: number; orders: number } // by the user, on the Data tab
  unusable: { coils: number; orders: Issue[] } // no partner or against the rules of the line
}

const total = (rows: readonly { weight_kg: number }[]): Amount => ({
  count: rows.length,
  kg: rows.reduce((sum, row) => sum + row.weight_kg, 0),
})

/** An order without a coil that can be used for it, so that it is in no plan. */
export const isLeftOut = (issue: Issue) => issue.scope === 'order' && issue.level === 'error'

export const leftToday = ({ issues, orders }: Pick<Batch, 'issues' | 'orders'>): PlanIssue[] =>
  issues.filter(isLeftOut).map((issue) => ({ ...issue, order: orders.find((o) => o.id === issue.id) }))

/** What a search would work on, from the batch and the data check the server made of it. */
export function scopeOf({ coils, orders, constraints, issues }: Pick<Batch, 'coils' | 'orders' | 'constraints' | 'issues'>): Scope {
  const [skipCoils, skipOrders] = [new Set(constraints.skip_coils), new Set(constraints.skip_orders)]
  const badCoils = new Set(issues.filter((i) => i.scope === 'coil' && (i.level === 'error' || i.code === 'coil_no_order')).map((i) => i.id))
  const badOrders = issues.filter(isLeftOut)
  const badIds = new Set(badOrders.map((i) => i.id))
  const wanted = orders.filter((o) => !skipOrders.has(o.id) && !badIds.has(o.id))
  return {
    coils: total(coils.filter((c) => !skipCoils.has(c.id) && !badCoils.has(c.id))),
    orders: total(wanted.filter((o) => o.kind === 'order')),
    stock: total(wanted.filter((o) => o.kind === 'stock')),
    setAside: {
      coils: coils.filter((c) => skipCoils.has(c.id)).length,
      orders: orders.filter((o) => skipOrders.has(o.id)).length,
    },
    unusable: { coils: coils.filter((c) => badCoils.has(c.id) && !skipCoils.has(c.id)).length, orders: badOrders },
  }
}
