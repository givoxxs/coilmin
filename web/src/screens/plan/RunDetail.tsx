import { useMemo } from 'react'
import type { Batch, CoilRow, ViewOrder, ViewRun } from '../../api/types'
import { Button, IconButton } from '../../components/Button'
import { OrderMark } from '../../components/CoilBar'
import { Checkbox, Select } from '../../components/Field'
import { Menu } from '../../components/Menu'
import { NumberInput } from '../../components/NumberField'
import { useI18n } from '../../i18n'
import type { StripColors } from '../../lib/stripColors'
import { useFormat } from '../../lib/useFormat'
import { type DraftRun, removeRun, setConsumed, setCount, setLeftover } from './edits'
import { edgeOf, mayServe } from './fits'
import css from './RunDetail.module.css'
import type { Draft } from './useDraft'

/** The strips of one run in figures, and everything that can be changed about it. */
export function RunDetail({ row, run, coil, batch, orders, colors, edit, onForbid }: {
  row: DraftRun
  run: ViewRun | null
  coil: CoilRow | undefined // undefined: not in the data any more
  batch: Batch
  orders: ReadonlyMap<string, ViewOrder> // as the plan with all changes serves them
  colors: StripColors
  edit: Draft['edit']
  onForbid?: (coil: string, order: string) => void
}) {
  const { t } = useI18n()
  const f = useFormat()
  const { settings, constraints } = batch
  const rows = useMemo(() => new Map(batch.orders.map((o) => [o.id, o])), [batch.orders])
  const width = coil?.width_mm ?? run?.width_mm ?? 0
  const used = row.strips.reduce((sum, s) => sum + s.count * (rows.get(s.order)?.width_mm ?? orders.get(s.order)?.width_mm ?? 0), 0)
  const edges = 2 * (coil ? edgeOf(settings, coil) : 0)
  const count = row.strips.reduce((sum, s) => sum + s.count, 0)
  const leftover = run?.pieces.find((p) => p.kind === 'remnant')

  const choices = useMemo(() => {
    if (!coil) return []
    const taken = new Set(row.strips.map((s) => s.order))
    const missing = (id: string) => orders.get(id)?.short_kg ?? 0
    return batch.orders
      .filter((o) => !taken.has(o.id) && mayServe(settings, constraints, coil, o))
      .toSorted((a, b) => missing(b.id) - missing(a.id) || b.width_mm - a.width_mm)
      .map((o) => {
        const text = t('plan.run.orderChoice', { order: o.id, width: f.width(o.width_mm), customer: o.customer || t(`kind.${o.kind}`) })
        return { value: o.id, label: missing(o.id) > 0 ? `${text}, ${t('plan.run.needs', { weight: f.weight(missing(o.id)) })}` : text }
      })
  }, [coil, row.strips, orders, batch.orders, settings, constraints, t, f])

  return (
    <div className={css.detail}>
      {row.strips.length > 0 && (
        <table className={css.strips}>
          <thead>
            <tr>
              <th scope="col">{t('plan.orders.order')}</th>
              <th scope="col" className={css.right}>{t('plan.orders.width')}</th>
              <th scope="col" className={css.center}>{t('plan.run.strips')}</th>
              <th scope="col" className={`${css.right} ${css.extra}`}>{t('plan.run.each')}</th>
              <th scope="col" className={`${css.right} ${css.extra}`}>{t('plan.run.gives')}</th>
              <th scope="col" className={css.now}>{t('plan.run.orderNow')}</th>
              <th scope="col" aria-label={t('plan.run.more')} />
            </tr>
          </thead>
          <tbody>
            {row.strips.map((s) => {
              const order = orders.get(s.order)
              const known = rows.get(s.order) ?? order
              const pieces = run?.pieces.filter((p) => p.order === s.order) ?? []
              return (
                <tr key={s.order}>
                  <td>
                    <OrderMark order={s.order} colors={colors} />
                    {known?.customer && <div className="muted small">{known.customer}</div>}
                  </td>
                  <td className={`${css.right} ${css.width}`}>{known && f.width(known.width_mm)}</td>
                  <td className={css.center}>
                    <span className={css.stepper}>
                      <IconButton
                        small
                        look="plain"
                        icon="minus"
                        label={t('plan.run.minus', { order: s.order })}
                        onClick={() => edit((runs) => setCount(runs, row.key, s.order, s.count - 1))}
                      />
                      <NumberInput
                        kind="integer"
                        aria-label={t('plan.run.count', { order: s.order })}
                        value={s.count}
                        min={0}
                        max={500}
                        required
                        onCommit={(n) => n !== null && edit((runs) => setCount(runs, row.key, s.order, n))}
                      />
                      <IconButton
                        small
                        look="plain"
                        icon="plus"
                        label={t('plan.run.plus', { order: s.order })}
                        onClick={() => edit((runs) => setCount(runs, row.key, s.order, s.count + 1))}
                      />
                    </span>
                  </td>
                  <td className={`${css.right} ${css.extra}`}>{pieces[0]?.coil_kg !== undefined && f.weight(pieces[0].coil_kg)}</td>
                  <td className={`${css.right} ${css.extra}`}>{pieces.length > 0 && f.weight(pieces.reduce((sum, p) => sum + p.kg, 0))}</td>
                  <td className={css.now} data-label={t('plan.run.orderNow')}>
                    {order && (
                      <span className={order.state === 'short' || order.state === 'none' || order.state === 'over' ? css.bad : undefined}>
                        {order.kind === 'stock'
                          ? t('plan.orders.stockAmount', { now: f.weight(order.delivered_kg), most: f.weight(order.max_kg) })
                          : t('plan.run.ofOrder', { now: f.weight(order.delivered_kg), target: f.weight(order.target_kg), state: t(`orderState.${order.state}`) })}
                      </span>
                    )}
                  </td>
                  <td className={css.right}>
                    <Menu
                      small
                      label={t('do.more', { name: s.order })}
                      items={[
                        { label: t('plan.run.takeOut'), icon: 'close', onSelect: () => edit((runs) => setCount(runs, row.key, s.order, 0)) },
                        ...(onForbid
                          ? [{ label: t('plan.run.forbid', { order: s.order, coil: row.coil }), icon: 'lock' as const, onSelect: () => onForbid(row.coil, s.order) }]
                          : []),
                      ]}
                    />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      {count > 0 && (
        <p className="muted small">
          {used > width
            ? t('plan.run.tooWide', { strips: t('count.strips', { count }), used: f.width(used), width: f.width(width) })
            : t('plan.run.room', {
                strips: t('count.strips', { count }),
                used: f.width(used),
                width: f.width(width),
                rest: f.width(width - used),
                edges: f.width(edges),
              })}
          {run && ` ${t('plan.run.most', { most: run.max_strips })}`}
        </p>
      )}
      <div className={css.controls}>
        {coil && (
          <Select
            className={css.add}
            aria-label={t('plan.run.addOrder')}
            value=""
            disabled={choices.length === 0}
            options={[{ value: '', label: choices.length > 0 ? t('plan.run.addOrder') : t('plan.run.noOrder') }, ...choices]}
            onChange={(order) => order && edit((runs) => setCount(runs, row.key, order, 1))}
          />
        )}
        {run && (
          <span className={css.weight}>
            <Checkbox
              label={t('plan.run.whole', { weight: f.weight(run.coil_kg) })}
              checked={row.consumed_kg === null}
              onChange={(whole) => edit((runs) => setConsumed(runs, row.key, whole ? null : Math.round(run.consumed_kg / 2)))}
            />
            {row.consumed_kg !== null && (
              <label className={css.used}>
                {t('plan.run.used')}
                <NumberInput
                  kind="weight"
                  value={row.consumed_kg}
                  above={0}
                  max={run.coil_kg}
                  required
                  onCommit={(kg) => kg !== null && edit((runs) => setConsumed(runs, row.key, kg))}
                />
                {f.units.weight}
              </label>
            )}
          </span>
        )}
        <Checkbox
          label={leftover ? t('plan.run.keepWidth', { width: f.width(leftover.width_mm) }) : t('plan.run.keep')}
          checked={row.keep_remnant}
          disabled={!settings.keep_remnants && !row.keep_remnant}
          hint={settings.keep_remnants ? undefined : t('plan.run.keepOff')}
          onChange={(keep) => edit((runs) => setLeftover(runs, row.key, keep))}
        />
        <Button small look="quiet" icon="trash" onClick={() => edit((runs) => removeRun(runs, row.key))}>
          {t('plan.run.remove')}
        </Button>
      </div>
    </div>
  )
}
