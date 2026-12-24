import { type ReactNode, useCallback, useMemo } from 'react'
import { api } from '../../api/client'
import type { Batch, PlanSummary, View } from '../../api/types'
import { Button, LinkButton } from '../../components/Button'
import { Select } from '../../components/Field'
import { FloorGauge } from '../../components/FloorGauge'
import { Notice } from '../../components/Notice'
import { type ResultFigure, ResultFigures } from '../../components/ResultFigures'
import { useI18n } from '../../i18n'
import { lineName } from '../../i18n/lineName'
import { errorText, whereText } from '../../i18n/describe'
import { to } from '../../lib/router'
import { NO_VALUE } from '../../lib/format'
import { useFormat } from '../../lib/useFormat'
import { useRemote } from '../../lib/useRemote'
import { percentOf, steelOf } from '../plan/figures'
import { ruleText } from '../plan/ruleText'
import { tooWide } from '../plan/runGroups'
import { MoneyWarning } from '../rules/MoneyWarning'
import { compareTotals, costliestRuns, leftOut, sameWork } from './comparison'
import css from './AuditReport.module.css'
import { CostlyRuns } from './CostlyRuns'
import { DifferenceTable } from './DifferenceTable'
import { Projection } from './Projection'
import { usePrinting } from './usePrinting'

const COSTLY = 5
const RULES_LISTED = { screen: 8, paper: 3 }
const ORDERS_LISTED = 8

