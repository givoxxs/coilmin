import { useMemo, useRef, useState } from 'react'
import type { Issue, Problem, Settings, ViewOrder } from '../../api/types'
import { Button } from '../../components/Button'
import { OrderMark } from '../../components/CoilBar'
import { Input } from '../../components/Field'
import { type Column, Table } from '../../components/Table'
import { type Translate, useI18n } from '../../i18n'
import type { StripColors } from '../../lib/stripColors'
import { type Format, useFormat } from '../../lib/useFormat'
import { useWidth } from '../../lib/useWidth'
import css from './OrderPanel.module.css'
import { ruleText } from './ruleText'

const ROOM_FOR_CUSTOMER = 560

/** Where an order stands, the ones that need attention first. */
const RANK: Record<ViewOrder['state'], number> = { none: 0, short: 1, over: 2, ok: 3, stock: 4 }

export type InRun = { name: string; orders: ReadonlySet<string> }

/** Orders with what they get, next to the runs: choose one to see its strips, or a run to see only its orders. */
export function OrderPanel({ orders, colors, settings, picked, onPick, onJump, inRun, onAll, broken, left }: {
  orders: readonly ViewOrder[]
  colors: StripColors
  settings: Settings
  picked: string | null
  onPick: (order: string | null) => void
  onJump: (run: number) => void
  inRun: InRun | null // an open run: only its orders are listed
  onAll: () => void
  broken: ReadonlyMap<string, Problem[]>
  left: readonly Issue[] // orders without a coil that can be used for them, so they are in no plan
}) {
  const { t } = useI18n()
  const f = useFormat()
  const [search, setSearch] = useState('')
  const box = useRef<HTMLDivElement>(null)
  const width = useWidth(box, 440)
  const wide = width >= ROOM_FOR_CUSTOMER
  const compact = width < 442
  const columns = useMemo(() => orderColumns(t, f, colors, wide, compact), [t, f, colors, wide, compact])

  const rows = useMemo(() => {
    const wanted = search.trim().toLowerCase()
    return orders
      .filter((o) => (inRun ? inRun.orders.has(o.id) : true))
      .filter((o) => !wanted || `${o.id} ${o.customer} ${o.grade}`.toLowerCase().includes(wanted))
      .toSorted((a, b) => RANK[a.state] - RANK[b.state])
  }, [orders, inRun, search])
  const chosen = picked === null ? undefined : orders.find((o) => o.id === picked)

  return (
    <aside ref={box} className={css.panel} aria-label={t('plan.orders.title')}>
      <div className={css.head}>
        <h2>{inRun ? t('plan.orders.inRun', { run: inRun.name }) : t('plan.orders.title')}</h2>
        {inRun ? (
          <Button small onClick={onAll}>
            {t('plan.orders.all')}
          </Button>
        ) : (
          <Input
            className={css.search}
            type="search"
            aria-label={t('plan.orders.search')}
            placeholder={t('plan.orders.search')}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        )}
      </div>
      {chosen && (
        <div className={`panel ${css.chosen}`}>
          <div className={css.head}>
            <strong>
              <OrderMark order={chosen.id} colors={colors} />
            </strong>
            <Button small look="quiet" icon="close" onClick={() => onPick(null)}>
              {t('plan.orders.clear')}
            </Button>
          </div>
          <div>{[chosen.customer, f.width(chosen.width_mm), chosen.due && t('plan.orders.due', { date: f.date(chosen.due) }), t(`priority.${chosen.priority}`)].filter(Boolean).join(', ')}</div>
          <div>
            {chosen.kind === 'stock'
              ? t('plan.orders.stockAmount', { now: f.weight(chosen.delivered_kg), most: f.weight(chosen.max_kg) })
              : t('plan.orders.amount', { now: f.weight(chosen.delivered_kg), target: f.weight(chosen.target_kg), least: f.weight(chosen.min_kg), most: f.weight(chosen.max_kg) })}
          </div>
          {broken.get(chosen.id)?.map((p) => (
            <div key={p.message} className={css.bad}>
              {ruleText(p, settings, t, f)}
            </div>
          ))}
          {chosen.runs.length > 0 && (
            <div className="row">
              {t('plan.orders.runs')}
              {chosen.runs.map((n) => (
                <Button key={n} small onClick={() => onJump(n)} aria-label={t('plan.orders.jump', { run: String(n) })}>
                  {n}
                </Button>
              ))}
            </div>
          )}
        </div>
      )}
      <div className={css.table}>
        <Table
          label={t('plan.orders.title')}
          columns={columns}
          rows={rows}
          rowKey={(o) => o.id}
          selected={picked}
          onOpen={(o) => onPick(o.id === picked ? null : o.id)}
          tone={(o) => (o.state === 'none' || o.state === 'over' || broken.has(o.id) ? 'problem' : o.state === 'short' ? 'warning' : undefined)}
          height="100%"
          empty={search ? t('plan.orders.noMatch') : inRun ? t('plan.orders.noneInRun') : undefined}
        />
      </div>
      {left.length > 0 && !inRun && (
        <details className={css.left}>
          <summary>{t('plan.missing', { count: left.length })}</summary>
          <ul>
            {left.map((issue) => (
              <li key={`${issue.id} ${issue.code}`}>
                <strong>{issue.id}</strong>: {f.issue(issue)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  )
}

function orderColumns(t: Translate, f: Format, colors: StripColors, wide: boolean, compact: boolean): Column<ViewOrder>[] {
  const bare = { unit: false }
  const columns: Column<ViewOrder>[] = [
    { key: 'id', header: t('plan.orders.order'), width: compact ? 82 : 100, sort: (o) => o.id, cell: (o) => <OrderMark order={o.id} colors={colors} /> },
    {
      key: 'width',
      header: t('plan.orders.width'),
      unit: f.units.width,
      width: f.units.width === 'in' ? 86 : compact ? 49 : 76, // 13.9375
      align: 'right',
      sort: (o) => o.width_mm,
      cell: (o) => f.width(o.width_mm, bare),
    },
    {
      key: 'target',
      header: t('plan.orders.target'),
      unit: f.units.weight,
      width: compact ? 63 : 78,
      align: 'right',
      sort: (o) => o.target_kg,
      cell: (o) => f.weight(o.target_kg, bare),
    },
    {
      key: 'delivered',
      header: t('plan.orders.delivered'),
      unit: f.units.weight,
      width: compact ? 63 : 84,
      align: 'right',
      sort: (o) => o.delivered_kg,
      cell: (o) => f.weight(o.delivered_kg, bare),
    },
    {
      key: 'state',
      header: t('plan.orders.state'),
      width: compact ? 88 : 102,
      sort: (o) => RANK[o.state],
      cell: (o) => (
        <span className={o.state === 'none' || o.state === 'over' ? `tag ${css.wrong}` : o.state === 'short' ? `tag ${css.short}` : css.fine}>
          {t(`orderState.${o.state}`)}
        </span>
      ),
    },
  ]
  if (wide) columns.splice(1, 0, { key: 'customer', header: t('plan.orders.customer'), sort: (o) => o.customer, cell: (o) => o.customer })
  return columns
}
