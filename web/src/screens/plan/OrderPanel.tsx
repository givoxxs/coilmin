import { useMemo, useRef, useState } from 'react'
import type { PlanIssue, Problem, Settings, ViewOrder } from '../../api/types'
import { Button } from '../../components/Button'
import { OrderMark } from '../../components/CoilBar'
import { Input } from '../../components/Field'
import { type Column, DRAW_ALL, Table } from '../../components/Table'
import { type Translate, useI18n } from '../../i18n'
import { found } from '../../lib/searchText'
import type { StripColors } from '../../lib/stripColors'
import { type Format, useFormat } from '../../lib/useFormat'
import { useWidth } from '../../lib/useWidth'
import css from './OrderPanel.module.css'
import { ruleText } from './ruleText'

// what the columns below add up to (in inches one is wider), with the border of the table and its scrollbar
const ROOM_FOR_CUSTOMER = 645
const ROOM_FOR_ALL = 485

/** Where an order stands, the ones that need attention first. */
const RANK: Record<ViewOrder['state'], number> = { none: 0, short: 1, over: 2, ok: 3, stock: 4 }

const GROUPS = ['review', 'ok', 'stock'] as const
type Group = (typeof GROUPS)[number]

/** An order of the plan, or one that is in no plan because of `reason`. */
type Row = ViewOrder & { reason?: PlanIssue }

function leftRow(reason: PlanIssue): Row {
  const { order } = reason
  return {
    reason, id: reason.id, customer: order?.customer ?? '', grade: order?.grade ?? '', thickness_mm: order?.thickness_mm ?? Number.NaN,
    width_mm: order?.width_mm ?? Number.NaN, due: order?.due ?? null, kind: order?.kind ?? 'order', priority: order?.priority ?? 'normal',
    target_kg: order?.weight_kg ?? Number.NaN, min_kg: 0, max_kg: 0, delivered_kg: 0, short_kg: 0, strip_coils: 0, runs: [], cost: 0,
    state: order?.kind === 'stock' ? 'stock' : 'none', // nobody waits for a width that is cut for stock
  }
}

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
  left: readonly PlanIssue[] // orders without a coil that can be used for them, so they are in no plan
}) {
  const { t } = useI18n()
  const [filter, setFilter] = useState<Group | null>(null) // null: all
  const f = useFormat()
  const [search, setSearch] = useState('')
  const box = useRef<HTMLDivElement>(null)
  const width = useWidth(box, 440)
  const wide = width >= ROOM_FOR_CUSTOMER
  const compact = width < ROOM_FOR_ALL
  // while a plan is changed by hand its orders come from the data of today, which may have a coil for one of them by now
  const missing = useMemo(() => {
    const planned = new Set(orders.map((o) => o.id))
    return left.filter((issue) => !planned.has(issue.id))
  }, [orders, left])
  const all = useMemo<Row[]>(() => [...missing.map(leftRow), ...orders], [missing, orders])
  const rows = useMemo(
    () =>
      all
        .filter((o) => (inRun ? inRun.orders.has(o.id) : true))
        .filter((o) => found(search, o.id, o.customer, o.grade))
        .toSorted((a, b) => RANK[a.state] - RANK[b.state]),
    [all, inRun, search],
  )
  const chosen = picked === null ? undefined : all.find((o) => o.id === picked)

  // every order is in one group only, so that the numbers on the buttons add up
  const groupOf = (o: Row): Group => (broken.has(o.id) || (o.state !== 'ok' && o.state !== 'stock') ? 'review' : o.state)
  const groups = GROUPS.filter((group) => group !== 'stock' || all.some((o) => groupOf(o) === 'stock'))
  const wanted = filter && groups.includes(filter) ? filter : null
  const listed = inRun || !wanted ? rows : rows.filter((o) => groupOf(o) === wanted)
  const long = listed.length > DRAW_ALL // then only the rows in view are drawn, and none may be higher than the others
  const columns = useMemo(() => orderColumns(t, f, colors, { wide, compact, long }), [t, f, colors, wide, compact, long])

  return (
    <aside id="plan-orders" ref={box} className={css.panel} aria-label={t('plan.orders.title')}>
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
      {!inRun && <div className="orderFilters">
        {[null, ...groups].map((group) => (
          <button type="button" key={group} aria-pressed={wanted === group} onClick={() => setFilter(group)}>
            {t(`plan.orders.filter.${group ?? 'all'}`)} {f.number(group ? rows.filter((o) => groupOf(o) === group).length : rows.length)}
          </button>
        ))}
      </div>}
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
          <div>{[chosen.customer, chosen.width_mm > 0 && f.width(chosen.width_mm), chosen.due && t('plan.orders.due', { date: f.date(chosen.due) }), t(`priority.${chosen.priority}`)].filter(Boolean).join(', ')}</div>
          {chosen.reason && <div className={css.bad}>{f.issue(chosen.reason)}</div>}
          <div>
            {chosen.reason
              ? t(chosen.kind === 'stock' ? 'plan.orders.leftStock' : 'plan.orders.leftAmount', { target: f.weight(chosen.target_kg) })
              : chosen.kind === 'stock'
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
          rows={listed}
          rowKey={(o) => o.id}
          selected={picked}
          onOpen={(o) => onPick(o.id === picked ? null : o.id)}
          tone={(o) => (o.state === 'none' || o.state === 'over' || broken.has(o.id) ? 'problem' : o.state === 'short' ? 'warning' : undefined)}
          height="100%"
          empty={search ? t('plan.orders.noMatch') : inRun ? t('plan.orders.noneInRun') : undefined}
        />
      </div>
      {missing.length > 0 && (
        <details id="unplanned-orders" className={css.left}>
          <summary>{t('plan.missing', { count: missing.length })}</summary>
          <ul>
            {missing.map((issue) => (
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

function orderColumns(t: Translate, f: Format, colors: StripColors, { wide, compact, long }: Record<'wide' | 'compact' | 'long', boolean>): Column<Row>[] {
  const bare = { unit: false }
  const columns: Column<Row>[] = [
    {
      key: 'id',
      header: t('plan.orders.order'),
      width: compact ? (long ? 90 : 82) : 100,
      sort: (o) => o.id,
      cell: (o) => (
        <span className={long ? css.twoLines : undefined} title={long ? o.id : undefined}>
          <OrderMark order={o.id} colors={colors} />
        </span>
      ),
    },
    {
      key: 'width',
      header: t('plan.orders.width'),
      unit: f.units.width,
      width: f.units.width === 'in' ? (compact ? 70 : 86) : compact ? 49 : 76, // 13.9375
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
      width: compact ? (long ? 96 : 104) : 120,
      sort: (o) => RANK[o.state],
      cell: (o) => (
        <span className={`${o.state === 'none' || o.state === 'over' ? `tag ${css.wrong}` : o.state === 'short' ? `tag ${css.short}` : css.fine} ${long ? css.twoLines : ''}`}>
          {o.reason ? t('plan.orders.noCoil') : t(`orderState.${o.state}`)}
        </span>
      ),
    },
  ]
  if (wide) columns.splice(1, 0, { key: 'customer', header: t('plan.orders.customer'), sort: (o) => o.customer, cell: (o) => o.customer })
  return columns
}
