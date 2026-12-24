import { useEffect, useMemo, useState } from 'react'
import { api } from '../../api/client'
import type { Settings } from '../../api/types'
import type { TabProps } from '../../app/BatchScreen'
import { Button } from '../../components/Button'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'
import { lineName } from '../../i18n/lineName'
import { useRemote } from '../../lib/useRemote'
import { useChanges } from '../data/history'
import { onUndoKey } from '../data/shortcuts'
import { UndoButton } from '../data/UndoButton'
import { StoreRulesDialog, TakeRulesDialog } from './CopyDialogs'
import { changedFields, fieldLabel } from './differences'
import css from './RulesTab.module.css'
import { refusedRules } from './rules'
import { SettingsForm } from './SettingsForm'

/** The rules of one batch: a copy of a line's rules that can be changed without touching the line. */
export function RulesTab({ batch, save }: TabProps) {
  const { t } = useI18n()
  const toast = useToast()
  const changes = useChanges(batch.id, save)
  const { data: lines, reload } = useRemote(api.lines)
  const [problems, setProblems] = useState<Record<string, string>>({})
  const [dialog, setDialog] = useState<'take' | 'store' | null>(null)
  const { settings } = batch
  const { undo } = changes
  useEffect(() => onUndoKey(undo), [undo])

  const change = async (next: Settings) => {
    const fields = changedFields(settings, next)
    const [field] = fields
    if (!field) return
    const changed = Object.fromEntries(fields.map((name) => [name, next[name]]))
    // only this rule, on top of the newest ones: they may have been loaded again since the form was drawn
    const done = fields.includes('currency')
      ? t('rules.did.currency', { currency: next.currency }) // and the two prices that go with it
      : t('rules.did.change', { rule: fieldLabel(field, t) })
    const result = await changes.apply(done, (b) => ({
      settings: { ...b.settings, ...changed },
    }))
    setProblems((old) => {
      const others = Object.fromEntries(Object.entries(old).filter(([name]) => !fields.includes(name as keyof Settings)))
      return result.ok ? others : { ...others, ...refusedRules(result.error.fields, field) }
    })
  }

  const grades = useMemo(
    () => [...new Set([...batch.orders, ...batch.coils].map((r) => r.grade))].toSorted(),
    [batch.orders, batch.coils],
  )
  const origin = lines?.find((l) => l.settings.name === settings.name)
  const count = origin ? changedFields(origin.settings, settings).length : 0

  return (
    <div className="stack">
      <h2 className={css.title}>{t('tab.rules')}</h2>
      <section className={`panel ${css.origin}`} aria-label={t('rules.origin')}>
        <div>
          <p>{t('rules.intro')}</p>
          <p className="muted">
            {origin
              ? count === 0
                ? t('rules.asLine', { name: lineName(settings.name, t) })
                : t('rules.notAsLine', { name: lineName(settings.name, t), count })
              : lines && t('rules.noLine', { name: lineName(settings.name, t) })}
          </p>
        </div>
        <div className="row">
          <Button disabled={!lines} onClick={() => setDialog('take')}>
            {t('rules.take')}
          </Button>
          <Button disabled={!lines} onClick={() => setDialog('store')}>
            {t('rules.store')}
          </Button>
          <UndoButton changes={changes} />
        </div>
      </section>
      <div className={`panel ${css.rules}`}>
        <SettingsForm settings={settings} problems={problems} grades={grades} coils={batch.coils} named={false} onChange={(next) => void change(next)} />
      </div>
      {lines && dialog === 'take' && (
        <TakeRulesDialog
          settings={settings}
          lines={lines}
          onClose={() => setDialog(null)}
          onTake={(from) => {
            setDialog(null)
            setProblems({})
            void changes.apply(t('rules.did.take', { name: from.name }), () => ({ settings: from }), { announce: true })
          }}
        />
      )}
      {lines && dialog === 'store' && (
        <StoreRulesDialog
          settings={settings}
          lines={lines}
          onClose={() => setDialog(null)}
          onStored={(line) => {
            setDialog(null)
            toast({ tone: 'done', text: t('rules.stored', { name: lineName(line.settings.name, t) }) })
            reload()
          }}
        />
      )}
    </div>
  )
}
