import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../../api/client'
import type { Advice } from '../../api/types'
import type { TabProps } from '../../app/BatchScreen'
import { Button, LinkButton } from '../../components/Button'
import { EmptyState } from '../../components/EmptyState'
import { SelectField } from '../../components/Field'
import { Notice } from '../../components/Notice'
import { Progress } from '../../components/Progress'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { to } from '../../lib/router'
import { MM_PER_IN } from '../../lib/units'
import { useFormat } from '../../lib/useFormat'
import { useRemote } from '../../lib/useRemote'
import css from './BuyingTab.module.css'
import { WidthPanel } from './WidthPanel'
import { bestRanges, byNeed } from './widths'

/** Steps between the widths that are tried, round in the user's unit. */
const STEPS_MM = { mm: [5, 10, 20, 50], in: [0.25, 0.5, 1, 2].map((inch) => inch * MM_PER_IN) }
/** Coarser with many orders: it is quicker, and with little time the server leaves widths out anyway. */
const FIRST_STEP = { few: { mm: 10, in: MM_PER_IN }, many: { mm: 20, in: 2 * MM_PER_IN } }
const MANY_ORDERS = 150

const answers = new Map<string, Advice[]>() // the answer takes a while and the tab is often left and opened again
const ANSWERS_KEPT = 4

/** Which coil width would lose least on the open orders. */
export function BuyingTab({ batch }: TabProps) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const { id, settings, coils, orders, constraints } = batch
  const [step, setStep] = useState(FIRST_STEP[orders.length > MANY_ORDERS ? 'many' : 'few'][f.units.width])
  const asked = useMemo(
    () => JSON.stringify([id, step, settings, coils, orders, constraints]),
    [id, step, settings, coils, orders, constraints],
  )
  const empty = orders.length === 0 // without coils the question is all the more useful

  const load = useCallback(
    async (signal: AbortSignal) => {
      const known = empty ? [] : answers.get(asked)
      if (known) return { asked, advice: known }
      const advice = await api.advice(id, step, signal)
      for (const old of [...answers.keys()].slice(0, 1 - ANSWERS_KEPT)) answers.delete(old)
      answers.set(asked, advice)
      return { asked, advice }
    },
    [asked, empty, id, step],
  )
  const { data, error, reload } = useRemote(load)
  const advice = useMemo(() => data?.advice.toSorted(byNeed), [data])
  const working = !error && data?.asked !== asked

  if (empty || (advice?.length === 0 && !working)) {
    return (
      <div className="panel">
        <EmptyState
          title={empty ? t('buying.empty.title') : t('buying.nothing.title')}
          actions={
            <LinkButton look="primary" href={to.batch(id, 'data')}>
              {t('plan.empty.action')}
            </LinkButton>
          }
        >
          {empty ? t('buying.empty.text') : t('buying.nothing.text')}
        </EmptyState>
      </div>
    )
  }
  return (
    <div className="stack">
      <div className={css.head}>
        <div>
          <h2>{t('buying.title')}</h2>
          <p>{t('buying.intro')}</p>
        </div>
        <SelectField
          className={css.step}
          label={t('buying.step')}
          value={String(step)}
          options={STEPS_MM[f.units.width].map((mm) => ({ value: String(mm), label: f.width(mm) }))}
          onChange={(value) => setStep(Number(value))}
        />
      </div>
      <Notice title={t('buying.assumes.title')}>{t('buying.assumes.text')}</Notice>
      {error && (
        <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
          {errorText(error, lang)}
        </Notice>
      )}
      {working && <Working key={asked} />}
      {advice && advice.length > 1 && (
        <details className={`panel ${css.summary}`} aria-busy={working}>
          <summary>{t('buying.summary')} ({advice.length})</summary>
          <div>
            <table aria-label={t('buying.summary')}>
              <thead><tr>
                <th>{t('buying.material')}</th><th>{t('buying.need')}</th>
                <th>{t('buying.best')}</th><th>{t('buying.loss')}</th>
              </tr></thead>
              <tbody>
                {advice.map((item) => {
                  const [best] = bestRanges(item.widths)
                  return (
                    <tr key={`${item.grade}/${item.thickness_mm}`}>
                      <th scope="row">{item.grade} {f.thickness(item.thickness_mm)}</th>
                      <td>{f.weight(item.weight_kg)}</td>
                      <td>{!best ? '—' : best.from_mm === best.to_mm ? f.width(best.from_mm) :
                        t('buying.range', { from: f.width(best.from_mm, { unit: false }), to: f.width(best.to_mm) })}</td>
                      <td>{best ? f.percent(best.loss_pct) : '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {advice && advice.length > 0 && (
        <div className={css.panels} aria-busy={working}>
          {advice.map((entry) => (
            <WidthPanel key={`${entry.grade} ${entry.thickness_mm}`} advice={entry} />
          ))}
        </div>
      )}
    </div>
  )
}

function Working() {
  const { t } = useI18n()
  const f = useFormat()
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <div className={`panel ${css.working}`}>
      <Progress label={t('buying.working')} value={null} detail={f.duration(seconds)} />
      <p className="muted small">{t('buying.workingNote')}</p>
    </div>
  )
}
