import { useCallback, useMemo, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { Plan } from '../../api/types'
import type { TabProps } from '../../app/BatchScreen'
import { Button, LinkButton } from '../../components/Button'
import { EmptyState } from '../../components/EmptyState'
import { Notice } from '../../components/Notice'
import { useToast } from '../../components/Toast'
import { hasText, useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { navigate, to } from '../../lib/router'
import { useRemote } from '../../lib/useRemote'
import { type JobEnd, LiveSearch } from './LiveSearch'
import { standingPlan } from './figures'
import css from './PlanTab.module.css'
import { PlanView } from './PlanView'
import { SearchPanel } from './SearchForm'

export function PlanTab({ batch, save, reload, query }: TabProps) {
  const { t } = useI18n()
  const toast = useToast()
  const [started, setStarted] = useState<string | null>(null)
  const [ended, setEnded] = useState<string | null>(null) // the batch may name a finished job until it is loaded again
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null)
  const job = started ?? (batch.running_job === ended ? null : batch.running_job)
  // a plan that breaks rules or that the checker refused is only shown to those who ask for it
  const summary = batch.plans.find((p) => p.id === query.plan) ?? standingPlan(batch.plans)

  const show = (plan: string) => navigate(to.batch(batch.id, 'plan', { plan }), { replace: true })
  const start = (id: string) => {
    setFailure(null)
    setStarted(id)
    void reload() // the batch then names the job, for when the user comes back from another tab
  }
  const end = async (result: JobEnd) => {
    await reload()
    setEnded(job)
    setStarted(null)
    if ('plan' in result) {
      show(result.plan)
      toast({ text: t('plan.live.ready') })
    } else if (result.error.code === 'stopped_before_start') toast({ text: t('plan.live.cancelled') })
    else setFailure(result.error)
  }

  // plans stay in sight after their coils are used up and gone from the list
  if (!summary && (batch.coils.length === 0 || batch.orders.length === 0)) {
    return (
      <div className="panel">
        <EmptyState
          title={t('plan.empty.title')}
          actions={
            <LinkButton look="primary" href={to.batch(batch.id, 'data')}>
              {t('plan.empty.action')}
            </LinkButton>
          }
        >
          {t('plan.empty.text')}
        </EmptyState>
      </div>
    )
  }
  return (
    <div className={css.tab}>
      {failure && (
        <Notice tone="problem" title={t('plan.failed')} onDismiss={() => setFailure(null)}>
          {hasText(`error.${failure.code}`) ? t(`error.${failure.code}` as 'error.job_failed') : failure.message}
        </Notice>
      )}
      {job && <LiveSearch key={job} job={job} onEnd={end} />}
      {summary ? (
        <LoadedPlan id={summary.id} {...{ batch, save, reload, query }} searching={job !== null} onStarted={start} onShow={show} />
      ) : (
        !job && <SearchPanel batch={batch} save={save} locked={[]} from={null} onStarted={start} />
      )}
    </div>
  )
}

export type PlanProps = Omit<TabProps, 'query' | 'saving'> & {
  searching: boolean
  onStarted: (job: string) => void
  onShow: (plan: string) => void
}

function LoadedPlan({ id, ...rest }: PlanProps & { id: string }) {
  const { t, lang } = useI18n()
  // a stored plan never changes, so going back to a version needs no waiting
  const seen = useRef(new Map<string, Plan>())
  const load = useCallback(async (signal: AbortSignal) => {
    const plan = seen.current.get(id) ?? (await api.plan(id, signal))
    seen.current.set(id, plan)
    return plan
  }, [id])
  const { data: plan, error, reload } = useRemote(load)
  const { batch } = rest
  // name and marks come from the batch, which is loaded again after every change
  const current = useMemo(() => {
    const summary = plan && batch.plans.find((p) => p.id === plan.id)
    return summary ? { ...plan, ...summary } : plan
  }, [plan, batch.plans])

  if (error) {
    return (
      <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
        {errorText(error, lang)}
      </Notice>
    )
  }
  return current ? <PlanView key={current.id} plan={current} {...rest} /> : <p className="muted">{t('state.loading')}</p>
}
