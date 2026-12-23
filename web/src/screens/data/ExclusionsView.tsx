import { type FormEvent, useId, useState } from 'react'
import type { Batch } from '../../api/types'
import { Button, IconButton } from '../../components/Button'
import { Field, Input } from '../../components/Field'
import { Table } from '../../components/Table'
import { type PlainKey, useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import css from './Data.module.css'
import type { Sheet } from './fields'
import type { Changes } from './history'
import { forbidPair, skippedIn, skipRows } from './rows'

/** Everything the plan must leave out: single coils, single orders, and orders that may not come from a certain coil. */
export function ExclusionsView({ batch, changes }: { batch: Batch; changes: Changes }) {
  const { t } = useI18n()
  const f = useFormat()
  const { forbidden } = batch.constraints
  const coils = new Map(batch.coils.map((c) => [c.id, `${c.grade}, ${f.thickness(c.thickness_mm)} × ${f.width(c.width_mm)}`]))
  const orders = new Map(batch.orders.map((o) => [o.id, [o.customer, f.width(o.width_mm)].filter(Boolean).join(', ')]))

  return (
    <div className={`stack ${css.view}`}>
      <section className="stack">
        <div>
          <h2>{t('data.pairs.title')}</h2>
          <p className="muted">{t('data.pairs.intro')}</p>
        </div>
        <PairForm
          coils={coils}
          orders={orders}
          taken={(coil, order) => forbidden.some((p) => p.coil === coil && p.order === order)}
          onAdd={(coil, order) => void changes.apply(t('data.did.forbid', { coil, order }), (b) => forbidPair(b, coil, order, true))}
        />
        {forbidden.length > 0 && (
          <Table
            label={t('data.pairs.title')}
            rows={forbidden}
            rowKey={(p) => JSON.stringify([p.coil, p.order])}
            columns={[
              { key: 'order', header: t('data.col.order'), width: 160, sort: (p) => p.order, cell: (p) => p.order },
              { key: 'orderInfo', header: '', cell: (p) => <span className="muted">{orders.get(p.order)}</span> },
              { key: 'coil', header: t('data.pairs.notFrom'), width: 160, sort: (p) => p.coil, cell: (p) => p.coil },
              { key: 'coilInfo', header: '', cell: (p) => <span className="muted">{coils.get(p.coil)}</span> },
              {
                key: 'remove', header: '', width: 48,
                cell: ({ coil, order }) => (
                  <IconButton
                    small
                    icon="trash"
                    label={t('data.pairs.remove', { coil, order })}
                    onClick={() => void changes.apply(t('data.did.allow', { coil, order }), (b) => forbidPair(b, coil, order, false))}
                  />
                ),
              },
            ]}
          />
        )}
      </section>
      <SkippedList sheet="orders" title="data.skippedOrders" info={orders} batch={batch} changes={changes} />
      <SkippedList sheet="coils" title="data.skippedCoils" info={coils} batch={batch} changes={changes} />
    </div>
  )
}

function PairForm({ coils, orders, taken, onAdd }: {
  coils: ReadonlyMap<string, string>
  orders: ReadonlyMap<string, string>
  taken: (coil: string, order: string) => boolean
  onAdd: (coil: string, order: string) => void
}) {
  const { t } = useI18n()
  const list = useId()
  const [typed, setTyped] = useState({ order: '', coil: '' })
  const [checked, setChecked] = useState(false)
  const wrong = {
    order: checked && !orders.has(typed.order.trim()) ? t('data.pairs.noOrder') : null,
    coil: checked && !coils.has(typed.coil.trim())
      ? t('data.pairs.noCoil')
      : checked && taken(typed.coil.trim(), typed.order.trim())
        ? t('data.pairs.already')
        : null,
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const [coil, order] = [typed.coil.trim(), typed.order.trim()]
    if (!coils.has(coil) || !orders.has(order) || taken(coil, order)) {
      setChecked(true)
      return
    }
    onAdd(coil, order)
    setTyped({ order: '', coil: '' })
    setChecked(false)
  }
  const box = (name: 'order' | 'coil', label: PlainKey, options: ReadonlyMap<string, string>) => (
    <Field label={t(label)} error={wrong[name]} className={css.pairField}>
      {(control) => (
        <>
          <Input
            {...control}
            list={`${list}-${name}`}
            autoComplete="off"
            value={typed[name]}
            onChange={(e) => {
              setTyped({ ...typed, [name]: e.target.value })
              setChecked(false)
            }}
          />
          <datalist id={`${list}-${name}`}>
            {[...options].map(([id, info]) => (
              <option key={id} value={id} label={`${id}, ${info}`} />
            ))}
          </datalist>
        </>
      )}
    </Field>
  )
  return (
    <form className={css.pairForm} onSubmit={submit} noValidate>
      {box('order', 'data.pairs.order', orders)}
      {box('coil', 'data.pairs.coil', coils)}
      <Button type="submit" icon="plus">
        {t('data.pairs.add')}
      </Button>
    </form>
  )
}

function SkippedList({ sheet, title, info, batch, changes }: {
  sheet: Sheet
  title: 'data.skippedOrders' | 'data.skippedCoils'
  info: ReadonlyMap<string, string>
  batch: Batch
  changes: Changes
}) {
  const { t } = useI18n()
  const ids = skippedIn(batch, sheet)
  return (
    <section className="stack">
      <div>
        <h2>{t(title, { count: ids.length })}</h2>
        <p className="muted">{t('data.skippedIntro')}</p>
      </div>
      {ids.length > 0 && (
        <ul className={css.skipped}>
          {ids.map((id) => (
            <li key={id}>
              <strong>{id}</strong> <span className="muted">{info.get(id)}</span>
              <Button small onClick={() => void changes.apply(t('data.did.use', { id }), (b) => skipRows(b, sheet, [id], false))}>
                {t('data.useAgain')}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
