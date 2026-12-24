import { useMemo } from 'react'
import type { Settings, View } from '../../api/types'
import { CoilBar } from '../../components/CoilBar'
import { useI18n } from '../../i18n'
import { assignStripColors } from '../../lib/stripColors'
import { useFormat } from '../../lib/useFormat'
import type { CostlyRun, Reason } from './comparison'
import css from './CostlyRuns.module.css'

/** The runs that lost the most metal, each with its picture, the reason, and what the plan does with that coil. */
export function CostlyRuns({ worst, actual, best, settings, printing }: {
  worst: readonly CostlyRun[]
  actual: View
  best: View | null
  settings: Settings
  printing: boolean
}) {
  const { t } = useI18n()
  const f = useFormat()
  const colors = useMemo(() => assignStripColors([...actual.runs, ...(best?.runs ?? [])]), [actual, best])
  const customers = useMemo(() => new Map(actual.orders.map((o) => [o.id, o])), [actual])
  const scaleMm = Math.max(...worst.map(({ run }) => run.width_mm))

  const why = (reason: Reason): string => {
    const [money, weight] = [f.money(reason.cost), f.weight(reason.kg)]
    if (reason.kind === 'stock') return t('compare.why.stock', { money, weight })
    const width = f.width(reason.width_mm)
    if (reason.kind === 'remnant') return t('compare.why.remnant', { money, weight, width, percent: f.percent(settings.remnant_value_pct, 0) })
    // half a millimetre is rounding, not waste
    return reason.width_mm > reason.needed_mm + 0.5
      ? t('compare.why.trim', { money, weight, width, needed: f.width(reason.needed_mm) })
      : t('compare.why.edge', { money, weight, width })
  }

  return (
    <section className={`panel ${css.costly}`} aria-labelledby="compare-runs">
      <h2 id="compare-runs">{t('compare.worst.title')}</h2>
      <p className="muted">
        {t('compare.worst.share', {
          runs: t('count.runs', { count: worst.length }),
          money: f.money(worst.reduce((sum, { run }) => sum + run.metal_cost, 0)),
        })}
      </p>
      <ol>
        {worst.map(({ run, reasons, same }) => (
          <li key={run.n}>
            <div className={css.name}>
              <span className="muted small">{t('where.run', { run: String(run.n) })}</span>
              <strong>{run.coil}</strong>
              <span className="muted small">
                {run.grade} {f.thickness(run.thickness_mm)}
              </span>
            </div>
            <CoilBar run={run} colors={colors} scaleMm={scaleMm} orders={customers} spelled={printing} />
            <div className={css.loss}>
              <strong>{f.money(run.metal_cost)}</strong>
              <span className="muted small">{t('plan.run.loss')}</span>
            </div>
            <div className={css.why}>
              {reasons.map((reason) => (
                <div key={reason.kind}>{why(reason)}</div>
              ))}
              {best && (
                <div className="muted">
                  {same.length === 0
                    ? t('compare.same.unused')
                    : t('compare.same.loses', { money: f.money(same.reduce((sum, other) => sum + other.metal_cost, 0)) })}
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
