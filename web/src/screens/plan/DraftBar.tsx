import { useRef, useState } from 'react'
import type { Settings } from '../../api/types'
import { Button } from '../../components/Button'
import { Icon } from '../../components/Icon'
import { useBottomBar, useToast } from '../../components/Toast'
import { type Translate, useI18n } from '../../i18n'
import { errorText, whereText } from '../../i18n/describe'
import { NO_VALUE } from '../../lib/format'
import { type Format, useFormat } from '../../lib/useFormat'
import css from './DraftBar.module.css'
import { ruleText } from './ruleText'
import { tooWide } from './runGroups'
import type { Draft } from './useDraft'

/** "EUR 311 more", "EUR 120 less", "no change" */
export function difference(value: number, t: Translate, f: Format): string {
  const shown = f.money(Math.abs(value))
  if (Math.abs(value) < 0.005) return t('plan.draft.same')
  return value > 0 ? t('plan.draft.more', { amount: shown }) : t('plan.draft.less', { amount: shown })
}

/** Stays in view while there are unsaved changes: what they cost, which rules they break, save or throw away. */
export function DraftBar({ draft, settings, saveLabel, onSave, saveUnknown }: {
  draft: Draft
  settings: Settings
  saveLabel: string
  onSave: () => void
  saveUnknown: boolean
}) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const toast = useToast()
  const [listed, setListed] = useState(false)
  const bar = useRef<HTMLDivElement>(null)
  useBottomBar(bar)
  const { priced, before } = draft
  const problems = priced ? [...priced.problems.map((p) => ({ key: `${p.where} ${p.message}`, text: `${whereText(p.where, lang)}: ${ruleText(p, settings, t, f)}` })),
    ...priced.unknown.map((p, i) => ({ key: `u${i}`, text: f.runProblem({ ...p, run: i }) }))] : []

  const senseless = priced !== null && [...priced.runs.values()].some(tooWide)
  const cost = (now: number, then: number | undefined) =>
    senseless ? (
      NO_VALUE
    ) : (
      <>
        {f.money(now)}{' '}
        {then !== undefined && <span className={now > then + 0.005 ? css.worse : css.better}>{difference(now - then, t, f)}</span>}
      </>
    )

  return (
    <div ref={bar} className={css.bar} role="region" aria-label={t('plan.draft.title')}>
      {listed && problems.length > 0 && (
        <ul className={css.problems}>
          {problems.map((p) => (
            <li key={p.key}>{p.text}</li>
          ))}
        </ul>
      )}
      <div className={css.line}>
        <div className={css.what}>
          <strong>{t('plan.draft.title')}</strong>
          <span className="muted small">
            {t('plan.draft.changed', { count: draft.changed.size })}
            {draft.removed > 0 && `, ${t('plan.draft.removed', { count: draft.removed })}`}
          </span>
        </div>
        {priced && (
          <dl className={css.figures} aria-live="polite" aria-busy={draft.checking}>
            <div>
              <dt>{t('plan.money.metal')}</dt>
              <dd>{cost(priced.totals.metal_cost, before?.metal_cost)}</dd>
            </div>
            <div>
              <dt>{t('plan.money.total')}</dt>
              <dd>{cost(priced.totals.total_cost, before?.total_cost)}</dd>
            </div>
            <div>
              <dt>{t('plan.versions.short')}</dt>
              <dd>
                {f.number(priced.totals.orders_short)}
                {before && before.orders_short !== priced.totals.orders_short && (
                  <span className="muted"> {t('plan.draft.was', { before: before.orders_short })}</span>
                )}
              </dd>
            </div>
          </dl>
        )}
        {priced &&
          (problems.length > 0 ? (
            <Button small look="quiet" className={css.broken} aria-expanded={listed} onClick={() => setListed(!listed)}>
              <Icon name="problem" />
              {t('plan.draft.broken', { count: problems.length })}
            </Button>
          ) : (
            <span className={css.fine}>
              <Icon name="check" />
              {t('plan.draft.fine')}
            </span>
          ))}
        {draft.error && <span className={css.worse}>{errorText(draft.error, lang)}</span>}
        <div className={css.buttons}>
          <Button icon="undo" disabled={!draft.undo} onClick={() => draft.undo?.()}>
            {t('do.undo')}
          </Button>
          <Button
            onClick={() => {
              const restore = draft.discard()
              toast({ text: t('plan.draft.discarded'), action: { label: t('do.undo'), run: restore } })
            }}
          >
            {t('plan.draft.discard')}
          </Button>
          <Button look="primary" onClick={onSave} disabled={!priced || (priced.unknown.length > 0 && !saveUnknown)}>
            {saveLabel}
          </Button>
        </div>
      </div>
    </div>
  )
}
