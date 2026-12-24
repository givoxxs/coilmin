import type { CSSProperties } from 'react'
import type { PlanSummary } from '../../api/types'
import { FloorGauge } from '../../components/FloorGauge'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Notice'
import { type ResultFigure, ResultFigures } from '../../components/ResultFigures'
import { useI18n } from '../../i18n'
import { NO_VALUE } from '../../lib/format'
import { useFormat } from '../../lib/useFormat'
import { figures as costFigures, lossOf, percentOf, scrapOf } from './figures'
import css from './Headline.module.css'

/** The one sentence this product is about, and the picture of it. */
export function Headline({ plan, broken, senseless, groups, locked, missing }: {
  plan: PlanSummary
  broken: number // rules
  senseless: boolean // strips wider than their coil: the loss is then a number without a meaning
  groups: { all: number; settled: number } | null
  locked: number // coils the search had to leave as they were
  missing: number // orders without a coil that can be used for them
}) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const { totals } = plan
  const { loss, pct, floor, floorPct, open } = lossOf(totals, f.units.currency)
  const total = costFigures(totals.total_cost, totals.total_floor, totals.metal_value, f.units.currency)
  const percent = (value: number) => f.percent(percentOf(value, totals.metal_value))
  const share = (value: number) => `${f.money(value)} (${percent(value)})`
  const { shortage, head_tail = 0 } = totals.breakdown
  const refused = plan.verified === false
  const cutShort = plan.stopped === 'broken'
  const short = { money: f.money(shortage), count: totals.orders_short, weight: f.weight(totals.short_kg) }
  // a large batch needs a while until every order has found its place
  const early = (plan.stopped === 'time' || plan.stopped === 'user') && shortage > totals.metal_cost / 2

  const figures: ResultFigure[] = [{ label: t('plan.money.metal'), value: f.money(loss), detail: f.percent(pct), mark: 'plan' }]
  if (floor !== null) figures.push({ label: t('gauge.floor'), value: f.money(floor), detail: open ? t('plan.figure.floor', { percent: f.percent(floorPct) }) : f.percent(floorPct), mark: 'floor' })
  if (open !== null) figures.push({ label: t('gauge.gap'), value: f.money(open), detail: percent(open), mark: 'gap' })
  // by weight, as workshops compare it: the percentage beside it is one of money
  const scrap = scrapOf(totals)
  const weight = scrap.headTailKg === undefined || scrap.pct === null
    ? t('plan.scrapOnly', { scrap: f.weight(scrap.kg) })
    : t('plan.scrap', { scrap: f.weight(scrap.kg), ends: f.weight(scrap.headTailKg), percent: f.percent(scrap.pct, 1) })
  const room = floor === null
    ? t('gauge.noFloor')
    : !plan.feasible
      ? t('plan.floor.rules')
      : open === 0 ? t('plan.floor.reached') : open !== null && t('plan.floor.open', { money: f.money(open) })
  const longest = Math.max(...[total.loss, loss, floor ?? 0].map((value) => f.money(value).length))
  const trusted = pct !== null && !refused && !senseless
  const stopped = plan.stopped && !(refused && plan.stopped === 'proven') && (
    <span>
      {t(`stopped.${plan.stopped}`)}
      {plan.seconds !== null && ` (${f.duration(plan.seconds)})`}
      {groups && plan.stopped !== 'proven' && plan.stopped !== 'settled' && `. ${t('plan.groups', groups)}`}
    </span>
  )
  const noted = (stopped && !cutShort) || (!senseless && (!trusted || !open || head_tail >= 0.005))
  const problems = !plan.feasible && (
    <Notice tone={senseless ? 'problem' : 'warning'} title={t('plan.broken', { count: broken })}>
      {t('plan.brokenText')}
    </Notice>
  )

  return (
    <section className={`panel ${css.headline}`} aria-labelledby="plan-loss">
      {/* the figures below in one sentence, for those who do not see them side by side */}
      <h2 id="plan-loss" className={trusted ? 'sr-only' : undefined}>
        {senseless
          ? t('plan.senseless')
          : pct === null
            ? t('plan.noMetal')
            : t(refused ? 'plan.refused.loses' : 'plan.loses', { money: f.money(loss), percent: f.percent(pct) })}
      </h2>
      {refused && (
        <Notice tone="problem" title={t('plan.refused.title')}>
          {t('plan.refused.text')}
        </Notice>
      )}
      {senseless && problems}
      <div className={css.summary}>
        {trusted && (
          <div className={css.metrics}>
            <div className="keyFigures" style={{ '--longest': longest } as CSSProperties}>
              <div>{t('plan.money.total')} <strong>{f.money(total.loss)}</strong></div>
              <div>{t('plan.money.metal')} <strong>{f.money(loss)}</strong>{shortage >= 0.005 && <small>{t('plan.withShort', { money: f.money(shortage) })}</small>}<small>{weight}</small></div>
              <div>{t('plan.rate')} <strong>{f.percent(pct)}</strong><small>{t('plan.rate.of')}</small></div>
              <div>{t('gauge.floor')} <strong>{floor === null ? NO_VALUE : f.money(floor)}</strong><small>{room}</small></div>
            </div>
            <details className="costAnalysis"><summary>{lang === 'vi' ? 'Phân tích giới hạn tối ưu' : 'Optimization bounds'}</summary>
            <ResultFigures figures={figures} />
            <FloorGauge bare="all" plan={{ value: loss }} floor={floor} format={share} />
            <span className="small muted"><span>{t('plan.basis')}</span> {open !== null && open > 0 && (lang === 'vi' ? 'Chênh lệch là giới hạn lý thuyết, không phải khoản chắc chắn tiết kiệm được.' : 'The gap is a theoretical limit, not guaranteed savings.')}</span>
            </details>
          </div>
        )}
        <div className={css.status}>

          <Checked plan={plan} />
          {missing > 0 && <button type="button" className="jumpIssue" onClick={() => {
            const list = document.querySelector<HTMLDetailsElement>('#unplanned-orders')
            if (list) list.open = true
            const target = list ?? document.getElementById('plan-orders')
            target?.scrollIntoView({block:'center'})
            target?.querySelector('summary')?.focus()
          }}><Icon name="warning" />{t('plan.missing', { count: missing })} →</button>}
          {trusted && shortage >= 0.005 && <span className={css.missing}>{t('plan.shortInside', short)}</span>}
          {/* these change what the figures mean, so they never wait in the fold */}
          {locked > 0 && <span>{t('plan.lockedInside', { count: locked })}</span>}
          {cutShort && <span className={css.missing}>{stopped}</span>}
          {plan.kind === 'edited' && <span>{t('plan.byHand')}</span>}
          {noted && <details open={!trusted || !open}>
            <summary>{t('plan.notes')}</summary>
            <div className={css.text}>
              {senseless ? null : pct === null ? (
                <p>
                  {t('plan.noMetalText')} {shortage >= 0.005 && t('plan.noMetalShort', short)}
                </p>
              ) : (
                !refused &&
                !open && (
                  <p>
                    {floor === null
                      ? t('plan.noFloor')
                      : open === null
                        ? t('plan.belowFloor', { floor: f.money(floor) })
                        : t('plan.atFloor')}
                  </p>
                )
              )}
              {!trusted && !senseless && pct !== null && shortage >= 0.005 && <p>{t('plan.shortInside', short)}</p>}
              {!senseless && head_tail >= 0.005 && (
                <p>{t('plan.headTail', { money: f.money(head_tail), weight: f.weight(totals.head_tail_kg ?? 0) })}</p>
              )}
            </div>
            {stopped && !cutShort && <div className={css.facts}>{stopped}</div>}
          </details>}
        </div>
      </div>
      {early && !senseless && <Notice title={t('plan.early.title')}>{t('plan.early.text')}</Notice>}
      {!senseless && problems}
    </section>
  )
}

function Checked({ plan }: { plan: PlanSummary }) {
  const { t } = useI18n()
  if (plan.verified === false) return null
  if (plan.verified === null) return plan.feasible && plan.totals.metal_pct !== null ? <span>{t('plan.notChecked')}</span> : null
  return (
    <span className={css.checked}>
      <Icon name="verified" />
      {t('plan.checked')}
    </span>
  )
}
