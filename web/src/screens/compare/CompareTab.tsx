import { useEffect, useState } from 'react'
import { downloads } from '../../api/client'
import type { TabProps } from '../../app/BatchScreen'
import { Button, LinkButton } from '../../components/Button'
import { EmptyState } from '../../components/EmptyState'
import { useI18n } from '../../i18n'
import { to } from '../../lib/router'
import { useFormat } from '../../lib/useFormat'
import { useChanges } from '../data/history'
import { ImportDialog } from '../data/ImportDialog'
import { LeftOutRows } from '../data/LeftOutRows'
import { bestPlan } from '../plan/figures'
import { useDraft } from '../plan/useDraft'
import { ActualEditor } from './ActualEditor'
import { AuditReport } from './AuditReport'

/** What the shop really ran against a plan of Coilmin and the proven floor. */
export function CompareTab({ batch, save, saving }: TabProps) {
  const { t, lang } = useI18n()
  const { units } = useFormat()
  const changes = useChanges(batch.id, save)
  const [importing, setImporting] = useState(false)
  const [editing, setEditing] = useState(false)
  const [chosen, setChosen] = useState<string | null>(null)

  const usable = batch.plans.filter((p) => p.feasible && p.verified !== false)
  // without an up-to-date plan the newest old one is calculated again on the data of today
  const plan = usable.find((p) => p.id === chosen) ?? bestPlan(usable) ?? usable[0] ?? null
  const draft = useDraft({ name: `${batch.id}.actual`, batch, base: batch.actual, floorFrom: plan?.id ?? null })
  const over = draft.settled && !saving // saved while the user was looking at another tab, or by somebody else
  const { settle } = draft
  useEffect(() => {
    if (over) settle()
  }, [over, settle])

  if (batch.coils.length === 0 || batch.orders.length === 0) {
    return (
      <div className="panel">
        <EmptyState
          title={t('compare.noData.title')}
          actions={
            <LinkButton look="primary" href={to.batch(batch.id, 'data')}>
              {t('plan.empty.action')}
            </LinkButton>
          }
        >
          {t('compare.noData.text')}
        </EmptyState>
      </div>
    )
  }
  const importDialog = importing && <ImportDialog kind="actual" batch={batch} save={save} onClose={() => setImporting(false)} />

  const missing = <LeftOutRows changes={changes} kind="actual" /> // runs that none of the figures knows of

  if (editing || draft.active) {
    return (
      <div className="stack">
        {missing}
        <ActualEditor batch={batch} save={save} draft={draft} floorFrom={plan?.id ?? null} onDone={() => setEditing(false)} />
      </div>
    )
  }
  if (batch.actual.length === 0) {
    return (
      <div className="panel">
        <EmptyState
          title={t('compare.empty.title')}
          actions={
            <>
              <Button look="primary" icon="upload" onClick={() => setImporting(true)}>
                {t('compare.import')}
              </Button>
              <Button icon="pencil" onClick={() => setEditing(true)}>
                {t('compare.typeIn')}
              </Button>
              <LinkButton icon="download" href={downloads.template('actual', units.width, units.weight, lang)} download>
                {t('compare.template')}
              </LinkButton>
            </>
          }
        >
          {t('compare.empty.text')}
        </EmptyState>
        {importDialog}
      </div>
    )
  }
  return (
    <>
      <AuditReport
        batch={batch}
        plan={plan}
        plans={usable}
        onPlan={setChosen}
        notices={missing}
        tools={
          <>
            <Button icon="pencil" onClick={() => setEditing(true)}>
              {t('compare.edit')}
            </Button>
            <Button icon="upload" onClick={() => setImporting(true)}>
              {t('compare.importAgain')}
            </Button>
          </>
        }
      />
      {importDialog}
    </>
  )
}
