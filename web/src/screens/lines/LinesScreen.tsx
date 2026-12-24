import { useEffect, useRef, useState } from 'react'
import { api, asApiError } from '../../api/client'
import type { Line, Settings } from '../../api/types'
import { Button } from '../../components/Button'
import { ConfirmDialog } from '../../components/Dialog'
import { Notice } from '../../components/Notice'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'
import { lineName } from '../../i18n/lineName'
import { errorText } from '../../i18n/describe'
import { navigate, to } from '../../lib/router'
import { UnitsProvider } from '../../lib/useFormat'
import { useLeaveWarning } from '../../lib/useKept'
import { useRemote } from '../../lib/useRemote'
import { useTitle } from '../../lib/useTitle'
import { changedFields } from '../rules/differences'
import { refusedRules } from '../rules/rules'
import { SettingsForm } from '../rules/SettingsForm'
import css from './LinesScreen.module.css'
import { ToBatchDialog } from './ToBatchDialog'

/** The name counts as well, other than in `changedFields`. */
function changesOf(before: Settings, after: Settings): Partial<Settings> {
  const fields = Object.entries(after) as [keyof Settings, unknown][]
  return Object.fromEntries(fields.filter(([field, value]) => JSON.stringify(value) !== JSON.stringify(before[field])))
}

/** The saved slitting lines: a list to choose from and the rules of the chosen one. */
export function LinesScreen({ chosen }: { chosen: string | undefined }) {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data: lines, error, reload } = useRemote(api.lines)
  const [dialog, setDialog] = useState<{ kind: 'delete' | 'toBatch'; line: Line } | null>(null) // about this line, whatever the list does
  // what the user has changed shows at once; otherwise a second quick change would build on settings without the first
  const [changed, setChanged] = useState<Line | null>(null)
  const sending = useRef(Promise.resolve())
  const [waiting, setWaiting] = useState(0)
  const [refused, setRefused] = useState<{ id: string; problems: Record<string, string> } | null>(null)
  useLeaveWarning(waiting > 0)
  useTitle(t('lines.title'))
  useEffect(() => {
    const refresh = () => {
      if (waiting > 0) return
      setChanged(null)
      reload()
    }
    addEventListener('focus', refresh)
    return () => removeEventListener('focus', refresh)
  }, [reload, waiting])

  if (!lines) {
    return error ? (
      <Notice tone="problem" title={t('error.title')} actions={<Button onClick={reload}>{t('do.retry')}</Button>}>
        {errorText(error, lang)}
      </Notice>
    ) : (
      <p className="muted">{t('state.loading')}</p>
    )
  }

  const stored = lines.find((l) => l.id === chosen) ?? lines[0]
  const line = changed && changed.id === stored?.id ? changed : stored
  // the line in question, as it is after a save that was still on its way, but never another one
  const about = dialog && (line?.id === dialog.line.id ? line : dialog.line)
  const report = (e: unknown) => toast({ tone: 'problem', text: errorText(e, lang) })

  const change = ({ id, settings: before }: Line, settings: Settings) => {
    setChanged({ id, settings })
    setWaiting((n) => n + 1)
    sending.current = sending.current.then(async () => {
      try {
        // only what was changed here, on top of what somebody else may have saved in the meantime
        const now = (await api.lines()).find((l) => l.id === id)?.settings
        const saved = await api.updateLine(id, now ? { ...now, ...changesOf(before, settings) } : settings)
        setChanged((shown) => (shown?.settings === settings ? saved : shown))
        setRefused(null)
      } catch (e) {
        setChanged(null)
        const { fields } = asApiError(e)
        setRefused({ id, problems: refusedRules(fields, changedFields(before, settings)[0] ?? 'name') })
        toast({ tone: 'problem', text: t('lines.notSaved', { name: lineName(before.name, t), reason: errorText(e, lang) }) })
      }
      setWaiting((n) => n - 1)
      reload()
    })
  }
  const copy = async (original: Line) => {
    try {
      const name = t('lines.copyName', { name: lineName(original.settings.name, t) })
      const created = await api.createLine({ ...original.settings, name })
      reload()
      navigate(to.lines(created.id))
    } catch (e) {
      report(e)
    }
  }

  return (
    <div className="stack">
      <h1>{t('lines.title')}</h1>
      <p className="muted">{t('lines.intro')}</p>
      <div className={css.columns}>
        <nav className={`panel ${css.list}`} aria-label={t('lines.list')}>
          {lines.map((l) => (
            <a key={l.id} href={to.lines(l.id)} aria-current={l === stored ? 'true' : undefined}>
              {lineName((l === stored && line ? line : l).settings.name, t)}
            </a>
          ))}
        </nav>
        {line && (
          <UnitsProvider settings={line.settings}>
            <section className={`panel stack ${css.line}`} aria-label={lineName(line.settings.name, t)}>
              <div className={css.head}>
                <h2>{lineName(line.settings.name, t)}</h2>
                <div className="row">
                  <span className="muted small" role="status">
                    {t(waiting > 0 ? 'state.saving' : 'state.saved')}
                  </span>
                  <Button small onClick={() => setDialog({ kind: 'toBatch', line })}>
                    {t('lines.toBatch')}
                  </Button>
                  <Button small icon="copy" onClick={() => copy(line)}>
                    {t('lines.copy')}
                  </Button>
                  <Button small look="danger" icon="trash" disabled={lines.length === 1} onClick={() => setDialog({ kind: 'delete', line })}>
                    {t('lines.delete')}
                  </Button>
                </div>
              </div>
              {lines.length === 1 && <p className="muted small">{t('lines.deleteLast')}</p>}
              <SettingsForm
                key={line.id}
                settings={line.settings}
                problems={refused?.id === line.id ? refused.problems : undefined}
                onChange={(settings) => change(line, settings)}
              />
            </section>
          </UnitsProvider>
        )}
      </div>
      {dialog?.kind === 'toBatch' && about && (
        <UnitsProvider settings={about.settings}>
          <ToBatchDialog
            settings={about.settings}
            onClose={() => setDialog(null)}
            onCopied={(batch) => {
              setDialog(null)
              toast({ tone: 'done', text: t('lines.copied', { batch: batch.name, name: lineName(about.settings.name, t) }) })
            }}
          />
        </UnitsProvider>
      )}
      <ConfirmDialog
        open={dialog?.kind === 'delete'}
        danger
        title={t('lines.deleteTitle', { name: lineName(about?.settings.name ?? '', t) })}
        confirm={t('do.delete')}
        onClose={() => setDialog(null)}
        onConfirm={async () => {
          if (!about) return
          await api.deleteLine(about.id)
          setDialog(null)
          navigate(to.lines(), { replace: true })
          reload()
        }}
      >
        <p>{t('lines.deleteBody')}</p>
      </ConfirmDialog>
    </div>
  )
}
