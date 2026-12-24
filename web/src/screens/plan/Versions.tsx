import { useMemo, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { PlanSummary } from '../../api/types'
import { Button } from '../../components/Button'
import { ConfirmDialog, Dialog } from '../../components/Dialog'
import { Field, Input } from '../../components/Field'
import { Icon } from '../../components/Icon'
import { Menu } from '../../components/Menu'
import { Notice } from '../../components/Notice'
import { type Column, Table } from '../../components/Table'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { NO_VALUE } from '../../lib/format'
import { type Format, useFormat } from '../../lib/useFormat'
import { useWidth } from '../../lib/useWidth'
import css from './Versions.module.css'

const ROOM_FOR_SHORT = 420 // on a phone the column stands under the name, so that the menu stays in view

/** A plan that breaks rules can look cheaper than any that can be cut: its costs are nothing to compare with. */
const money = (f: Format, plan: PlanSummary, value: number) => (plan.feasible ? f.money(value) : NO_VALUE)

/** All plans of the batch, newest first. */
export function Versions({ plans, shown, onOpen, onChanged }: {
  plans: readonly PlanSummary[]
  shown: string
  onOpen: (id: string) => void
  onChanged: () => Promise<void> // a plan was renamed or deleted
}) {
  const { t } = useI18n()
  const f = useFormat()
  const toast = useToast()
  const box = useRef<HTMLElement>(null)
  const wide = useWidth(box, 480) >= ROOM_FOR_SHORT
  const [renaming, setRenaming] = useState<PlanSummary | null>(null)
  const [deleting, setDeleting] = useState<PlanSummary | null>(null)

  // millions of euros or billions of dong need more room than a normal day
  const moneyWidth = Math.max(84, 18 + 7.6 * Math.max(0, ...plans.map((p) => money(f, p, p.totals.total_cost).length)))
  const columns = useMemo(
    (): Column<PlanSummary>[] => [
      {
        key: 'name',
        header: t('plan.versions.name'),
        width: moneyWidth > 96 || !wide ? 110 : 130,
        cell: (p) => (
          <div className={css.name}>
            <strong>{p.name}</strong>
            <span className="muted small">
              {f.dateTime(p.created_at)}
              {p.kind === 'edited' && `, ${t('plan.versions.edited')}`}
            </span>
            {!wide && (
              <span className="muted small">
                {t('plan.versions.total')}: <span className="nowrap">{money(f, p, p.totals.total_cost)}</span>
              </span>
            )}
            {!wide && p.totals.orders_short > 0 && (
              <span className="small">
                {t('plan.versions.short')}: {f.number(p.totals.orders_short)}
              </span>
            )}
            <Marks plan={p} />
          </div>
        ),
      },
      {
        key: 'loss',
        header: t('plan.versions.loss'),
        width: moneyWidth,
        align: 'right',
        cell: (p) => (
          <>
            <div className="nowrap">{money(f, p, p.totals.metal_cost)}</div>
            {p.feasible && <div className="muted small">{f.percent(p.totals.metal_pct)}</div>}
          </>
        ),
      },
      ...(wide
        ? [
            {
              key: 'total', header: t('plan.versions.total'), hint: t('plan.versions.totalHint'), width: moneyWidth, align: 'right' as const,
              cell: (p: PlanSummary) => money(f, p, p.totals.total_cost),
            },
            { key: 'short', header: t('plan.versions.short'), width: 58, align: 'right' as const, cell: (p: PlanSummary) => f.number(p.totals.orders_short) },
          ]
        : []),
      {
        key: 'menu',
        header: '',
        width: 36,
        align: 'right',
        control: true,
        cell: (p) => (
          <Menu
            small
            label={t('do.more', { name: p.name })}
            items={[
              { label: t('do.rename'), icon: 'pencil', onSelect: () => setRenaming(p) },
              { label: t('do.delete'), icon: 'trash', danger: true, onSelect: () => setDeleting(p) },
            ]}
          />
        ),
      },
    ],
    [t, f, moneyWidth, wide],
  )

  return (
    <section ref={box} className={`panel ${css.versions}`} aria-labelledby="plan-versions">
      <h2 id="plan-versions" tabIndex={-1}>{t('plan.versions.title')}</h2>
      <Table
        label={t('plan.versions.title')}
        columns={columns}
        rows={plans}
        rowKey={(p) => p.id}
        selected={shown}
        onOpen={(p) => onOpen(p.id)}
        height="auto"
      />
      {renaming && (
        <NameDialog
          title={t('plan.versions.rename', { name: renaming.name })}
          name={renaming.name}
          confirm={t('do.rename')}
          onClose={() => setRenaming(null)}
          onName={async (name) => {
            await api.renamePlan(renaming.id, name)
            setRenaming(null)
            await onChanged()
          }}
        />
      )}
      <ConfirmDialog
        open={deleting !== null}
        danger
        title={t('plan.versions.deleteTitle', { name: deleting?.name ?? '' })}
        confirm={t('do.delete')}
        onClose={() => setDeleting(null)}
        onConfirm={async () => {
          if (!deleting) return
          await api.deletePlan(deleting.id)
          setDeleting(null)
          toast({ text: t('plan.versions.deleted', { name: deleting.name }) })
          await onChanged()
        }}
      >
        <p>{t('plan.versions.deleteText')}</p>
      </ConfirmDialog>
    </section>
  )
}

function Marks({ plan }: { plan: PlanSummary }) {
  const { t } = useI18n()
  return (
    <>
      {plan.stale && (
        <span className={css.stale}>
          <Icon name="warning" size={14} />
          {t('plan.versions.stale')}
        </span>
      )}
      {!plan.feasible || plan.verified === false ? (
        <span className={css.broken}>
          <Icon name="problem" size={14} />
          {plan.verified === false ? t('plan.versions.refused') : t('plan.versions.broken')}
        </span>
      ) : (
        plan.verified === null && plan.totals.metal_pct !== null && <span className="muted small">{t('plan.versions.unchecked')}</span>
      )}
    </>
  )
}

/** Asks for a name; a failure shows inside and the dialog stays open. */
export function NameDialog({ title, name, confirm, text, onName, onClose }: {
  title: string
  name: string
  confirm: string
  text?: string
  onName: (name: string) => Promise<unknown>
  onClose: () => void
}) {
  const { t, lang } = useI18n()
  const [draft, setDraft] = useState(name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const ready = draft.trim() !== ''
  const submit = async () => {
    if (!ready || busy) return
    setBusy(true)
    setError(null)
    try {
      await onName(draft.trim())
    } catch (e) {
      setError(e)
      setBusy(false)
    }
  }
  return (
    <Dialog
      open
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t('do.cancel')}</Button>
          <Button look="primary" busy={busy} disabled={!ready} onClick={submit}>
            {confirm}
          </Button>
        </>
      }
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        {text && <p>{text}</p>}
        <Field label={t('plan.versions.name')}>
          {(control) => (
            <Input {...control} value={draft} maxLength={200} onFocus={(e) => e.target.select()} onChange={(e) => setDraft(e.target.value)} />
          )}
        </Field>
        {error !== null && <Notice tone="problem">{errorText(error, lang)}</Notice>}
      </form>
    </Dialog>
  )
}
