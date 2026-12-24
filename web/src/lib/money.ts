import type { CoilRow, Settings } from '../api/types'

/** The usual currencies, for lists to choose from. Any other code of three letters works as well. */
export const CURRENCIES = ['USD', 'EUR', 'VND', 'GBP', 'INR', 'CNY', 'JPY', 'KRW', 'THB', 'IDR', 'MXN', 'BRL', 'CAD', 'AUD', 'PLN', 'TRY']

export function median(values: readonly number[]): number | null {
  const sorted = values.toSorted((a, b) => a - b)
  const [low, high] = [sorted[(sorted.length - 1) >> 1], sorted[sorted.length >> 1]]
  return low === undefined || high === undefined ? null : (low + high) / 2
}

/** The prices the coils have of their own, per kg. */
export const ownPrices = (coils: readonly Pick<CoilRow, 'price_per_kg'>[]): number[] =>
  coils.flatMap((c) => (c.price_per_kg === null ? [] : [c.price_per_kg]))

// No two grades on one line are that far apart, but most currencies are: a dollar is about 25,000 dong.
const TOO_FAR = 20

export type MoneyDoubt =
  | { code: 'coils'; own: number; price: number } // both per kg
  | { code: 'some'; ids: string[]; price: number } // only these, the others are fine
  | { code: 'hour'; hour: number; price: number }

/** Where the amounts cannot belong together, nearly always because some of them are in another currency. */
export function moneyDoubts(
  { price_per_kg: price, line_cost_per_hour: hour }: Pick<Settings, 'price_per_kg' | 'line_cost_per_hour'>,
  coils: readonly Pick<CoilRow, 'id' | 'price_per_kg'>[],
): MoneyDoubt[] {
  const found: MoneyDoubt[] = []
  const far = (own: number | null) => own !== null && (own > price * TOO_FAR || own * TOO_FAR < price)
  const own = median(ownPrices(coils))
  const odd = coils.filter((c) => far(c.price_per_kg))
  if (own !== null && far(own)) found.push({ code: 'coils', own, price })
  else if (odd.length > 0) found.push({ code: 'some', ids: odd.map((c) => c.id), price }) // nearly free steel draws the plan to it
  if (hour > 0 && hour < price) found.push({ code: 'hour', hour, price })
  return found
}
