import type { CostPart, PlanSummary } from '../../api/types'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import { figures, lossOf } from './figures'
import css from './MoneyTable.module.css'

export const METAL_PARTS: CostPart[] = ['trim', 'remnant', 'stock_strips', 'returned', 'shortage']
/** Not in the metal loss: it has no floor for them. */
export const OTHER_PARTS: CostPart[] = ['head_tail', 'handling', 'setup']

/** Where the money goes: every kind of cost with its bar, the metal loss apart from the rest because only it has a tight floor. */
export function MoneyTable({ plan: { totals, verified } }: { plan: PlanSummary }) {
  const { t } = useI18n()
  const f = useFormat()
  const metal = lossOf(totals, f.units.currency)
  const total = figures(totals.total_cost, totals.total_floor, totals.metal_value, f.units.currency)
  const refused = verified === false
  const most = Math.max(...Object.values(totals.breakdown), 1e-9)

  const amounts: Record<CostPart, string> = {
    trim: f.weight(totals.trim_kg),
    remnant: f.weight(totals.remnant_kg),
    stock_strips: f.weight(totals.stock_strips_kg),
    returned: f.weight(totals.returned_kg),
    shortage: f.weight(totals.short_kg),
    head_tail: f.weight(totals.head_tail_kg ?? 0),
    handling: t('count.coils', { count: totals.coils }),
    setup: t('count.setups', { count: totals.setups }),
  }
  const row = (part: CostPart) => {
    const value = totals.breakdown[part]
    if (value === undefined) return null // an old plan, which counts it as handling
    return (
      <tr key={part} className={value < 0.005 ? css.none : undefined}>
        <th scope="row">{t(`cost.${part}`)}</th>
        <td className={css.amount}>{amounts[part]}</td>
        <td className={css.bar} aria-hidden="true">
          <span style={{ width: `${(value / most) * 100}%` }} />
        </td>
        <td>{f.money(value)}</td>
      </tr>
    )
  }
  const sum = (label: string, value: number, floor: number | null) => (
    <tr className={css.sum}>
      <th scope="row" colSpan={3}>
        {label}
        {!refused && (
          <span className={css.sumFloor}>{floor === null ? t('gauge.noFloor') : t('plan.money.floor', { floor: f.money(floor) })}</span>
        )}
      </th>
      <td>{f.money(value)}</td>
    </tr>
  )

  return (
    <section className={`panel ${css.money}`} aria-labelledby="plan-money">
      <h2 id="plan-money">{t('plan.money.title')}</h2>
      <table>
        <tbody>
          {METAL_PARTS.map(row)}
          {sum(t('plan.money.metal'), metal.loss, metal.floor)}
          {OTHER_PARTS.map(row)}
          {sum(t('plan.money.total'), total.loss, total.floor)}
        </tbody>
      </table>
      {!refused && (
        <>
          <p className="muted small">{t('plan.money.note')}</p>
          <details>
            <summary>{t('plan.limits.title')}</summary>
            <ul>
              <li>{t('plan.limits.rules')}</li>
              <li>{t('plan.limits.data')}</li>
              <li>{t('plan.limits.prices')}</li>
              <li>{t('plan.limits.total')}</li>
            </ul>
          </details>
        </>
      )}
    </section>
  )
}
