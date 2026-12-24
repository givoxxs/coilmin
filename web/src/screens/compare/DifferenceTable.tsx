import type { CostPart, Totals } from '../../api/types'
import { useI18n } from '../../i18n'
import { NO_VALUE, weightAsWritten } from '../../lib/format'
import { useFormat } from '../../lib/useFormat'
import { asWritten } from '../plan/figures'
import { METAL_PARTS, OTHER_PARTS } from '../plan/MoneyTable'
import css from './DifferenceTable.module.css'

type Amount = 'coils' | 'setups' | 'used' | 'headTail' | 'delivered' | 'short' | 'missing'

function signed(difference: number, write: (value: number) => string): string {
  if (Math.abs(difference) < 0.005) return write(0)
  return difference > 0 ? `+${write(difference)}` : write(difference)
}

/** What was run and the plan side by side: each kind of cost, then the quantities behind it. */
export function DifferenceTable({ actual, best, sound = true }: {
  actual: Totals
  best: Totals | null
  sound?: boolean // false: strips wider than their coil were run, and what that metal cost is not known
}) {
  const { t } = useI18n()
  const f = useFormat()

  const row = (key: string, name: string, now: string, then: string, difference: string, strong = false) => (
    <tr key={key} className={strong ? css.sum : undefined}>
      <th scope="row">{name}</th>
      <td>{now}</td>
      {best && <td>{then}</td>}
      {best && <td className={css.difference}>{difference}</td>}
    </tr>
  )
  // the difference of the two values as they stand in the row, so that nobody finds it off by one
  const amount = (key: Amount, value: (totals: Totals) => number, write: (value: number) => string) => {
    const [now, then] = [value(actual), best ? value(best) : 0].map((x) => (write === f.weight ? weightAsWritten(x, f.units.weight) : x)) as [number, number]
    return row(key, t(`compare.amount.${key}`), write(now), write(then), signed(now - then, write))
  }
  const money = (key: string, name: string, value: (totals: Totals) => number, { strong = false, unknown = false } = {}) => {
    const [now, then] = [asWritten(value(actual), f.units.currency), best ? asWritten(value(best), f.units.currency) : 0]
    const whole = Math.max(Math.abs(now), Math.abs(then)) >= 1000
    const difference = unknown ? NO_VALUE : signed(now - then, (x) => f.money(x, whole ? 0 : undefined))
    return row(key, name, unknown ? NO_VALUE : f.money(now), f.money(then), difference, strong)
  }
  const metal: CostPart[] = METAL_PARTS.filter((part) => part !== 'shortage')
  const penalty = actual.breakdown.shortage >= 0.005 || (best?.breakdown.shortage ?? 0) >= 0.005
  const known = (part: CostPart) => actual.breakdown[part] !== undefined
  const cost = (part: CostPart) =>
    money(part, t(`cost.${part}`), (x) => x.breakdown[part] ?? 0, { unknown: !sound && metal.includes(part) })

  return (
    <section className={`panel ${css.table}`} aria-labelledby="compare-costs">
      <h2 id="compare-costs">{t(best ? 'compare.costs.title' : 'compare.costs.ran')}</h2>
      <table>
        <thead>
          <tr>
            <td />
            <th scope="col">{t('compare.ran')}</th>
            {best && <th scope="col">{t('compare.best')}</th>}
            {best && <th scope="col">{t('compare.costs.column')}</th>}
          </tr>
        </thead>
        <tbody>
          {metal.map(cost)}
          {money('metal', t('compare.costs.metal'), (x) => x.metal_cost - x.breakdown.shortage, { strong: true, unknown: !sound })}
          {OTHER_PARTS.filter(known).map(cost)}
          {penalty && money('shortage', t('compare.costs.penalty'), (x) => x.breakdown.shortage, { unknown: !sound })}
          {money('total', t(penalty ? 'compare.costs.total' : 'plan.money.total'), (x) => x.total_cost, { strong: true, unknown: !sound })}
        </tbody>
        <tbody>
          {amount('coils', (x) => x.coils, f.number)}
          {amount('setups', (x) => x.setups, f.number)}
          {amount('used', (x) => x.consumed_kg, f.weight)}
          {known('head_tail') && amount('headTail', (x) => x.head_tail_kg ?? 0, f.weight)}
          {amount('delivered', (x) => x.delivered_kg, f.weight)}
          {amount('short', (x) => x.orders_short, f.number)}
          {amount('missing', (x) => x.short_kg, f.weight)}
        </tbody>
      </table>
    </section>
  )
}
