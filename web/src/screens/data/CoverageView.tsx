import { useMemo } from 'react'
import type { Batch } from '../../api/types'
import { type Column, Table } from '../../components/Table'
import { type Translate, useI18n } from '../../i18n'
import { type Format, useFormat } from '../../lib/useFormat'
import { type Cover, coverage } from './coverage'
import css from './Data.module.css'

/** Per grade and thickness: what is ordered, and how much metal there is for it. */
export function CoverageView({ batch }: { batch: Batch }) {
  const { t } = useI18n()
  const f = useFormat()
  const rows = useMemo(() => coverage(batch), [batch])
  const columns = useMemo(() => coverColumns(t, f, rows.some((r) => r.strips_kg > 0)), [t, f, rows])
  return (
    <div className={css.view}>
      <p className={`muted ${css.intro}`}>{t('data.cover.intro')}</p>
      <Table
        label={t('data.view.cover')}
        columns={columns}
        rows={rows}
        rowKey={(r) => r.key}
        tone={(r) => (isShort(r) ? 'problem' : undefined)}
        empty={t('data.cover.empty')}
      />
    </div>
  )
}

const isShort = (r: Cover) => r.stock_kg < r.ordered_kg

function coverColumns(t: Translate, f: Format, strips: boolean): Column<Cover>[] {
  const kg = (value: number) => (value === 0 ? '–' : f.weight(value, { unit: false }))
  const weight = { unit: f.units.weight, align: 'right', width: 150 } as const
  return [
    { key: 'grade', header: t('data.col.grade'), width: 150, sort: (r) => r.grade, cell: (r) => r.grade },
    {
      key: 'thickness', header: t('data.col.thickness_mm'), unit: f.units.width, align: 'right', width: 110,
      sort: (r) => r.thickness_mm, cell: (r) => f.thickness(r.thickness_mm, { unit: false }),
    },
    { key: 'orders', header: t('data.view.orders'), align: 'right', width: 90, sort: (r) => r.orders, cell: (r) => f.number(r.orders) },
    { key: 'ordered', header: t('data.col.ordered_kg'), ...weight, sort: (r) => r.ordered_kg, cell: (r) => kg(r.ordered_kg) },
    ...(strips
      ? [{ key: 'strips', header: t('data.cover.strips'), hint: t('data.cover.stripsHint'), ...weight, sort: (r: Cover) => r.strips_kg, cell: (r: Cover) => kg(r.strips_kg) }]
      : []),
    { key: 'coils', header: t('data.view.coils'), align: 'right', width: 90, sort: (r) => r.coils, cell: (r) => f.number(r.coils) },
    {
      key: 'stock', header: t('data.cover.stock'), hint: t('data.cover.stockHint'), ...weight,
      sort: (r) => r.stock_kg, cell: (r) => kg(r.stock_kg),
    },
    {
      key: 'balance', header: t('data.cover.balance'), sort: (r) => r.stock_kg - r.ordered_kg,
      cell: (r) => (
        <span className={isShort(r) ? css.problem : undefined}>
          {r.orders === 0
            ? t('data.cover.idle')
            : t(isShort(r) ? 'data.cover.short' : 'data.cover.spare', { weight: f.weight(Math.abs(r.stock_kg - r.ordered_kg)) })}
        </span>
      ),
    },
  ]
}
