import { NumberField } from '../../components/NumberField'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import { asWritten } from '../plan/figures'
import { useSessionState } from '../plan/useSessionState'
import css from './Projection.module.css'

const NOT_SAID: { days: number | null } = { days: null }

/** One day times the days somebody believes to be like it. Empty until they say how many, and never more than an estimate. */
export function Projection({ batch, perDay, headTail, unlike }: {
  batch: string
  unlike: string | null // why the two sides are not the same day's work: then a year of it would mean nothing
  perDay: number // metal, head and tail included
  headTail: number // the part of it that is head and tail; below zero when the plan scraps more of them
}) {
  const { t } = useI18n()
  const f = useFormat()
  const [{ days }, setDays] = useSessionState(`projection.${batch}`, NOT_SAID)
  return (
    <section className={`panel ${css.projection} ${days === null || unlike ? 'no-print' : ''}`} aria-labelledby="compare-year">
      <h2 id="compare-year">{t('compare.year.title')}</h2>
      {unlike ? (
        <p>{unlike}</p>
      ) : perDay < 0.005 ? (
        <p>{t('compare.year.nothing')}</p>
      ) : (
        <>
          <p>
            {t('compare.year.text', { money: f.money(perDay) })}{' '}
            {Math.abs(headTail) >= 0.005 &&
              t(headTail > 0 ? 'compare.year.headTailLess' : 'compare.year.headTailMore', { money: f.money(Math.abs(headTail)) })}
          </p>
          <NumberField
            className={css.days}
            label={t('compare.year.days')}
            kind="integer"
            value={days}
            min={1}
            max={366}
            optional
            onCommit={(value) => setDays(() => (value === null ? undefined : { days: value }))}
          />
          {days !== null && (
            <p className={css.result} aria-live="polite">
              <strong>{f.money(asWritten(perDay, f.units.currency) * days, 0)}</strong>
              <span>{t('compare.year.estimate', { days })}</span>
            </p>
          )}
        </>
      )}
    </section>
  )
}
