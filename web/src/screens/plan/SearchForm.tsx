import { type ReactNode, useMemo, useRef, useState } from 'react'
import { api, type ApiError, asApiError } from '../../api/client'
import type { Batch, Constraints, Problem, RunProblem, RunRow } from '../../api/types'
import type { Change, Save } from '../../app/batchStore'
import { useSession } from '../../app/session'
import { Button, IconButton } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Checkbox, RadioGroup } from '../../components/Field'
import { Notice } from '../../components/Notice'
import { NumberField } from '../../components/NumberField'
import { useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { to } from '../../lib/router'
import { useFormat } from '../../lib/useFormat'
import { MoneyWarning } from '../rules/MoneyWarning'
import { useSessionState } from './useSessionState'
import { scopeOf } from './scope'
import css from './SearchForm.module.css'

const TIMES = [15, 60, 300]
const LEAST = 5 // less is over before anything is found
const FIRST_CHOICE = { choice: '60', custom: 120 }

export type SearchRequest = {
  batch: Batch
  save: Save
  /** Runs that stay exactly as they are. */
  locked: readonly RunRow[]
  /** Runs changed by hand but not saved; the user decides whether they stay as well. */
  byHand?: readonly RunRow[]
  /** The search starts here instead of from nothing. */
  from: { id: string; name: string; feasible: boolean } | null
  onStarted: (job: string) => void
}

type Form = { body: ReactNode; button: ReactNode }

/** Everything about starting a search; the caller decides whether it stands on the page or in a dialog. */
function useSearchForm({ batch, save, locked: lockedRuns, byHand = [], from, onStarted }: SearchRequest): Form {
  const { t, lang } = useI18n()
  const f = useFormat()
  const { limits } = useSession()
  const [time, setTime] = useSessionState('searchTime', FIRST_CHOICE)
  const [keepByHand, setKeepByHand] = useState(true)
  const [badTime, setBadTime] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const locked = keepByHand ? [...lockedRuns, ...byHand] : lockedRuns
  const scope = useMemo(() => scopeOf(batch), [batch])
  const seconds = time.choice === 'custom' ? time.custom : Number(time.choice)
  const saving = useRef<Promise<unknown>>(undefined)
  const nothing = scope.coils.count === 0 || scope.orders.count + scope.stock.count === 0

  const start = async () => {
    if (time.choice === 'custom' && badTime) return // the field says why
    setBusy(true)
    setError(null)
    try {
      await saving.current // an exclusion taken back a moment ago has to reach the server first
      const { job } = await api.solve(batch.id, { seconds, locked: [...locked], start_plan: from?.id ?? null, name: t('plan.name') })
      onStarted(job)
    } catch (e) {
      setError(asApiError(e))
      setBusy(false)
    }
  }

  const problems = (error?.params.problems ?? []) as (Problem | RunProblem)[]
  const body = (
    <div className="stack">
      <MoneyWarning settings={batch.settings} coils={batch.coils} rules={to.batch(batch.id, 'rules')} />
      <section>
        <h3>{t('plan.scope.title')}</h3>
        <ul className={css.list}>
          <li>{t('plan.scope.coils', { coils: t('count.coils', { count: scope.coils.count }), weight: f.weight(scope.coils.kg) })}</li>
          <li>{t('plan.scope.orders', { orders: t('count.orders', { count: scope.orders.count }), weight: f.weight(scope.orders.kg) })}</li>
          {scope.stock.count > 0 && <li>{t('plan.scope.stock', { count: scope.stock.count })}</li>}
          {scope.unusable.orders.length > 0 && (
            <li>
              <a href={to.batch(batch.id, 'data')}>{t('plan.scope.badOrders', { count: scope.unusable.orders.length })}</a>
            </li>
          )}
          {scope.unusable.coils > 0 && <li>{t('plan.scope.badCoils', { count: scope.unusable.coils })}</li>}
          {scope.setAside.orders + scope.setAside.coils > 0 && (
            <li>
              {t('plan.scope.setAside', {
                coils: t('count.coils', { count: scope.setAside.coils }),
                orders: t('count.orders', { count: scope.setAside.orders }),
              })}
            </li>
          )}
          {locked.length > 0 && <li>{t('plan.scope.locked', { count: locked.length })}</li>}
          {/* a plan that breaks rules may only be cheap because of that */}
          {from?.feasible && <li>{t('plan.scope.from', { name: from.name })}</li>}
        </ul>
      </section>
      {byHand.length > 0 && (
        <Checkbox
          label={t('plan.scope.byHand', { runs: t('count.runs', { count: byHand.length }) })}
          hint={keepByHand ? undefined : t('plan.scope.byHandLost')}
          checked={keepByHand}
          onChange={setKeepByHand}
        />
      )}
      <Exclusions constraints={batch.constraints} save={(change) => (saving.current = save(change))} />
      <div className={css.times}>
        <RadioGroup
          label={t('plan.time.title')}
          value={time.choice}
          onChange={(choice) => {
            setBadTime(false)
            setTime((old) => ({ ...old, choice }))
          }}
          options={[
            ...TIMES.filter((s) => s <= limits.max_seconds).map((s) => ({
              value: String(s),
              label: f.duration(s).replace(/ 00.*$/, ''),
              hint: t(s === 15 ? 'plan.time.short' : s === 60 ? 'plan.time.normal' : 'plan.time.long'),
            })),
            { value: 'custom', label: t('plan.time.custom') },
          ]}
        />
        {time.choice === 'custom' && (
          <NumberField
            className={css.custom}
            label={t('plan.time.seconds')}
            kind="integer"
            value={time.custom}
            min={LEAST}
            max={limits.max_seconds}
            required
            hint={t('plan.time.range', { min: LEAST, max: limits.max_seconds })}
            onProblem={(problem) => setBadTime(problem !== null)}
            onCommit={(custom) => custom !== null && setTime((old) => ({ ...old, custom }))}
          />
        )}
      </div>
      {error && (
        <Notice tone="problem" title={errorText(error, lang)}>
          {problems.map((p) => (
            // the server counts the runs that were sent, not those of the plan, so only the coil helps
            <div key={`${p.code} ${p.message}`}>
              {'where' in p ? f.problem({ ...p, where: p.where.replace(/^run \d+, /, '') }) : f.runProblem(p)}
            </div>
          ))}
        </Notice>
      )}
    </div>
  )
  const button = (
    <Button look="primary" busy={busy} disabled={nothing} onClick={start}>
      {locked.length > 0 ? t('plan.startRest') : t('plan.start')}
    </Button>
  )
  return { body, button }
}

/** Before the first plan. */
export function SearchPanel(props: SearchRequest) {
  const { t } = useI18n()
  const { body, button } = useSearchForm(props)
  return (
    <section className={`panel ${css.panel}`}>
      <h2>{t('plan.first.title')}</h2>
      <p>{t('plan.first.text')}</p>
      {body}
      <div className="row">{button}</div>
    </section>
  )
}

/** When there is a plan already. */
export function SearchDialog({ onClose, ...props }: SearchRequest & { onClose: () => void }) {
  const { t } = useI18n()
  const { body, button } = useSearchForm(props)
  return (
    <Dialog
      open
      title={props.locked.length > 0 ? t('plan.startRest') : t('plan.again')}
      onClose={onClose}
      width={560}
      footer={
        <>
          <Button onClick={onClose}>{t('do.cancel')}</Button>
          {button}
        </>
      }
    >
      {body}
    </Dialog>
  )
}

function Exclusions({ constraints, save }: { constraints: Constraints; save: (change: Change) => void }) {
  const { t } = useI18n()
  const { forbidden } = constraints
  if (forbidden.length === 0) return null
  const remove = (coil: string, order: string) =>
    save((b) => ({
      constraints: { ...b.constraints, forbidden: b.constraints.forbidden.filter((x) => x.coil !== coil || x.order !== order) },
    }))
  return (
    <section>
      <h3>{t('plan.exclusions.title')}</h3>
      <ul className={css.exclusions}>
        {forbidden.map(({ coil, order }) => (
          <li key={`${coil}\n${order}`}>
            {t('plan.exclusions.item', { coil, order })}
            <IconButton small icon="close" label={t('plan.exclusions.remove', { coil, order })} onClick={() => remove(coil, order)} />
          </li>
        ))}
      </ul>
    </section>
  )
}
