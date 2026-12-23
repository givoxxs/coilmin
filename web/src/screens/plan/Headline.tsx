import type { PlanSummary } from '../../api/types'
import { FloorGauge } from '../../components/FloorGauge'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import { lossOf, percentOf } from './figures'
import css from './Headline.module.css'

/** The one sentence this product is about, and the picture of it. */
export function Headline({ plan, broken, groups, locked, missing }: {
  plan: PlanSummary
  broken: number // rules
  groups: { all: number; settled: number } | null
  locked: number // coils the search had to leave as they were
  missing: number // orders without a coil that can be used for them
}) {
  const { t } = useI18n()
  const f = useFormat()
  const { totals } = plan
  const { loss, pct, floor, floorPct, open } = lossOf(totals, f.units.currency)
  const share = (value: number) => `${f.money(value)} (${f.percent(percentOf(value, totals.metal_value))})`
  const { shortage, head_tail = 0 } = totals.breakdown
  const refused = plan.verified === false
  const short = { money: f.money(shortage), count: totals.orders_short, weight: f.weight(totals.short_kg) }
  // a large batch needs a while until every order has found its place
  const early = (plan.stopped === 'time' || plan.stopped === 'user') && shortage > totals.metal_cost / 2

  return (
    <section className={`panel ${css.headline}`} aria-labelledby="plan-loss">
      {refused && (
        <Notice tone="problem" title={t('plan.refused.title')}>
          {t('plan.refused.text')}
        </Notice>
      )}
      <div>
        <h2 id="plan-loss" className={css.loss}>
          {pct === null
            ? t('plan.noMetal')
            : t(refused ? 'plan.refused.loses' : 'plan.loses', { money: f.money(loss), percent: f.percent(pct) })}
        </h2>
        {pct === null ? (
          <p className={css.floor}>
            {t('plan.noMetalText')} {shortage >= 0.005 && t('plan.noMetalShort', short)}
          </p>
        ) : (
          !refused && (
            <p className={css.floor}>
              {floor === null
                ? t('plan.noFloor')
                : open === null
                  ? t('plan.belowFloor', { floor: f.money(floor) })
                  : open === 0
                    ? t('plan.atFloor')
                    : t('plan.aboveFloor', { floor: f.money(floor), percent: f.percent(floorPct), open: f.money(open) })}
            </p>
          )
        )}
        {pct !== null && shortage >= 0.005 && <p className="muted">{t('plan.shortInside', short)}</p>}
        {head_tail >= 0.005 && (
          <p className="muted">{t('plan.headTail', { money: f.money(head_tail), weight: f.weight(totals.head_tail_kg ?? 0) })}</p>
        )}
      </div>
      {pct !== null && !refused && <FloorGauge plan={{ value: loss }} floor={floor} format={share} />}
      <div className={css.facts}>
        <Checked plan={plan} />
        {locked > 0 && <span>{t('plan.lockedInside', { count: locked })}</span>}
        {plan.stopped && !(refused && plan.stopped === 'proven') && (
          <span>
            {t(`stopped.${plan.stopped}`)}
            {plan.seconds !== null && ` (${f.duration(plan.seconds)})`}
            {groups && plan.stopped !== 'proven' && plan.stopped !== 'settled' && `. ${t('plan.groups', groups)}`}
          </span>
        )}
        {plan.kind === 'edited' && <span>{t('plan.byHand')}</span>}
        {missing > 0 && <span className={css.missing}>{t('plan.missing', { count: missing })}</span>}
      </div>
      {early && <Notice title={t('plan.early.title')}>{t('plan.early.text')}</Notice>}
      {!plan.feasible && (
        <Notice tone="warning" title={t('plan.broken', { count: broken })}>
          {t('plan.brokenText')}
        </Notice>
      )}
    </section>
  )
}

function Checked({ plan }: { plan: PlanSummary }) {
  const { t } = useI18n()
  if (plan.verified === false) return null
  if (plan.verified === null) return plan.feasible && plan.totals.metal_pct !== null ? <span>{t('plan.notChecked')}</span> : null
  return (
    <span className={css.checked}>
      <Icon name="check" />
      {t('plan.checked')}
    </span>
  )
}
