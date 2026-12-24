import { useEffect, useRef, useState } from 'react'
import type { ImportKind } from '../../api/types'
import type { TabProps } from '../../app/BatchScreen'
import { LinkButton } from '../../components/Button'
import { Icon } from '../../components/Icon'
import { Tabs } from '../../components/Tabs'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'
import { navigate, to } from '../../lib/router'
import { useKept, useLeaveWarning } from '../../lib/useKept'
import { ActualView } from './ActualView'
import { CoverageView } from './CoverageView'
import css from './Data.module.css'
import { ExclusionsView } from './ExclusionsView'
import type { Sheet } from './fields'
import { useChanges } from './history'
import { ImportDialog } from './ImportDialog'
import { IssueSummary } from './IssueSummary'
import { LeftOutRows } from './LeftOutRows'
import { draftsKey, NO_DRAFTS, RowKeys, SheetView } from './SheetView'
import { onPastedCells, onUndoKey } from './shortcuts'

const VIEWS = ['coils', 'orders', 'cover', 'exclusions', 'actual'] as const
type View = (typeof VIEWS)[number]
const isSheet = (view: View): view is Sheet => view === 'coils' || view === 'orders'

type GoTo = { sheet: Sheet; row: string; column: string }

/**
 * Coils, orders and what belongs to them. Other screens can link to a table and a row in it:
 * `to.batch(id, 'data', {view: 'orders', row: 'SO-7300'})`.
 */
export function DataTab({ batch, save, query }: TabProps) {
  const { t } = useI18n()
  const changes = useChanges(batch.id, save)
  const [keys] = useState(() => ({ coils: new RowKeys(), orders: new RowKeys() }))
  const [importing, setImporting] = useState<{ kind: ImportKind; pasted?: string } | null>(null)
  const view = VIEWS.find((v) => v === query.view) ?? 'coils'

  const rowOf = ({ row }: Record<string, string>): GoTo | null =>
    row && isSheet(view) ? { sheet: view, row: keys[view].of(row), column: 'id' } : null
  const [goTo, setGoTo] = useState(() => rowOf(query))
  const [seen, setSeen] = useState(query)
  if (seen !== query) {
    setSeen(query)
    if (query.row) setGoTo(rowOf(query))
  }

  const show = (next: View) => navigate(to.batch(batch.id, 'data', { view: next }), { replace: true })
  const jump = (sheet: Sheet, id: string) => {
    setGoTo({ sheet, row: keys[sheet].of(id), column: 'id' })
    if (sheet !== view) show(sheet)
  }

  const [coilDrafts] = useKept(draftsKey(batch.id, 'coils'), NO_DRAFTS)
  const [orderDrafts] = useKept(draftsKey(batch.id, 'orders'), NO_DRAFTS)
  const drafts = { coils: coilDrafts.length, orders: orderDrafts.length }
  useLeaveWarning(drafts.coils + drafts.orders > 0)
  useDraftReminder(batch.id, drafts)

  const { undo } = changes
  const importKind: ImportKind | null = view === 'actual' || isSheet(view) ? view : null
  useEffect(() => onUndoKey(undo), [undo])
  useEffect(
    () => (importKind ? onPastedCells((pasted) => setImporting({ kind: importKind, pasted })) : undefined),
    [importKind],
  )

  const { forbidden, skip_coils, skip_orders } = batch.constraints
  return (
    <div className={css.sheet}>
      <div className={css.title}>
        <h2>{t('tab.data')}</h2>
        <LinkButton look="primary" aria-label={t('batch.next')} href={to.batch(batch.id, 'plan')}>
          {batch.plans.length ? t('tab.plan') : t('plan.start')} <Icon name="next" />
        </LinkButton>
      </div>
      <IssueSummary batch={batch} onJump={jump} />
      <LeftOutRows changes={changes} />
      <Tabs
        label={t('data.views')}
        value={view}
        onChange={(next) => {
          setGoTo(null)
          show(next)
        }}
        tabs={[
          { value: 'coils', label: t('data.view.coils'), count: batch.coils.length },
          { value: 'orders', label: t('data.view.orders'), count: batch.orders.length },
          { value: 'cover', label: t('data.view.cover') },
          { value: 'exclusions', label: t('data.view.exclusions'), count: forbidden.length + skip_coils.length + skip_orders.length },
          { value: 'actual', label: t('data.view.actual'), count: batch.actual.length },
        ]}
      >
        {isSheet(view) ? (
          <SheetView
            key={view}
            sheet={view}
            batch={batch}
            changes={changes}
            keys={keys[view]}
            goTo={goTo?.sheet === view ? goTo : null}
            onGoTo={(row) => setGoTo({ sheet: view, row, column: 'id' })}
            onImport={() => setImporting({ kind: view })}
          />
        ) : view === 'cover' ? (
          <div className={css.view}>
            <CoverageView batch={batch} />
          </div>
        ) : view === 'exclusions' ? (
          <ExclusionsView batch={batch} changes={changes} />
        ) : (
          <ActualView batch={batch} changes={changes} onImport={() => setImporting({ kind: 'actual' })} />
        )}
      </Tabs>
      {importing && <ImportDialog {...importing} batch={batch} save={save} onClose={() => setImporting(null)} />}
    </div>
  )
}

/** Whoever leaves the tab with unfinished rows hears that the plan does not know them yet. */
function useDraftReminder(batch: string, drafts: Record<Sheet, number>): void {
  const { t } = useI18n()
  const toast = useToast()
  const now = useRef({ drafts, t })
  useEffect(() => {
    now.current = { drafts, t }
  })
  useEffect(
    () => () => {
      const { coils, orders } = now.current.drafts
      if (coils + orders === 0) return
      toast({
        tone: 'warning',
        text: now.current.t('data.unfinished', { count: coils + orders }),
        action: {
          label: now.current.t('data.goBack'),
          run: () => navigate(to.batch(batch, 'data', { view: coils > 0 ? 'coils' : 'orders' })),
        },
      })
    },
    [batch, toast],
  )
}
