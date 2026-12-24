import { type ComponentType, lazy, Suspense, useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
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
import { BatchFinder } from './BatchFinder'
import { type Tab, TABS, to } from '../lib/router'
import { UnitsProvider } from '../lib/useFormat'
import { usePreference } from '../lib/usePreference'
import { useTitle } from '../lib/useTitle'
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
  data: lazy(() => import('../screens/data/DataTab').then(m => ({default: m.DataTab}))),
  plan: lazy(() => import('../screens/plan/PlanTab').then(m => ({default: m.PlanTab}))),
  compare: lazy(() => import('../screens/compare/CompareTab').then(m => ({default: m.CompareTab}))),
  buying: lazy(() => import('../screens/buying/BuyingTab').then(m => ({default: m.BuyingTab}))),
  rules: lazy(() => import('../screens/rules/RulesTab').then(m => ({default: m.RulesTab}))),
}

/** `auto`: nobody has chosen yet, so the width of the window decides. */
type Sidebar = 'auto' | 'open' | 'closed'
const isSidebar = (v: unknown) => v === 'auto' || v === 'open' || v === 'closed'

/** Whether the window is at least this wide, kept up to date. */
function useWindowFrom(px: number): boolean {
  const query = `(min-width: ${px}px)`
  const subscribe = useCallback((changed: () => void) => {
    const media = matchMedia(query)
    media.addEventListener('change', changed)
    return () => media.removeEventListener('change', changed)
  }, [query])
  return useSyncExternalStore(subscribe, () => matchMedia(query).matches)
}

export function BatchScreen({ id, tab, query }: { id: string; tab: Tab; query: Record<string, string> }) {
  const { t, lang } = useI18n()
  const [sidebar, setSidebar] = usePreference<Sidebar>('sidebar', 'auto', isSidebar)
  const beside = useWindowFrom(1081) // as in the style sheet; below it the navigation is a bar at the top
  const roomy = useWindowFrom(1500)
  const compact = beside && (sidebar === 'auto' ? !roomy : sidebar === 'closed')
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
  // one element in one of two places, never both: it is the heading of the page
  const title = (
    <>
      <BatchName key={batch.id} name={batch.name} onRename={(name) => void save({ name })} />
      {batch.sample && batch.name !== t('state.demo') && <span className="tag">{t('state.demo')}</span>}
    </>
  )
  return (
    <UnitsProvider settings={batch.settings}>
      <div className={`${css.layout} ${compact ? css.compact : ''}`}>
        <div className={`${css.head} no-print`}>
          <div className={css.top}>
            <a href={to.batches()} className={css.back} aria-label={t('batch.back')} title={t('batch.back')}>
              <Icon name="arrow" size={17} />
              <span>{t('batch.back')}</span>
            </a>
            <BatchFinder batch={batch} />
            {!compact && title}
            <div className={css.toggle}>
              <IconButton small icon={compact ? 'expand' : 'collapse'} aria-expanded={!compact}
                label={t(compact ? 'batch.expand' : 'batch.collapse')} onClick={() => setSidebar(compact ? 'open' : 'closed')} />
            </div>
          </div>
          <TabLinks
            label={t('batch.tabs')}
            value={tab}
            tabs={TABS.map((value) => ({ value, icon: value, label: t(`tab.${value}`), href: to.batch(id, value) }))}
          />
          <SaveState state={state} t={t} />
        </div>
        <div className={css.content}>
          {compact && <div className={`${css.slim} no-print`}>{title}</div>}
          <ErrorBoundary key={tab}>
            <Suspense fallback={<p role="status">{t('state.loading')}</p>}>
              <TabScreen batch={batch} save={save} saving={state.saving} reload={reload} query={query} />
            </Suspense>
          </ErrorBoundary>
        </div>
      </div>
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
