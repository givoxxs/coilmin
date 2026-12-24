import { useState } from 'react'
import { api } from '../../api/client'
import type { Line, Settings } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { SelectField, TextField } from '../../components/Field'
import { useI18n } from '../../i18n'
import { lineName } from '../../i18n/lineName'
import { sameRules } from './differences'
import { DifferencesTable } from './DifferencesTable'

const NEW = ''

const lineNamed = (lines: readonly Line[], name: string): Line | undefined => lines.find((l) => l.settings.name === name)

/** Replaces the rules of a batch by those of a saved line. */
export function TakeRulesDialog({ settings, lines, onTake, onClose }: {
  settings: Settings
  lines: readonly Line[]
  onTake: (from: Settings) => void
  onClose: () => void
}) {
  const { t } = useI18n()
  const [id, setId] = useState((lineNamed(lines, settings.name) ?? lines[0])?.id ?? '')
  const line = lines.find((l) => l.id === id)
  return (
    <ConfirmDialog
      open
      width={760}
      title={t('rules.take')}
      confirm={t('rules.takeNow')}
      disabled={!line || sameRules(settings, line.settings)}
      onClose={onClose}
      onConfirm={() => line && onTake(line.settings)}
    >
      <SelectField
        label={t('rules.fromLine')}
        value={id}
        options={lines.map((l) => ({ value: l.id, label: lineName(l.settings.name, t) }))}
        onChange={setId}
      />
      {line && <DifferencesTable now={settings} then={line.settings} />}
    </ConfirmDialog>
  )
}

/** Writes the rules of a batch back to a saved line, or makes a new line of them. */
export function StoreRulesDialog({ settings, lines, onStored, onClose }: {
  settings: Settings
  lines: readonly Line[]
  onStored: (line: Line) => void
  onClose: () => void
}) {
  const { t } = useI18n()
  const origin = lineNamed(lines, settings.name)
  const [id, setId] = useState(origin?.id ?? NEW)
  const [name, setName] = useState(() => {
    const shown = lineName(settings.name, t)
    return origin ? t('lines.copyName', { name: shown }) : shown
  })
  const line = lines.find((l) => l.id === id)
  const store = async () => {
    onStored(
      line
        ? await api.updateLine(line.id, { ...settings, name: line.settings.name })
        : await api.createLine({ ...settings, name }),
    )
  }
  return (
    <ConfirmDialog
      open
      width={760}
      title={t('rules.store')}
      confirm={t(line ? 'rules.storeNow' : 'rules.storeNew')}
      disabled={line && sameRules(line.settings, settings)}
      onClose={onClose}
      onConfirm={store}
    >
      <SelectField
        label={t('rules.toLine')}
        value={id}
        options={[...lines.map((l) => ({ value: l.id, label: lineName(l.settings.name, t) })), { value: NEW, label: t('rules.newLine') }]}
        onChange={setId}
      />
      {line ? (
        <>
          <DifferencesTable now={line.settings} then={settings} />
          <p className="muted">{t('rules.storeEffect')}</p>
        </>
      ) : (
        <TextField label={t('rules.name')} value={name} maxLength={200} onCommit={(text) => text && setName(text)} />
      )}
    </ConfirmDialog>
  )
}
