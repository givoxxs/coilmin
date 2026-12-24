import { useState } from 'react'
import { downloads } from '../../api/client'
import type { Batch, RunRow } from '../../api/types'
import { Button, LinkButton } from '../../components/Button'
import { ConfirmDialog } from '../../components/Dialog'
import { Notice } from '../../components/Notice'
import { type Column, Table } from '../../components/Table'
import { useI18n } from '../../i18n'
import { to } from '../../lib/router'
import { useFormat } from '../../lib/useFormat'
import css from './Data.module.css'
import type { Changes } from './history'
import { unknownIds } from './rows'

type Row = { n: number; run: RunRow }

/** The plan the shop has run, to compare with what Coilmin finds. It is only imported and looked at here. */
export function ActualView({ batch, changes, onImport }: { batch: Batch; changes: Changes; onImport: () => void }) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const [deleting, setDeleting] = useState(false)
  const rows = batch.actual.map((run, i): Row => ({ n: i + 1, run }))
  const unknown = unknownIds(batch, batch.actual)
  const columns: Column<Row>[] = [
    { key: 'n', header: t('data.col.run'), width: 60, align: 'right', cell: (r) => r.n },
    { key: 'coil', header: t('data.col.coil'), width: 130, sort: (r) => r.run.coil, cell: (r) => r.run.coil },
    {
      key: 'strips', header: t('data.actual.strips'), hint: t('data.actual.stripsHint'),
      cell: (r) => r.run.strips.map((s) => `${s.count} × ${s.order}`).join(' + '),
    },
    {
      key: 'used', header: t('data.col.consumed_kg'), unit: f.units.weight, width: 140, align: 'right', sort: (r) => r.run.consumed_kg,
      cell: (r) => (r.run.consumed_kg === null ? t('data.actual.whole') : f.weight(r.run.consumed_kg, { unit: false })),
    },
    {
      key: 'kept', header: t('data.col.keep_remnant'), width: 130, align: 'center',
      cell: (r) => (r.run.keep_remnant ? t('data.yes') : t('data.no')),
    },
  ]
  return (
    <div className={css.view}>
      <p className={`muted ${css.intro}`}>{t('data.actual.intro')}</p>
      <div className={css.tools}>
        <Button icon="upload" onClick={onImport}>
          {t('data.import.actual')}
        </Button>
        <LinkButton icon="download" href={downloads.template('actual', f.units.width, f.units.weight, lang)} download>
          {t('data.template.actual')}
        </LinkButton>
        {rows.length > 0 && (
          <>
            <LinkButton href={to.batch(batch.id, 'compare')}>{t('data.actual.compare')}</LinkButton>
            <span className={css.space} />
            <Button look="danger" icon="trash" onClick={() => setDeleting(true)}>
              {t('data.actual.delete')}
            </Button>
          </>
        )}
      </div>
      {unknown.length > 0 && (
        <Notice tone="warning" title={t('data.actual.unknown', { count: unknown.length })}>
          {unknown.slice(0, 20).join(', ')}
          {unknown.length > 20 && ' …'}
        </Notice>
      )}
      <Table label={t('data.view.actual')} columns={columns} rows={rows} rowKey={(r) => String(r.n)} empty={t('data.actual.empty')} />
      <ConfirmDialog
        open={deleting}
        danger
        title={t('data.actual.deleteTitle', { count: rows.length })}
        confirm={t('do.delete')}
        onClose={() => setDeleting(false)}
        onConfirm={() => {
          setDeleting(false)
          void changes.apply(t('data.did.deleteActual'), () => ({ actual: [] }), { announce: true })
        }}
      >
        <p>{t('data.deleteAllBody')}</p>
      </ConfirmDialog>
    </div>
  )
}
