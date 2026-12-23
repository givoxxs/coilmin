import { useCallback, useMemo, useState } from 'react'
import { api } from '../../api/client'
import type { Batch } from '../../api/types'
import type { Save } from '../../app/batchStore'
import { Button } from '../../components/Button'
import { ConfirmDialog } from '../../components/Dialog'
import { Notice } from '../../components/Notice'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { assignStripColors } from '../../lib/stripColors'
import { useRemote } from '../../lib/useRemote'
import { startDraft, toRows } from '../plan/edits'
import { type Draft, sortCheck } from '../plan/useDraft'
import { Workspace } from '../plan/Workspace'

/** The plan that was run, changed or typed in by hand with the same tools as a plan of Coilmin. */
export function ActualEditor({ batch, save, draft, floorFrom, onDone }: {
  batch: Batch
  save: Save
  draft: Draft
  floorFrom: string | null
  onDone: () => void
}) {
  const { t, lang } = useI18n()
  const [asking, setAsking] = useState(false)
  const [storing, setStoring] = useState(false)
  const { id, rev, actual } = batch
  const load = useCallback(
    async (signal: AbortSignal) => {
      const { rows, keys } = toRows(startDraft(actual))
      return { rev, saved: sortCheck(await api.check(id, { runs: rows, floor_from: floorFrom }, signal), rows, keys) }
    },
    [id, rev, actual, floorFrom],
  )
  const { data, error, reload } = useRemote(load)
  const colors = useMemo(
    () => assignStripColors([...actual, ...batch.orders.map((o) => ({ strips: [{ order: o.id, count: 1 }] }))]),
    [actual, batch.orders],
  )

  const store = async () => {
    const runs = toRows(draft.runs).rows
    setStoring(true)
    const result = await save({ actual: runs })
    setStoring(false)
    setAsking(false)
    if (!result.ok) return // the batch screen has said why, and the changes are still here
    draft.discard()
    onDone()
  }

  return (
    <div className="stack">
      <div className="row">
        <h2>{t('compare.edit.title')}</h2>
        {!draft.active && <Button onClick={onDone}>{t('compare.edit.back')}</Button>}
      </div>
      <p className="muted">{t('compare.edit.text')}</p>
      {error && (
        <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
          {errorText(error, lang)}
        </Notice>
      )}
      {draft.outdated && (
        <Notice
          tone="warning"
          title={t('compare.edit.outdated')}
          actions={<Button onClick={() => void draft.discard()}>{t('compare.edit.useNew')}</Button>}
        >
          {t('compare.edit.outdatedText')}
        </Notice>
      )}
      <ConfirmDialog
        open={asking}
        title={t('compare.edit.outdated')}
        confirm={t('compare.edit.replace')}
        danger
        onConfirm={store}
        onClose={() => setAsking(false)}
      >
        {t('compare.edit.replaceText')}
      </ConfirmDialog>
      {data ? (
        // changes made while the ones before are on their way would be lost when those have arrived
        <div className="stack" inert={storing || draft.settled}>
          <Workspace
            {...{ batch, draft, colors }}
            saved={data.saved}
            saveLabel={t('compare.edit.save')}
            onSave={() => (draft.outdated ? setAsking(true) : void store())}
            saveUnknown
          />
        </div>
      ) : (
        !error && <p className="muted">{t('state.loading')}</p>
      )}
    </div>
  )
}
