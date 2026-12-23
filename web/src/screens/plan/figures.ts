import type { Totals } from '../../api/types'
import { currencyDigits } from '../../lib/format'

export type Loss = {
  loss: number
  pct: number | null // null: no metal is used, so there is nothing to take a percentage of
  floor: number | null // null: nothing useful has been proven
  floorPct: number | null
  open: number | null // what is still on the table; null also when a broken rule put the plan below the floor
}

/** null and not 0: a plan without metal has not worked without loss. */
export const percentOf = (part: number, whole: number): number | null => (whole > 0 ? (part / whole) * 100 : null)

/**
 * Loss, floor and the difference, rounded the way they are written so that the three always add up on screen.
 * The floor is rounded down: "nobody can lose less than" must stay true to the last digit.
 */
export function lossOf(totals: Pick<Totals, 'metal_cost' | 'metal_value' | 'metal_floor'>, currency: string): Loss {
  return figures(totals.metal_cost, totals.metal_floor, totals.metal_value, currency)
}

/** An amount the way it is written: with cents only below 1000. */
export function asWritten(amount: number, currency: string): number {
  const unit = Math.abs(amount) >= 999.995 ? 1 : 10 ** currencyDigits(currency)
  return Math.round(amount * unit) / unit
}

export function figures(cost: number, proven: number | undefined, value: number, currency: string): Loss {
  const unit = cost >= 999.995 ? 1 : 10 ** currencyDigits(currency)
  const loss = Math.round(cost * unit) / unit
  // a floor of zero says nothing, unless the plan loses nothing either
  const useful = proven !== undefined && (proven * unit >= 1 || loss === 0)
  const floor = useful ? Math.floor(proven * unit + 1e-6) / unit : null
  return {
    loss,
    pct: percentOf(cost, value),
    floor,
    floorPct: floor === null ? null : percentOf(floor, value),
    open: floor === null || floor > loss ? null : Math.round((loss - floor) * unit) / unit,
  }
}

/** The plan to show first in a comparison: up to date, breaks no rule, costs least in total. */
export function bestPlan<P extends { stale: boolean; feasible: boolean; verified: boolean | null; totals: Pick<Totals, 'total_cost'> }>(
  plans: readonly P[],
): P | undefined {
  return plans
    .filter((p) => !p.stale && p.feasible && p.verified !== false)
    .reduce<P | undefined>((best, p) => (best && best.totals.total_cost <= p.totals.total_cost ? best : p), undefined)
}