/** The comparison as a report: on screen, and on two pages of paper. */
export function AuditReport({ batch, plan, plans, onPlan, notices, tools }: {
  batch: Batch
  plan: PlanSummary | null // null: nothing to compare with yet
  plans: readonly PlanSummary[]
  onPlan: (id: string) => void
  notices?: ReactNode
  tools: ReactNode
}) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const printing = usePrinting()
  const { id, rev, actual } = batch
  const [planId, stale] = [plan?.id ?? null, plan?.stale ?? false]

  const load = useCallback(
    async (signal: AbortSignal) => {
      const [ran, stored] = await Promise.all([
        api.check(id, { runs: actual, floor_from: planId }, signal),
        planId === null ? null : api.plan(planId, signal),
      ])
      // both sides on the data of today, and split into the same costs: old plans count head and tail as handling
      const split = (view: View) => view.totals.breakdown.head_tail !== undefined
      const old = stored && (stale || split(ran.view) !== split(stored.view))
      const again = stored && old ? await api.check(id, { runs: stored.runs, floor_from: planId }, signal) : null
      const outdated = again !== null && (!again.feasible || again.run_problems.length > 0)
      const best = outdated ? null : ((again ?? stored)?.view ?? null)
      return { rev, ran, best, outdated, at: new Date().toISOString() }
    },
    [id, rev, actual, planId, stale],
  )
  const { data, error, reload } = useRemote(load)
  const worst = useMemo(
    () => (data ? costliestRuns(data.ran.view.runs, data.best?.runs ?? [], COSTLY, batch) : []),
    [data, batch],
  )

  if (error) {
    return (
      <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
        {errorText(error, lang)}
      </Notice>
    )
  }
  if (!data) return <p className="muted">{t('state.loading')}</p>

  const { ran, best, outdated } = data
  const { currency } = f.units
  const totals = ran.view.totals
  const own = steelOf(totals, currency) // the charge for short orders is assumed: it stands in a line of its own
  const counted = own.pct !== null // otherwise none of the metal that was run is known
  const difference = best && counted ? compareTotals(totals, best.totals, currency) : null
  const percent = (value: number) => f.percent(percentOf(value, totals.metal_value))
  const share = (value: number) => `${f.money(value)} (${percent(value)})`
  const headTail = { ran: totals.breakdown.head_tail ?? 0, best: best?.totals.breakdown.head_tail ?? 0 }
  const problems = ran.view.problems
  const listed = printing ? RULES_LISTED.paper : RULES_LISTED.screen
  const impossible = ran.view.runs.filter(tooWide)
  const sound = impossible.length === 0 // otherwise the loss of what was run is a number without a meaning
  const left = leftOut(ran.view.orders)
  const unplanned = best ? leftOut(best.orders).ids.length : 0
  // otherwise neither side can be called the better one: no difference, no floor and no year is made of the two losses
  const alike = best === null || sameWork(ran.view, best)
  const missing = { ran: f.weight(totals.short_kg), best: f.weight(best?.totals.short_kg ?? 0) }
  const unlike = !alike
    ? t('compare.year.unlike', missing)
    : left.ids.length > 0
      ? t('compare.year.leftOut', { count: left.ids.length })
      : unplanned > 0 ? t('compare.year.unplanned', { count: unplanned }) : null
  const floorApart = difference?.floorApart ?? null
  const figures: ResultFigure[] = !difference ? [] : !alike
    ? [
        { label: t('compare.figure.ran'), value: sound ? f.money(own.loss) : NO_VALUE, detail: sound ? f.percent(own.pct) : undefined },
        { label: t('compare.figure.best'), value: f.money(difference.best.loss), detail: f.percent(difference.best.pct) },
      ]
    : [
        { label: t('compare.figure.ran'), value: sound ? f.money(own.loss) : NO_VALUE, detail: sound ? percent(own.loss) : undefined, mark: 'other' },
        { label: t('compare.figure.best'), value: f.money(difference.best.loss), detail: percent(difference.best.loss), mark: 'plan' },
        {
          label: t('compare.figure.difference'),
          value: sound ? f.money(Math.abs(difference.avoidable)) : NO_VALUE,
          detail: sound
            ? t(difference.avoidable < 0 ? 'compare.figure.more' : 'compare.figure.less', {
                percent: f.percent(Math.abs(difference.avoidableShare), 0),
              })
            : undefined,
          gain: sound && difference.avoidable > 0,
        },
      ]
  const projection = difference && sound && <Projection batch={batch.id} perDay={difference.metalPerDay} headTail={difference.headTail} unlike={unlike} />

  const limits = (
    <section className={printing ? css.limits : `panel ${css.limits}`}>
      <h2>{t('compare.limits.title')}</h2>
      <ul>
        <li>{t('compare.limits.rules')}</li>
        <li>{t('compare.limits.data')}</li>
        <li>{t('compare.limits.setups')}</li>
      </ul>
    </section>
  )

  return (
    <article className={`${css.report} ${printing ? css.paper : ''}`}>
      <header className={css.head}>
        <div>
          <h2>{t('compare.title')}</h2>
          <p className="muted">
            {[
              batch.name,
              lineName(batch.settings.name, t),
              plan && t('compare.againstPlan', { name: plan.name }),
              t('compare.asOf', { date: f.dateTime(data.at) }),
            ]
              .filter(Boolean)
              .join(', ')}
          </p>
        </div>
        <div className={`${css.tools} no-print`}>
          {plans.length > 1 && plan && (
            <Select
              className={css.plans}
              aria-label={t('compare.against')}
              value={plan.id}
              options={plans.map((p) => ({ value: p.id, label: t('compare.againstPlan', { name: p.name }) }))}
              onChange={onPlan}
            />
          )}
          {tools}
          <Button icon="print" look="primary" onClick={() => print()}>{t('compare.print')}</Button>
        </div>
      </header>

      {notices}
      <MoneyWarning settings={batch.settings} coils={batch.coils} rules={to.batch(batch.id, 'rules')} />
      {batch.sample && <Notice title={t('compare.demo.title')}>{t('compare.demo.text')}</Notice>}
      {ran.run_problems.length > 0 && (
        <Notice tone="warning" title={t('compare.uncounted.title', { count: new Set(ran.run_problems.map((p) => p.run)).size })}>
          <p>{t('compare.uncounted.text')}</p>
          {ran.run_problems.slice(0, listed).map((p) => (
            <div key={`${p.run} ${p.message}`}>{f.runProblem(p)}</div>
          ))}
        </Notice>
      )}
      {impossible.length > 0 && (
        <Notice tone="problem" title={t('compare.impossible.title', { count: impossible.length })}>
          {t('compare.impossible.text', {
            coils: [...impossible.slice(0, listed).map((run) => run.coil), ...(impossible.length > listed ? ['…'] : [])].join(', '),
          })}
        </Notice>
      )}
      {problems.length > 0 && (
        <Notice tone="warning" title={t('compare.broken.title', { count: problems.length })}>
          <p>{t('compare.broken.text')}</p>
          <ul className={css.rules}>
            {problems.slice(0, listed).map((p) => (
              <li key={`${p.where} ${p.message}`}>
                {whereText(p.where, lang)}: {ruleText(p, batch.settings, t, f)}
              </li>
            ))}
            {problems.length > listed && <li>{t('compare.broken.more', { count: problems.length - listed })}</li>}
          </ul>
        </Notice>
      )}
      {counted && sound && left.ids.length > 0 && (
        <Notice
          tone="warning"
          title={t('compare.leftOut.title', { count: left.ids.length })}
          actions={
            <LinkButton href={to.batch(batch.id, 'data', { view: 'orders' })} className="no-print">
              {t('compare.leftOut.go')}
            </LinkButton>
          }
        >
          <p>
            {left.ids.slice(0, ORDERS_LISTED).join(', ')}{' '}
            {left.ids.length > ORDERS_LISTED && t('compare.leftOut.more', { count: left.ids.length - ORDERS_LISTED })}
          </p>
          {!alike && <p>{t('compare.unlike.text', missing)}</p>}
          <p>{t('compare.leftOut.text', { money: f.money(left.cost), count: left.ids.length })}</p>
        </Notice>
      )}
      {counted && sound && !alike && best && left.ids.length === 0 && (
        <Notice tone="warning" title={t('compare.unlike.title')}>
          {t('compare.unlike.text', missing)}{' '}
          {t(totals.short_kg > best.totals.short_kg ? 'compare.unlike.ranLess' : 'compare.unlike.planLess')}
        </Notice>
      )}
      {stale && !outdated && (
        <Notice tone="warning" title={t('compare.stale.title', { name: plan?.name ?? '' })}>
          {t(alike ? 'compare.stale.text' : 'compare.stale.unlike')}
        </Notice>
      )}

      {best && plan?.verified === null && (
        <Notice tone="warning" title={t('compare.unchecked.title', { name: plan.name })}>
          {t('compare.unchecked.text')}
        </Notice>
      )}

      <section className={`panel ${css.headline}`}>
        {/* with a plan beside it the figures say the same */}
        <h2 className={difference ? 'sr-only' : undefined}>
          {!sound
            ? t('compare.notCalculated')
            : counted
              ? t('compare.lost', { money: f.money(own.loss), percent: f.percent(own.pct) })
              : t('compare.noMetal')}
        </h2>
        {counted && sound && !difference && totals.breakdown.shortage >= 0.005 && (
          <p>
            {t('compare.penaltyRan', {
              money: f.money(totals.breakdown.shortage),
              count: totals.orders_short,
              weight: f.weight(totals.short_kg),
            })}
          </p>
        )}
        {counted && sound && !difference && headTail.ran >= 0.005 && (
          <p className="muted">{t('plan.headTail', { money: f.money(headTail.ran), weight: f.weight(totals.head_tail_kg ?? 0) })}</p>
        )}
        {difference ? (
          <>
            <ResultFigures figures={figures} />
            {sound && Math.max(difference.penalty.ran, difference.penalty.best) >= 0.005 && (
              <p>
                {t('compare.penalty', { ran: f.money(difference.penalty.ran), best: f.money(difference.penalty.best) })}{' '}
                {/* the weight, not the charge: that one counts an urgent order ten times */}
                {alike && best !== null && best.totals.short_kg > totals.short_kg && difference.avoidable > 0 && t('compare.penaltyMore')}
              </p>
            )}
            {alike && !printing && <span className="small muted">{t('compare.basis')}</span>}
            {sound && alike && !printing && (
              <div className={css.bars}>
                {[
                  { label: t('compare.ran'), amount: own.loss },
                  { label: t('compare.best'), amount: difference.best.loss },
                  { label: t('gauge.floor'), amount: difference.floor },
                ].map(({ label, amount }) => amount !== null && (
                  <div key={label}>
                    <span>{label}</span>
                    <svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true">
                      <rect width={100 * Math.max(0, amount) / Math.max(own.loss, difference.best.loss, 1e-9)} height="10" />
                    </svg>
                    <strong>{f.money(amount)}</strong>
                  </div>
                ))}
              </div>
            )}
            {sound && alike && (
              <details className={css.chart} open={printing}>
                <summary className="no-print">{t('compare.chart')}</summary>
              <FloorGauge
                key={String(printing)}
                plan={{ value: difference.best.loss, label: t('compare.best') }}
                floor={difference.floor}
                floorNote={t('compare.floorNote')}
                noFloor={floorApart !== null ? t('compare.floorApart') : undefined}
                other={{ value: own.loss, label: t('compare.ran') }}
                format={share}
                bare="plans"
              />
              </details>
            )}
            {sound && (
              <div className={css.text}>
                {alike && <p>
                  {difference.avoidable > 0
                    ? t('compare.avoidable', {
                        best: f.money(difference.best.loss),
                        money: f.money(difference.avoidable),
                        percent: f.percent(difference.avoidableShare, 0),
                      })
                    : t('compare.nothingAvoidable', { best: f.money(difference.best.loss) })}{' '}
                  {difference.atMost !== null &&
                    difference.floor !== null &&
                    t('compare.atMost', { floor: f.money(difference.floor), money: f.money(difference.atMost) })}
                </p>}
                {alike && floorApart !== null && <p>{t('compare.floorApartText', { floor: f.money(floorApart) })}</p>}
                {Math.max(headTail.ran, headTail.best) >= 0.005 && (
                  <p>{t('compare.headTail', { ran: f.money(headTail.ran), best: f.money(headTail.best) })}</p>
                )}
                <p>{t(alike ? 'compare.sameBase' : 'compare.ownBase')}</p>
              </div>
            )}
          </>
        ) : best ? null : (
          <div className="row">
            <p>{outdated && plan ? t('compare.outdated', { name: plan.name }) : t('compare.noPlan')}</p>
            <LinkButton look="primary" href={to.batch(batch.id, 'plan')} className="no-print">
              {t('compare.findPlan')}
            </LinkButton>
          </div>
        )}
      </section>

      <div className={counted ? css.columns : undefined}>
        {counted && <DifferenceTable actual={totals} best={best?.totals ?? null} sound={sound} />}
        {!printing && (
          <div className="stack">
            {projection}
            {limits}
          </div>
        )}
      </div>
      {worst.length > 0 && (
        <div className={css.second}>
          <CostlyRuns key={String(printing)} worst={worst} actual={ran.view} best={best} settings={batch.settings} printing={printing} />
        </div>
      )}
      {printing && projection}
      {printing && limits}
    </article>
  )
}
