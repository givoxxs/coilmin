import { type ComponentType, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import type { Batch } from '../api/types'
import { Button, IconButton, LinkButton } from '../components/Button'
import { Dialog } from '../components/Dialog'
import { TextInput } from '../components/Field'
import { Icon } from '../components/Icon'
import { Notice } from '../components/Notice'
import { TabLinks } from '../components/Tabs'
import { useToast } from '../components/Toast'
import { type Translate, useI18n } from '../i18n'
import { errorText } from '../i18n/describe'
import { type Tab, TABS, to } from '../lib/router'
import { UnitsProvider } from '../lib/useFormat'
import { useTitle } from '../lib/useTitle'
import { BuyingTab } from '../screens/buying/BuyingTab'
import { CompareTab } from '../screens/compare/CompareTab'
import { DataTab } from '../screens/data/DataTab'
import { PlanTab } from '../screens/plan/PlanTab'
import { RulesTab } from '../screens/rules/RulesTab'
import css from './BatchScreen.module.css'
import { type BatchState, BatchStore, type Conflict, type Save } from './batchStore'
import { ErrorBoundary } from './ErrorBoundary'

/** What every tab gets. */
export type TabProps = {
  /** The batch as the user sees it, including changes that are still on their way to the server. */
  batch: Batch
  /**
   * Stores a change. It shows at once; `rev`, retries after a lost connection and changes by other people are taken care
   * of, and a failure is told to the user. The answer is for screens that want to mark refused fields (`error.fields`).
   */
  save: Save
  /** Changes are on their way to the server. */
  saving: boolean
  /** Loads the batch again, e.g. after a planning run has added a plan. */
  reload: () => Promise<void>
  /** From the address, e.g. {plan: "7"} in #/batches/42/plan?plan=7. */
  query: Record<string, string>
}

const SCREENS: Record<Tab, ComponentType<TabProps>> = {
  data: DataTab,
  plan: PlanTab,
  compare: CompareTab,
  buying: BuyingTab,
  rules: RulesTab,
}

export function BatchScreen({ id, tab, query }: { id: string; tab: Tab; query: Record<string, string> }) {
  const { t, lang } = useI18n()
  const { state, save, reload } = useBatch(id)
  const { batch, error } = state
  useTitle(batch ? `${batch.name}, ${t(`tab.${tab}`)}` : '')

  if (error && !batch) {
    const gone = error.status === 404
    return (
      <Notice
        tone="problem"
        title={gone ? t('batch.gone') : t('error.title')}
        actions={
          <>
            {!gone && <Button onClick={reload}>{t('do.retry')}</Button>}
            <LinkButton href={to.batches()}>{t('batch.back')}</LinkButton>
          </>
        }
      >
        {gone ? t('batch.goneText') : errorText(error, lang)}
      </Notice>
    )
  }
  if (!batch) return <p className="muted">{t('state.loading')}</p>

  const TabScreen = SCREENS[tab]
  return (
    <UnitsProvider settings={batch.settings}>
      <div className={`${css.head} no-print`}>
        <div className={css.top}>
          <a href={to.batches()} className={css.back} aria-label={t('batch.back')} title={t('batch.back')}>
            <Icon name="arrow" size={19} />
          </a>
          <BatchName key={batch.id} name={batch.name} onRename={(name) => void save({ name })} />
          {batch.sample && batch.name !== t('state.demo') && <span className="tag">{t('state.demo')}</span>}
          <SaveState state={state} t={t} />
        </div>
        <TabLinks
          label={t('batch.tabs')}
          value={tab}
          tabs={TABS.map((value) => ({ value, icon: value, label: t(`tab.${value}`), href: to.batch(id, value) }))}
        />
      </div>
      <ErrorBoundary key={tab}>
        <TabScreen batch={batch} save={save} saving={state.saving} reload={reload} query={query} />
      </ErrorBoundary>
      {state.conflict && <ConflictDialog conflict={state.conflict} t={t} />}
    </UnitsProvider>
  )
}

function useBatch(id: string): { state: BatchState; save: Save; reload: () => Promise<void> } {
  const { t, lang } = useI18n()
  const toast = useToast()
  const [merged, setMerged] = useState(0)
  const store = useMemo(() => new BatchStore(id, () => setMerged((n) => n + 1)), [id])
  const state = useSyncExternalStore(store.subscribe, store.getState)

  useEffect(() => {
    void store.load()
    // somebody else may have changed it while this window was in the background
    const refresh = () => void store.load()
    addEventListener('focus', refresh)
    return () => removeEventListener('focus', refresh)
  }, [store])

  useEffect(() => {
    if (merged > 0) toast({ text: t('batch.merged') })
  }, [merged, toast, t])

  useEffect(() => {
    if (!state.saving) return undefined
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    addEventListener('beforeunload', warn)
    return () => removeEventListener('beforeunload', warn)
  }, [state.saving])

  const save = useMemo<Save>(
    () => async (change) => {
      const result = await store.save(change)
      // after a conflict the user has just decided and needs no message
      if (!result.ok && result.error.code !== 'stale_rev') {
        toast({ tone: 'problem', text: t('batch.notSaved', { reason: errorText(result.error, lang) }) })
      }
      return result
    },
    [store, toast, t, lang],
  )
  return { state, save, reload: store.load }
}

function BatchName({ name, onRename }: { name: string; onRename: (name: string) => void }) {
  const { t } = useI18n()
  const [editing, setEditing] = useState(false)
  if (!editing) {
    return (
      <div className={css.name}>
        <h1>{name}</h1>
        <IconButton icon="pencil" label={t('do.rename')} small onClick={() => setEditing(true)} />
      </div>
    )
  }
  return (
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- only notices that the input inside is done
    <div
      className={css.name}
      onBlur={() => setEditing(false)}
      onKeyDown={(e) => (e.key === 'Enter' || e.key === 'Escape') && setEditing(false)}
    >
      <TextInput
        aria-label={t('batch.name')}
        maxLength={200}
        // oxlint-disable-next-line jsx-a11y/no-autofocus -- the user has just asked to type here
        autoFocus
        onFocus={(e) => e.target.select()}
        value={name}
        onCommit={(text) => text && onRename(text)}
      />
    </div>
  )
}

function SaveState({ state, t }: { state: BatchState; t: Translate }) {
  return (
    <span className={css.state} role="status">
      {state.waiting ? (
        <span className={css.late}>{t('batch.waiting')}</span>
      ) : state.saving ? (
        t('state.saving')
      ) : (
        <>
          <Icon name="verified" size={16} />
          {t('state.saved')}
        </>
      )}
    </span>
  )
}

function ConflictDialog({ conflict, t }: { conflict: Conflict; t: Translate }) {
  return (
    <Dialog
      open
      title={t('conflict.title')}
      footer={
        <>
          <Button onClick={() => conflict.choose(true)}>{t('conflict.mine')}</Button>
          <Button look="primary" onClick={() => conflict.choose(false)} data-autofocus>
            {t('conflict.theirs')}
          </Button>
        </>
      }
    >
      <p>{t('conflict.body', { fields: conflict.fields.map((field) => t(`field.${field}`)).join(', ') })}</p>
    </Dialog>
  )
}
