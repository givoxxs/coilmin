import { lazy, Suspense, type ReactNode, useEffect, useRef, useState } from 'react'
import { api, whenSignedOut } from '../api/client'
import type { Session } from '../api/types'
import { Button } from '../components/Button'
import { Dialog } from '../components/Dialog'
import { Notice } from '../components/Notice'
import { ToastProvider, useToast } from '../components/Toast'
import { useI18n } from '../i18n'
import { errorText } from '../i18n/describe'
import { type Route, to, useRoute } from '../lib/router'
import { useRemote } from '../lib/useRemote'
import { BatchesScreen } from '../screens/batches/BatchesScreen'
import { LoginForm, LoginScreen } from '../screens/login/LoginScreen'
import css from './App.module.css'
import { BatchFinder } from './BatchFinder'
import { BatchScreen } from './BatchScreen'
import { ErrorBoundary } from './ErrorBoundary'
import { LanguageSwitch } from './LanguageSwitch'
import { SessionContext } from './session'

const LinesScreen = lazy(() => import('../screens/lines/LinesScreen').then(m => ({default: m.LinesScreen})))

export function App() {
  const { t, lang } = useI18n()
  const { data, error, reload } = useRemote(api.session)
  const [signedOut, setSignedOut] = useState(false)

  useEffect(() => {
    whenSignedOut(() => setSignedOut(true))
    return () => whenSignedOut(() => {})
  }, [])

  if (!data) {
    return (
      <Centered>
        {error && (
          <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
            {errorText(error, lang)}
          </Notice>
        )}
      </Centered>
    )
  }
  if (data.auth_required && !data.signed_in) {
    return (
      <>
        <Centered>
          <LoginScreen onSignedIn={reload} />
        </Centered>
        <Foot />
      </>
    )
  }
  return (
    <SessionContext value={data}>
      <ToastProvider>
        <Shell session={data} />
        {/* the session ran out while somebody was working: what they were doing stays on the page behind this */}
        <Dialog open={signedOut} title={t('login.title')}>
          <LoginForm onSignedIn={() => setSignedOut(false)} />
        </Dialog>
      </ToastProvider>
    </SessionContext>
  )
}

function Centered({ children }: { children: ReactNode }) {
  return (
    <main className={css.center}>
      <div className={css.message}>{children}</div>
    </main>
  )
}

function Shell({ session }: { session: Session }) {
  const { t, lang } = useI18n()
  const toast = useToast()
  const route = useRoute()
  const page = useRef<HTMLElement>(null)
  const place = route.screen === 'batch' ? route.id : route.screen
  const tab = route.screen === 'batch' ? route.tab : null

  // like loading a new page: start at the top
  useEffect(() => {
    scrollTo(0, 0) // newer browsers return a promise here, which must not become the clean-up
    // oxlint-disable-next-line react/exhaustive-effect-dependencies -- the address is the reason to scroll
  }, [place, tab])

  const signOut = async () => {
    try {
      await api.logout()
      location.reload() // leaves nothing of the data in this window
    } catch (e) {
      toast({ tone: 'problem', text: errorText(e, lang) })
    }
  }

  return (
    <>
      <button type="button" className={css.skip} onClick={() => page.current?.focus()}>
        {t('nav.skip')}
      </button>
      <header className={`${css.bar} no-print`}>
        <a className={css.name} href={to.batches()}>
          <img src="/coilmin-white.svg" alt="Coilmin" />
        </a>
        <nav className={css.links} aria-label={t('nav.main')}>
          <a href={to.batches()} aria-current={route.screen === 'lines' ? undefined : 'page'}>
            {t('nav.batches')}
          </a>
          <a href={to.lines()} aria-current={route.screen === 'lines' ? 'page' : undefined}>
            {t('nav.lines')}
          </a>
        </nav>
        <div className={css.end}>
          {route.screen !== 'batch' && <BatchFinder />}
          <LanguageSwitch />
          {session.auth_required && (
            <Button look="quiet" onClick={signOut}>
              {t('nav.signOut')}
            </Button>
          )}
        </div>
      </header>
      <main ref={page} tabIndex={-1} className={css.page}>
        <ErrorBoundary key={place}>
          <Suspense fallback={<p role="status">{t('state.loading')}</p>}>
            <Screen route={route} />
          </Suspense>
        </ErrorBoundary>
      </main>
      <Foot />
    </>
  )
}

/** The terms of use, one click away on every screen; in a new window, so that nobody loses what they are typing. */
function Foot() {
  const { t } = useI18n()
  return (
    <footer className={`${css.foot} no-print`}>
      <a href="/licences.txt" target="_blank" rel="noreferrer">
        {t('nav.licence')}
      </a>
    </footer>
  )
}

function Screen({ route }: { route: Route }) {
  switch (route.screen) {
    case 'batches':
      return <BatchesScreen />
    case 'batch':
      return <BatchScreen key={route.id} id={route.id} tab={route.tab} query={route.query} />
    case 'lines':
      return <LinesScreen chosen={route.query.line} />
  }
}
