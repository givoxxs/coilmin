import { useMemo, useState } from 'react'
import type { Batch, CoilRow } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { Input } from '../../components/Field'
import { type Column, Table } from '../../components/Table'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import type { DraftRun } from './edits'
import { runnable } from './fits'

/** Chooses a coil that is still free for a new run. */
export function AddRunDialog({ batch, runs, onChoose, onClose }: {
  batch: Batch
  runs: readonly DraftRun[]
  onChoose: (coil: string) => void
  onClose: () => void
}) {
  const { t } = useI18n()
  const f = useFormat()
  const [search, setSearch] = useState('')

  const free = useMemo(() => {
    const used = new Map<string, number>()
    for (const run of runs) used.set(run.coil, (used.get(run.coil) ?? 0) + 1)
    return batch.coils.filter(
      (c) => (used.get(c.id) ?? 0) < batch.settings.max_runs_per_coil && runnable(batch.settings, batch.constraints, c),
    )
  }, [batch, runs])
  const wanted = search.trim().toLowerCase()
  const rows = free.filter((c) => !wanted || `${c.id} ${c.grade} ${c.location} ${f.thickness(c.thickness_mm)}`.toLowerCase().includes(wanted))

  const columns = useMemo(
    (): Column<CoilRow>[] => [
      // what decides comes first, a phone shows no more than that at once
      { key: 'id', header: t('plan.add.coil'), width: 84, sort: (c) => c.id, cell: (c) => <strong>{c.id}</strong> },
      { key: 'thickness', header: t('plan.add.thickness'), unit: f.units.width, width: 94, align: 'right', sort: (c) => c.thickness_mm, cell: (c) => f.thickness(c.thickness_mm, { unit: false }) },
      { key: 'width', header: t('plan.orders.width'), unit: f.units.width, width: 84, align: 'right', sort: (c) => c.width_mm, cell: (c) => f.width(c.width_mm, { unit: false }) },
      { key: 'grade', header: t('plan.add.grade'), width: 130, sort: (c) => c.grade, cell: (c) => c.grade },
      { key: 'weight', header: t('plan.add.weight'), unit: f.units.weight, width: 100, align: 'right', sort: (c) => c.weight_kg, cell: (c) => f.weight(c.weight_kg, { unit: false }) },
      { key: 'location', header: t('plan.add.location'), width: 90, sort: (c) => c.location, cell: (c) => c.location },
    ],
    [t, f],
  )

  return (
    <Dialog open title={t('plan.add.title')} onClose={onClose} width={760}>
      <div className="stack">
        <p>{t('plan.add.text')}</p>
        <Input type="search" aria-label={t('plan.add.search')} placeholder={t('plan.add.search')} value={search} onChange={(e) => setSearch(e.target.value)} />
        <Table
          label={t('plan.add.title')}
          columns={columns}
          rows={rows}
          rowKey={(c) => c.id}
          onOpen={(c) => onChoose(c.id)}
          height="min(420px, 50vh)"
          empty={t('plan.add.none')}
        />
      </div>
    </Dialog>
  )
}
