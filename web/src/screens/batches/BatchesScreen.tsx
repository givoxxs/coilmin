import { useMemo, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { BatchSummary } from '../../api/types'
import { Button } from '../../components/Button'
import { ConfirmDialog } from '../../components/Dialog'
import { EmptyState } from '../../components/EmptyState'
import { Menu } from '../../components/Menu'
import { Notice } from '../../components/Notice'
import { type Column, Table } from '../../components/Table'
import { useToast } from '../../components/Toast'
import { type Translate, useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { navigate, to } from '../../lib/router'
import { type Format, useFormat } from '../../lib/useFormat'
import { usePolling } from '../../lib/usePolling'
import { useRemote } from '../../lib/useRemote'
import { useTitle } from '../../lib/useTitle'
import { useWidth } from '../../lib/useWidth'
import css from './BatchesScreen.module.css'
import { NewBatchDialog, type StartWith } from './NewBatchDialog'

const GRADES_SHOWN = 3
const ROOM_FOR_MATERIAL = 700 // on a phone it stands under the name, so that the loss is in view

export function BatchesScreen() {
  const { t, lang } = useI18n()
  const f = useFormat()
  const toast = useToast()
  const box = useRef<HTMLDivElement>(null)
  const wide = useWidth(box, 1200) >= ROOM_FOR_MATERIAL
  const { data: batches, error, reload } = useRemote(api.batches)
  const [creating, setCreating] = useState<StartWith | null>(null)
  const [deleting, setDeleting] = useState<BatchSummary | null>(null)
  usePolling(reload, batches?.some((b) => b.running_job !== null) ?? false)
  useTitle(t('batches.title'))

  const columns = useMemo(() => {
    const duplicate = async (batch: BatchSummary) => {
      try {
        const copy = await api.duplicateBatch(batch.id)
        toast({ tone: 'done', text: t('batches.duplicated', { name: copy.name }) })
        reload()
      } catch (e) {
        toast({ tone: 'problem', text: errorText(e, lang) })
      }
    }
    return batchColumns(t, f, wide, { duplicate, remove: setDeleting })
  }, [t, f, wide, lang, toast, reload])

  return (
    <>
      <div className={css.top}>
        <h1>{t(batches?.length === 0 ? 'batches.emptyTitle' : 'batches.title')}</h1>
        {batches && batches.length > 0 && (
          <Button look="primary" icon="plus" onClick={() => setCreating('empty')}>
            {t('batches.new')}
          </Button>
        )}
      </div>
      <div ref={box} className="stack">
        {error && (
          <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
            {errorText(error, lang)}
          </Notice>
        )}
        {!batches && !error && <p className="muted">{t('state.loading')}</p>}
        {batches?.length === 0 && (
          <div className={`panel ${css.welcome}`}>
            <EmptyState
              title={t('batches.start')}
              actions={
                <>
                  <Button icon="plan" look="primary" onClick={() => setCreating('metric')}>
                    {t('batches.tryDemo')}
                  </Button>
                  <Button icon="plus" onClick={() => setCreating('empty')}>{t('batches.new')}</Button>
                </>
              }
            >
              <p>{t('batches.emptyText')}</p>
            </EmptyState>
            <div className={css.drawing} aria-hidden="true">
              <svg viewBox="0 0 460 225">
                <path d="M24 41V23m0 9h412m0-9v18M24 32l8-4v8zM436 32l-8-4v8z" stroke="currentColor" />
                <rect x="183" y="17" width="94" height="30" fill="#eff8f7" />
                <text x="230" y="37" textAnchor="middle" fill="currentColor">1 250 mm</text>
                {[[350, 350, 300, 220], [450, 280, 280, 210], [350, 300, 300, 270]].map((cuts, row) => (
                  <g key={row} transform={`translate(29 ${52 + row * 52})`}>
                    {cuts.map((width, i) => (
                      <g key={i} transform={`translate(${cuts.slice(0, i).reduce((a, b) => a + b, 0) * 0.33} 0)`}>
                        <rect width={width * 0.33 - 2} height="40" rx="3"
                          fill={['#0f766e', '#25596e', '#8adaca', '#f9c469'][i]} />
                        <text x={width * 0.165} y="25" textAnchor="middle" fill={i < 2 ? 'white' : '#14232e'}>{width}</text>
                      </g>
                    ))}
                  </g>
                ))}
                <path d="M24 52v144M436 52v144" stroke="currentColor" strokeWidth="5" strokeDasharray="2 2" />
              </svg>
            </div>
          </div>
        )}
        {batches && batches.length > 0 && (
          <Table
            label={t('batches.title')}
            columns={columns}
            rows={batches}
            rowKey={(b) => b.id}
            onOpen={(b) => navigate(to.batch(b.id, b.plans > 0 || b.running_job ? 'plan' : 'data'))}
            height="auto"
            roomy
          />
        )}
      </div>
      {creating && (
        <NewBatchDialog
          first={creating}
          onClose={() => setCreating(null)}
          onCreated={(batch) => navigate(to.batch(batch.id, 'data'))}
        />
      )}
      <ConfirmDialog
        open={deleting !== null}
        danger
        title={t('batches.deleteTitle', { name: deleting?.name ?? '' })}
        confirm={t('do.delete')}
        onClose={() => setDeleting(null)}
        onConfirm={async () => {
          if (!deleting) return
          await api.deleteBatch(deleting.id)
          setDeleting(null)
          toast({ text: t('batches.deleted', { name: deleting.name }) })
          reload()
        }}
      >
        {deleting && (
          <p>
            {t('batches.deleteBody', {
              coils: t('count.coils', { count: deleting.coils }),
              orders: t('count.orders', { count: deleting.orders }),
              plans: t('count.plans', { count: deleting.plans }),
            })}
          </p>
        )}
        {deleting?.running_job && <p>{t('batches.deleteRunning')}</p>}
      </ConfirmDialog>
    </>
  )
}

type Actions = { duplicate: (batch: BatchSummary) => void; remove: (batch: BatchSummary) => void }

function batchColumns(t: Translate, f: Format, wide: boolean, { duplicate, remove }: Actions): Column<BatchSummary>[] {
  const sizes: Column<BatchSummary>[] = [
    { key: 'material', header: t('batches.material'), width: 230, cell: (b) => <span className="muted">{gradeList(b.grades, t)}</span> },
    { key: 'coils', header: t('batches.coils'), width: 96, align: 'right', sort: (b) => b.coils, cell: (b) => f.number(b.coils) },
    { key: 'orders', header: t('batches.orders'), width: 116, align: 'right', sort: (b) => b.orders, cell: (b) => f.number(b.orders) },
  ]
  return [
    {
      key: 'name',
      header: t('batches.name'),
      sort: (b) => b.name,
      cell: (b) => (
        <>
          <a className={css.name} href={to.batch(b.id, b.plans > 0 || b.running_job ? 'plan' : 'data')}>
            {b.name}
          </a>
          {b.sample && b.name !== t('state.demo') && <span className="tag">{t('state.demo')}</span>}
          {!wide && <div className="muted small">{gradeList(b.grades, t)}</div>}
        </>
      ),
    },
    ...(wide ? sizes : []),
    {
      key: 'lost',
      header: t('batches.lost'),
      hint: t('batches.lostHint'),
      width: 150,
      align: 'right',
      sort: (b) => b.latest?.metal_pct,
      cell: (b) =>
        b.running_job ? (
          <span className={css.running}>{t('state.running')}</span>
        ) : b.latest ? (
          f.percent(b.latest.metal_pct)
        ) : (
          <span className="muted">{t('batches.notPlanned')}</span>
        ),
    },
    {
      key: 'floor',
      header: t('batches.floor'),
      hint: t('batches.floorHint'),
      width: 90,
      align: 'right',
      sort: (b) => b.latest?.metal_floor_pct,
      cell: (b) => b.latest && f.percent(b.latest.metal_floor_pct),
    },
    {
      key: 'short',
      header: t('batches.short'),
      width: 136,
      align: 'right',
      sort: (b) => b.latest?.orders_short,
      cell: (b) => b.latest && <span className={b.latest.orders_short ? css.short : ''}>{f.number(b.latest.orders_short)}</span>,
    },
    {
      key: 'changed',
      header: t('batches.changed'),
      width: 186,
      align: 'right',
      sort: (b) => b.updated_at,
      cell: (b) => <span className="muted">{f.dateTime(b.updated_at)}</span>,
    },
    ...(wide ? [] : sizes.slice(1)),
    {
      key: 'actions',
      header: '',
      width: 44,
      align: 'right',
      control: true,
      cell: (b) => (
        <Menu
          small
          label={t('do.more', { name: b.name })}
          items={[
            { label: t('do.duplicate'), icon: 'copy', onSelect: () => duplicate(b) },
            { label: t('do.delete'), icon: 'trash', danger: true, onSelect: () => remove(b) },
          ]}
        />
      ),
    },
  ]
}

function gradeList(grades: readonly string[], t: Translate): string {
  if (grades.length <= GRADES_SHOWN) return grades.join(', ')
  return t('batches.moreGrades', {
    grades: grades.slice(0, GRADES_SHOWN - 1).join(', '),
    count: grades.length - GRADES_SHOWN + 1,
  })
}
