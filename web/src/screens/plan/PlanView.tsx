import { useCallback, useMemo, useState } from 'react'
import { api } from '../../api/client'
import type { Plan } from '../../api/types'
import { Button } from '../../components/Button'
import { Notice } from '../../components/Notice'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'
import { to } from '../../lib/router'
import { useFormat } from '../../lib/useFormat'
import { useRemote } from '../../lib/useRemote'
import { MoneyWarning } from '../rules/MoneyWarning'
import { Downloads } from './Downloads'
import { type DraftRun, startDraft, toRows } from './edits'
import { Headline } from './Headline'
import { lockedCoils } from './lockedCoils'
import { MoneyTable } from './MoneyTable'
import type { PlanProps } from './PlanTab'
import css from './PlanView.module.css'
import { isLeftOut, leftToday } from './scope'
import { SearchDialog } from './SearchForm'
import { sortCheck, useDraft } from './useDraft'
import { useSessionState } from './useSessionState'
import { tooWide } from './runGroups'
import { NameDialog, Versions } from './Versions'
import { type Locks, Workspace } from './Workspace'

const NO_COILS: string[] = []

const jumpTo = (part: string) => {
  const heading = document.getElementById(`plan-${part}`)
  heading?.focus({ preventScroll: true })
  heading?.scrollIntoView()
}

