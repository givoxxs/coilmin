import { memo, type ReactNode } from 'react'
import type { CoilRow, OrderRow, Problem, Settings, ViewRun } from '../../api/types'
import { IconButton } from '../../components/Button'
import { CoilBar } from '../../components/CoilBar'
import { Icon } from '../../components/Icon'
import { useI18n } from '../../i18n'
import type { StripColors } from '../../lib/stripColors'
import { useFormat } from '../../lib/useFormat'
import type { DraftRun } from './edits'
import css from './RunCard.module.css'
import { ruleText } from './ruleText'
import { tooWide } from './runGroups'

export const runAnchor = (key: string) => `run-${key}`

/** What a click does; the same object for the whole life of the list, so that cards are not drawn again for it. */
export type RunActions = {
  open: (key: string) => void
  pick: (order: string) => void
  lock?: (coil: string, locked: boolean) => void
}

/** One run: coil, bar to scale, loss. With `children` it is open and shows them below. */
export const RunCard = memo(function RunCard({
  row, run, coil, changed, problems, locked, picked, colors, scaleMm, customers, settings, actions, children,
}: {
  row: DraftRun
  run: ViewRun | null
  coil: CoilRow | undefined
  changed: boolean
  problems: readonly Problem[]
  locked: boolean
  picked: string | null // the chosen order, if this run cuts it
  colors: StripColors
  scaleMm: number
  customers: ReadonlyMap<string, Pick<OrderRow, 'customer'>>
  settings: Settings
  actions: RunActions
  children?: ReactNode
}) {
  const { t } = useI18n()
  const f = useFormat()
  const open = Boolean(children)
  const name = run ? t('where.run', { run: String(run.n) }) : t('plan.run.new')
  const place = run?.location || coil?.location
  const weight = run?.gross_kg ?? coil?.weight_kg
  return (
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions, jsx-a11y/click-events-have-key-events -- the title is a button that does the same
    <div
      id={runAnchor(row.key)}
      data-picked={picked !== null || undefined}
      className={[css.card, open && css.open, problems.length > 0 && css.broken].filter(Boolean).join(' ')}
      onClick={(e) => !(e.target as Element).closest('button, a, input, select, label, [data-detail]') && actions.open(row.key)}
    >
      <button type="button" className={css.title} aria-expanded={open} onClick={() => actions.open(row.key)}>
        <span className={css.name}>
          {name}
          {changed && <span className={css.changed}>{t('plan.run.changed')}</span>}
        </span>
        <span className={css.coil}>{row.coil}</span>
        <span className="muted small">{[place, weight !== undefined && f.weight(weight)].filter(Boolean).join(', ')}</span>
      </button>
      <div className={css.bar}>
        {run ? (
          <CoilBar run={run} colors={colors} scaleMm={scaleMm} orders={customers} selected={picked} onSelect={actions.pick} />
        ) : (
          <p className="muted">{row.strips.length === 0 ? t('plan.run.empty') : t('plan.run.unknown')}</p>
        )}
      </div>
      <div className={css.loss}>
        {run && !tooWide(run) && (
          <>
            <span className="figure">{f.money(run.metal_cost)}</span>
            <span className="muted small">{t('plan.run.loss')}</span>
          </>
        )}
      </div>
      <div className={css.tools}>
        {actions.lock && run && (
          <IconButton
            small
            icon={locked ? 'lock' : 'unlock'}
            label={locked ? t('plan.run.unlock') : t('plan.run.lock')}
            aria-pressed={locked}
            className={locked ? css.locked : undefined}
            onClick={() => actions.lock?.(row.coil, !locked)}
          />
        )}
        <span className={css.arrow}>
          <Icon name="down" />
        </span>
      </div>
      {problems.length > 0 && (
        <ul className={css.problems}>
          {problems.map((p) => (
            <li key={p.message}>
              <Icon name="problem" size={14} />
              {ruleText(p, settings, t, f)}
            </li>
          ))}
        </ul>
      )}
      {children && (
        <div className={css.detail} data-detail>
          {children}
        </div>
      )}
    </div>
  )
})
