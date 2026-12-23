import { useCallback, useState } from 'react'
import { api, asApiError } from '../../api/client'
import type { Batch, Settings } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { SelectField } from '../../components/Field'
import { Notice } from '../../components/Notice'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { useRemote } from '../../lib/useRemote'
import { sameRules } from '../rules/differences'
import { DifferencesTable } from '../rules/DifferencesTable'

/** Replaces the rules of a batch by those of this line. */
export function ToBatchDialog({ settings, onCopied, onClose }: {
  settings: Settings
  onCopied: (batch: Batch) => void
  onClose: () => void
}) {
  const { t, lang } = useI18n()
  const batches = useRemote(api.batches)
  const [chosen, setChosen] = useState<string | null>(null)
  const id = chosen ?? batches.data?.[0]?.id
  const load = useCallback(async (signal: AbortSignal) => (id ? api.batch(id, signal) : null), [id])
  const { data, error, reload } = useRemote(load)
  const batch = data?.id === id ? data : null // not the one chosen before
  const failed = batches.error ?? error

  const copy = async () => {
    if (!batch) return
    try {
      onCopied(await api.patchBatch(batch.id, batch.rev, { settings }))
    } catch (e) {
      // somebody has just changed it: show what counts now before it is replaced
      if (asApiError(e).code === 'stale_rev') reload()
      throw e
    }
  }
  return (
    <ConfirmDialog
      open
      width={760}
      title={t('lines.toBatch')}
      confirm={t('lines.toBatchNow')}
      disabled={!batch || sameRules(batch.settings, settings)}
      onClose={onClose}
      onConfirm={copy}
    >
      {batches.data?.length === 0 && <p>{t('lines.noBatches')}</p>}
      {batches.data && id && (
        <SelectField
          label={t('lines.batch')}
          value={id}
          options={batches.data.map((b) => ({ value: b.id, label: b.name }))}
          onChange={setChosen}
        />
      )}
      {failed && <Notice tone="problem">{errorText(failed, lang)}</Notice>}
      {!failed && (batches.data ? id && !batch : true) && <p className="muted">{t('state.loading')}</p>}
      {batch && (
        <>
          <DifferencesTable now={batch.settings} then={settings} />
          <p className="muted">{t('lines.batchEffect')}</p>
        </>
      )}
    </ConfirmDialog>
  )
}