/** One stored plan with everything that can be done with it. */
export function PlanView({ plan, batch, save, reload, searching, onStarted, onShow }: PlanProps & { plan: Plan }) {
  const { t } = useI18n()
  const f = useFormat()
  const toast = useToast()
  const [searchOpen, setSearchOpen] = useState(false)
  const [naming, setNaming] = useState(false)
  const [excluded, setExcluded] = useState<{ coil: string; order: string } | null>(null)
  const [lockList, setLockList] = useSessionState(`locks.${batch.id}`, NO_COILS)

  // neither the floor nor the runs of a plan the checker refused are worth building on
  const trusted = plan.verified === false ? null : plan
  const draft = useDraft({ name: `${batch.id}.${plan.id}`, batch, base: plan.runs, floorFrom: trusted?.id ?? null })
  const saved = useMemo(() => {
    const keys = startDraft(plan.runs).map((run) => run.key)
    return sortCheck({ view: plan.view, run_problems: [] }, plan.runs, keys)
  }, [plan.view, plan.runs])

  const fromSearch = plan.kind === 'search'
  const loadLocked = useCallback(
    async (signal: AbortSignal) => (fromSearch ? lockedCoils(plan.id, signal) : 0),
    [fromSearch, plan.id],
  )
  const { data: keptCoils } = useRemote(loadLocked)

  const used = useMemo(() => new Set(draft.runs.map((run) => run.coil)), [draft.runs])
  // its own function, the same one after every change: otherwise all cards would be drawn again
  const toggle = useCallback<Locks['toggle']>(
    (coil, locked) => setLockList((old) => (locked ? [...old, coil] : old.filter((c) => c !== coil))),
    [setLockList],
  )
  const locks = useMemo<Locks>(() => ({ coils: new Set(lockList.filter((coil) => used.has(coil))), toggle }), [lockList, used, toggle])
  const rowsOn = (coils: ReadonlySet<string>) => toRows(draft.runs.filter((run) => coils.has(run.coil))).rows
  const changedCoils = new Set(draft.runs.filter((run: DraftRun) => draft.changed.has(run.key)).map((run) => run.coil))

  const forbid = useCallback(
    async (coil: string, order: string) => {
      const pair = { coil, order }
      const result = await save((b) => ({
        constraints: { ...b.constraints, forbidden: [...without(b.constraints.forbidden, pair), pair] },
      }))
      if (!result.ok) return
      setExcluded(pair)
      // the notice stands at the top of the page, the runs are far below
      toast({ text: t('plan.excluded.title', pair), action: { label: t('plan.excluded.again'), run: () => setSearchOpen(true) } })
    },
    [save, toast, t],
  )
  const allowAgain = async () => {
    const pair = excluded
    if (!pair) return
    setExcluded(null)
    await save((b) => ({ constraints: { ...b.constraints, forbidden: without(b.constraints.forbidden, pair) } }))
  }

  const ready = plan.feasible && !plan.stale && plan.verified !== false && !draft.changed.size
  const planAgain = (
    <Button icon="refresh" look={ready ? 'plain' : 'primary'} disabled={searching} onClick={() => setSearchOpen(true)}>
      {locks.coils.size > 0 ? t('plan.startRest') : t('plan.again')}
    </Button>
  )
  const senseless = plan.view.runs.some(tooWide)
  const missing = plan.issues.filter(isLeftOut)
  // a plan changed by hand is priced on the data of today, so the orders it cannot contain are those of today as well
  const { issues, orders } = batch
  const today = useMemo(() => leftToday({ issues, orders }), [issues, orders])

  return (
    <>
      <div className={css.head}>
        <h2>{plan.name}</h2>
        <span className="muted">{f.dateTime(plan.created_at)}</span>
        <div className={css.actions}>
          <nav aria-label={t('plan.below')}>
            {(['money', 'versions'] as const).map((part) => (
              <Button key={part} icon={part === 'money' ? 'data' : 'copy'} onClick={() => jumpTo(part)}>
                {t(`plan.${part}.title`)}
              </Button>
            ))}
            {planAgain}
          </nav>
          <Button icon="download" look={ready ? 'primary' : 'plain'} onClick={() => jumpTo('files')}>
            {t('plan.files.title')}
          </Button>
        </div>
      </div>
      {excluded ? (
        <Notice
          tone="info"
          title={t('plan.excluded.title', excluded)}
          actions={
            <>
              <Button disabled={searching} onClick={() => setSearchOpen(true)}>
                {t('plan.excluded.again')}
              </Button>
              <Button onClick={allowAgain}>{t('do.undo')}</Button>
            </>
          }
          onDismiss={() => setExcluded(null)}
        >
          {t('plan.excluded.text')}
        </Notice>
      ) : (
        plan.stale && (
          <Notice tone="warning" title={t('plan.stale.title')}>
            {t('plan.stale.text')}
          </Notice>
        )
      )}
      <MoneyWarning settings={batch.settings} coils={batch.coils} rules={to.batch(batch.id, 'rules')} />
      <Headline
        plan={plan}
        broken={plan.view.problems.length}
        senseless={senseless}
        groups={plan.groups}
        locked={keptCoils ?? 0}
        missing={missing.length}
      />
      <Workspace
        {...{ batch, saved, draft, locks }}
        left={draft.priced ? today : missing}
        onForbid={forbid}
        saveLabel={t('plan.draft.save')}
        onSave={() => setNaming(true)}
        tools={
          locks.coils.size > 0 && (
            <>
              <span>{t('plan.locks.count', { count: locks.coils.size })}</span>
              <Button small onClick={() => setLockList(() => [])}>
                {t('plan.locks.clear')}
              </Button>
              <Button small disabled={searching} onClick={() => setSearchOpen(true)}>
                {t('plan.startRest')}
              </Button>
            </>
          )
        }
      >
        <div className={css.details}>
          <MoneyTable plan={plan} senseless={senseless} />
          <div className="stack">
            <Versions plans={batch.plans} shown={plan.id} onOpen={onShow} onChanged={reload} />
            <Downloads plan={plan} />
          </div>
        </div>
      </Workspace>
      {searchOpen && (
        <SearchDialog
          batch={batch}
          save={save}
          locked={rowsOn(locks.coils)}
          byHand={rowsOn(new Set([...changedCoils].filter((coil) => !locks.coils.has(coil))))}
          from={trusted}
          onClose={() => setSearchOpen(false)}
          onStarted={(job) => {
            setSearchOpen(false)
            setExcluded(null)
            onStarted(job)
            scrollTo(0, 0)
          }}
        />
      )}
      {naming && (
        <NameDialog
          title={t('plan.draft.saveTitle')}
          name={t('plan.draft.name', { name: plan.name })}
          text={draft.priced && draft.priced.problems.length > 0 ? t('plan.draft.saveBroken') : t('plan.draft.saveText')}
          confirm={t('do.save')}
          onClose={() => setNaming(false)}
          onName={async (name) => {
            const stored = await api.storePlan(batch.id, { name, runs: toRows(draft.runs).rows, floor_from: trusted?.id ?? null })
            draft.discard()
            await reload()
            onShow(stored.id)
            toast({ text: t('plan.draft.saved', { name }) })
          }}
        />
      )}
    </>
  )
}

const without = <P extends { coil: string; order: string }>(pairs: readonly P[], { coil, order }: P) =>
  pairs.filter((p) => p.coil !== coil || p.order !== order)
