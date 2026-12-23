import type { CostPart, Totals } from '../../api/types'
import { useI18n } from '../../i18n'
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
export function DifferenceTable({ actual, best }: { actual: Totals; best: Totals | null }) {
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
  const amount = (key: Amount, value: (totals: Totals) => number, write: (value: number) => string) => {
    const [now, then] = [value(actual), best ? value(best) : 0]
    return row(key, t(`compare.amount.${key}`), write(now), write(then), signed(now - then, write))
  }
  // the difference of the two amounts as they stand in the row, so that nobody finds it off by one
  const money = (key: string, name: string, value: (totals: Totals) => number, strong = false) => {
    const [now, then] = [asWritten(value(actual), f.units.currency), best ? asWritten(value(best), f.units.currency) : 0]
    const whole = Math.max(Math.abs(now), Math.abs(then)) >= 1000
    return row(key, name, f.money(now), f.money(then), signed(now - then, (x) => f.money(x, whole ? 0 : undefined)), strong)
  }
  const known = (part: CostPart) => actual.breakdown[part] !== undefined
  const cost = (part: CostPart) => money(part, t(`cost.${part}`), (x) => x.breakdown[part] ?? 0)

  return (
    <section className={`panel ${css.table}`} aria-labelledby="compare-costs">
      <h2 id="compare-costs">{t('compare.costs.title')}</h2>
      <table>
        <thead>
          <tr>
            <td />
            <th scope="col">{t('compare.ran')}</th>
            {best && <th scope="col">{t('compare.best')}</th>}
            {best && <th scope="col">{t('compare.costs.difference')}</th>}
          </tr>
        </thead>
        <tbody>
          {METAL_PARTS.map(cost)}
          {money('metal', t('plan.money.metal'), (x) => x.metal_cost, true)}
          {OTHER_PARTS.filter(known).map(cost)}
          {money('total', t('plan.money.total'), (x) => x.total_cost, true)}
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
