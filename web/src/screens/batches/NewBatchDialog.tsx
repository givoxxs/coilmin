import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { Batch } from '../../api/types'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field, Input, RadioGroup, SelectField } from '../../components/Field'
import { Notice } from '../../components/Notice'
import { useI18n } from '../../i18n'
import { lineName } from '../../i18n/lineName'
import { errorText } from '../../i18n/describe'
import { CURRENCIES } from '../../lib/money'
import { useFormat } from '../../lib/useFormat'
import { useRemote } from '../../lib/useRemote'
import { usePriceFields } from '../rules/PriceFields'

export type StartWith = 'empty' | 'metric' | 'inch'

export function NewBatchDialog({ first, onClose, onCreated }: {
  first: StartWith
  onClose: () => void
  onCreated: (batch: Batch) => void
}) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const form = useId()
  const { data: lines } = useRemote(api.lines)
  const [today] = useState(() => new Date().toISOString())
  const [start, setStart] = useState(first)
  const [typed, setTyped] = useState<string | null>(null) // null: the proposed name was not touched
  const [line, setLine] = useState('')
  const [missing, setMissing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const why = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (failure !== null) why.current?.scrollIntoView({ block: 'nearest' }) // the prices push it out of sight on a laptop
  }, [failure])

  const proposed =
    start === 'empty' ? t('newBatch.defaultName', { date: f.date(today) }) : t('newBatch.demoName')
  const name = typed ?? proposed

  const rules = start === 'empty' ? (lines?.find((l) => l.id === line) ?? lines?.[0])?.settings : undefined // a sample has its own
  const [chosen, setChosen] = useState<string | null>(null) // null: the currency of the line
  const currency = chosen ?? rules?.currency ?? ''
  const prices = usePriceFields({ width_unit: 'mm', weight_unit: 'kg', ...rules, currency })
  const otherMoney = rules && currency !== rules.currency

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (!name.trim()) {
      setMissing(true)
      return
    }
    const money = otherMoney ? prices.take() : null
    if (otherMoney && !money) return
    setBusy(true)
    setFailure(null)
    try {
      onCreated(
        await api.createBatch({
          name: name.trim(),
          ...(line && start === 'empty' && { line_id: line }),
          ...(rules && money && { settings: { ...rules, currency, ...money } }),
          ...(start !== 'empty' && { sample: start, lang }),
        }),
      )
    } catch (error) {
      setFailure(error)
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      title={t('newBatch.title')}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{t('do.cancel')}</Button>
          <Button type="submit" form={form} look="primary" busy={busy}>
            {t('newBatch.create')}
          </Button>
        </>
      }
    >
      <form id={form} className="stack" onSubmit={submit} noValidate>
        <Field label={t('newBatch.name')} error={missing ? t('newBatch.nameMissing') : null}>
          {(control) => (
            <Input
              {...control}
              value={name}
              maxLength={200}
              onFocus={(e) => e.target.select()}
              onChange={(e) => {
                setTyped(e.target.value)
                setMissing(false)
              }}
            />
          )}
        </Field>
        <RadioGroup
          label={t('newBatch.content')}
          value={start}
          onChange={setStart}
          options={[
            { value: 'empty', label: t('newBatch.empty'), hint: t('newBatch.emptyHint') },
            { value: 'metric', label: t('newBatch.metric'), hint: t('newBatch.demoHint') },
            { value: 'inch', label: t('newBatch.inch'), hint: t('newBatch.demoHint') },
          ]}
        />
        {start === 'empty' && lines && lines.length > 1 && (
          <SelectField
            label={t('newBatch.line')}
            hint={t('newBatch.lineHint')}
            value={line || (lines[0]?.id ?? '')}
            options={lines.map((l) => ({ value: l.id, label: lineName(l.settings.name, t) }))}
            onChange={setLine}
          />
        )}
        {rules && (
          <SelectField
            label={t('rules.currency')}
            hint={otherMoney ? t('newBatch.currencyOther', { currency: rules.currency }) : t('newBatch.currencyHint')}
            value={currency}
            options={[...new Set([rules.currency, ...CURRENCIES])].map((code) => ({ value: code, label: code }))}
            onChange={setChosen}
          />
        )}
        {otherMoney && prices.fields}
        {failure !== null && (
          <div ref={why}>
            <Notice tone="problem">{errorText(failure, lang)}</Notice>
          </div>
        )}
      </form>
    </Dialog>
  )
}
