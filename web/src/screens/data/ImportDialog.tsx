import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from 'react'
import { api, downloads } from '../../api/client'
import type { Batch, ImportKind, Inspection, ReadOptions, ReadResult, RunRow } from '../../api/types'
import type { Save } from '../../app/batchStore'
import { useSession } from '../../app/session'
import { Button, LinkButton } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Checkbox, Field, RadioGroup, Select, SelectField } from '../../components/Field'
import { FileDrop } from '../../components/FileDrop'
import { Notice } from '../../components/Notice'
import { NumberField } from '../../components/NumberField'
import { type Column, Table } from '../../components/Table'
import { hasText, type PlainKey, type Translate, translate, useI18n } from '../../i18n'
import { errorText, localized } from '../../i18n/describe'
import { sameCurrency } from '../../lib/format'
import { type Format, useFormat } from '../../lib/useFormat'
import { fieldLabel, type Values, valuesOf } from './fields'
import { useChanges } from './history'
import css from './ImportDialog.module.css'
import { fileFromCopied } from './paste'
import { type ImportMode, importRows, type Twins, unknownIds } from './rows'

const TYPES = ['.xlsx', '.xlsm', '.csv', '.tsv', '.txt'] as const
const READ_AFTER_MS = 250
const PREVIEW_ROWS = 6
const TOTALS_NAMED = 10

export type ImportDialogProps = {
  kind: ImportKind // 'actual' is the plan that was really run
  batch: Batch
  save: Save
  onClose: () => void
  /** Cells the user has already copied from a spreadsheet; the dialog starts with them. */
  pasted?: string
}

type Source = { file: File; inspection: Inspection }

/**
 * Brings a list from Excel or CSV into the batch: choose or paste, check what was understood, take it over. Show it only
 * while it is wanted: `{open && <ImportDialog kind="actual" batch={batch} save={save} onClose={...} />}`.
 */
export function ImportDialog({ kind, batch, save, onClose, pasted }: ImportDialogProps) {
  const { t, lang } = useI18n()
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const inspect = useCallback(
    async (file: File, sheet?: string) => {
      setBusy(true)
      setFailure(null)
      try {
        setSource({ file, inspection: await api.inspectImport(file, kind, sheet) })
      } catch (e) {
        setFailure(e)
      } finally {
        setBusy(false)
      }
    },
    [kind],
  )
  const inspectText = useCallback((text: string) => void inspect(fileFromCopied(text, t('import.copiedCells'))), [inspect, t])

  const started = useRef(false)
  useEffect(() => {
    if (!pasted || started.current) return
    started.current = true
    inspectText(pasted)
  }, [pasted, inspectText])

  const problem = failure !== null && <Notice tone="problem">{errorText(failure, lang)}</Notice>
  if (source) {
    return (
      <CheckStep
        // another file or sheet starts with its own guesses
        key={`${source.file.name}/${source.file.lastModified}/${source.inspection.sheet}`}
        {...{ kind, batch, save, onClose, source, problem }}
        onSheet={(sheet) => void inspect(source.file, sheet)}
        onBack={() => {
          setSource(null)
          setFailure(null)
        }}
      />
    )
  }
  return (
    <Dialog open title={t(`import.title.${kind}`)} width={680} onClose={onClose} footer={<Button onClick={onClose}>{t('do.cancel')}</Button>}>
      <ChooseStep kind={kind} busy={busy} problem={problem} onFile={(file) => void inspect(file)} onText={inspectText} />
    </Dialog>
  )
}

function ChooseStep({ kind, busy, problem, onFile, onText }: {
  kind: ImportKind
  busy: boolean
  problem: ReactNode
  onFile: (file: File) => void
  onText: (text: string) => void
}) {
  const { t, lang } = useI18n()
  const { units } = useFormat()
  const { limits } = useSession()
  const [text, setText] = useState('')
  return (
    <div className="stack">
      <p>{t(`import.intro.${kind}`)}</p>
      <FileDrop types={TYPES} maxMb={limits.upload_mb} busy={busy} onFile={onFile} />
      <Field label={t('import.paste')} hint={t('import.pasteHint')}>
        {(control) => (
          <textarea
            {...control}
            className={css.paste}
            rows={4}
            value={text}
            readOnly={busy}
            onChange={(e) => setText(e.target.value)}
            onPaste={(e) => {
              const copied = e.clipboardData.getData('text/plain')
              if (text || !copied.trim()) return
              e.preventDefault()
              setText(copied)
              onText(copied)
            }}
          />
        )}
      </Field>
      {text.trim() !== '' && (
        <div>
          <Button busy={busy} onClick={() => onText(text)}>
            {t('import.useText')}
          </Button>
        </div>
      )}
      {problem}
      <div className="row">
        <LinkButton small icon="download" href={downloads.template(kind, units.width, units.weight, lang)} download>
          {t(`data.template.${kind}`)}
        </LinkButton>
        <span className="muted small">{t('import.templateHint')}</span>
      </div>
    </div>
  )
}

type Reading = { of: ReadOptions; result: ReadResult | null; failure: unknown }

function CheckStep({ kind, batch, save, source, problem, onSheet, onBack, onClose }: {
  kind: ImportKind
  batch: Batch
  save: Save
  source: Source
  problem: ReactNode
  onSheet: (sheet: string) => void
  onBack: () => void
  onClose: () => void
}) {
  const { t, lang } = useI18n()
  const { limits } = useSession()
  const { apply } = useChanges(batch.id, save)
  const { file, inspection } = source
  const [options, setOptions] = useState<ReadOptions>(() => optionsFrom(kind, inspection))
  const [reading, setReading] = useState<Reading | null>(null)
  const empty = batch[kind].length === 0
  const [mode, setMode] = useState<ImportMode>(batch.sample || kind === 'actual' ? 'replace' : 'append')
  const [twins, setTwins] = useState<Twins>('file')
  const otherUnits = options.width_unit !== batch.settings.width_unit
  const [switchUnits, setSwitchUnits] = useState(batch.coils.length === 0 && batch.orders.length === 0)
  const [busy, setBusy] = useState(false)
  const [refused, setRefused] = useState<unknown>(null)

  // read again shortly after every change, so that the rows below always show what these choices lead to
  useEffect(() => {
    let current = true
    const timer = setTimeout(async () => {
      try {
        const result = await api.readImport(file, options)
        if (current) setReading({ of: options, result, failure: null })
      } catch (e) {
        if (current) setReading({ of: options, result: null, failure: e })
      }
    }, READ_AFTER_MS)
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [file, options])

  const upToDate = reading?.of === options
  const result = reading?.result ?? null
  const rows = result?.rows ?? []
  const missing = new Set(result?.errors.filter((e) => e.code === 'column_missing').map((e) => e.column))
  const errors = result?.errors.filter((e) => e.code !== 'column_missing') ?? []

  const known = kind === 'actual' ? null : new Set(valuesOf(batch, kind).map((r) => r.id))
  const same = known ? (rows as readonly Values[]).filter((r) => known.has(r.id)).length : 0
  const total = empty || mode === 'replace' ? rows.length : batch[kind].length + rows.length - same
  const tooMany = total > limits.rows
  const inFile = inspection.columns.find((c) => c.index === options.mapping.price_per_kg)?.currency
  const strangers = kind === 'actual' ? unknownIds(batch, rows as RunRow[]) : []

  const submit = async () => {
    if (!result) return
    setBusy(true)
    setRefused(null)
    const text = t(`data.did.import.${kind}`, { count: rows.length })
    const { width_unit, weight_unit } = options
    const answer = await apply(
      text,
      (b) => ({
        ...importRows(b, { kind, rows: result.rows, given: givenFields(options), mode: empty ? 'replace' : mode, twins }),
        ...(otherUnits && switchUnits && { settings: { ...b.settings, width_unit, weight_unit } }),
      }),
      { announce: true },
    )
    setBusy(false)
    if (answer.ok) onClose()
    else setRefused(answer.error)
  }

  const ready = upToDate && rows.length > 0 && !tooMany
  return (
    <Dialog
      open
      title={t(`import.title.${kind}`)}
      width={1120}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onBack}>{t('import.otherFile')}</Button>
          <span className={css.space} />
          <Button onClick={onClose}>{t('do.cancel')}</Button>
          <Button look="primary" busy={busy} disabled={!ready} onClick={submit}>
            {rows.length > 0 ? t(`import.do.${kind}`, { count: rows.length }) : t('import.doNone')}
          </Button>
        </>
      }
    >
      <div className={css.sections}>
        <FileLine {...{ file, inspection, options, setOptions, onSheet }} />
        {problem}
        {inspection.doubts.length > 0 && (
          <Notice tone="warning" title={t('import.doubts')}>
            <ul className={css.doubts}>
              {inspection.doubts.map(({ code, columns }) => (
                <li key={code}>{t(`import.doubt.${code}`, { columns: columns.join(', ') })}</li>
              ))}
            </ul>
          </Notice>
        )}
        {inFile && !sameCurrency(inFile, batch.settings.currency) && (
          <Notice tone="warning" title={t('import.otherCurrency', { file: inFile, batch: batch.settings.currency })}>
            {t('import.otherCurrencyHint', { batch: batch.settings.currency })}
          </Notice>
        )}
        <Mapping kind={kind} inspection={inspection} options={options} setOptions={setOptions} missing={missing} />
        <UnitChoices kind={kind} options={options} setOptions={setOptions} />

        <section className={css.section} aria-busy={!upToDate}>
          <h3>{t('import.result')}</h3>
          {reading?.failure ? (
            <Notice tone="problem">{errorText(reading.failure, lang)}</Notice>
          ) : !result ? (
            <p className="muted">{t('import.reading')}</p>
          ) : (
            <>
              <p role="status">
                <strong>{t(`import.good.${kind}`, { count: rows.length })}</strong>{' '}
                {errors.length > 0 && <span className={css.bad}>{t('import.bad', { count: errors.length })}</span>}{' '}
                {result.skipped_blank > 0 && (
                  <span className="muted">{t('import.blank', { count: result.skipped_blank })}</span>
                )}{' '}
                {result.hidden_rows > 0 && t('import.hidden', { count: result.hidden_rows })}
              </p>
              {result.skipped_totals.length > 0 && <SkippedTotals totals={result.skipped_totals} />}
              {missing.size > 0 && <Notice tone="problem">{t('import.columnsMissing')}</Notice>}
              {errors.length > 0 && <ErrorList errors={errors} />}
              {rows.length > 0 && <Preview kind={kind} result={result} options={options} />}
            </>
          )}
        </section>

        {strangers.length > 0 && (
          <Notice tone="warning" title={t('data.actual.unknown', { count: strangers.length })}>
            {strangers.slice(0, 20).join(', ')}
            {strangers.length > 20 && ' …'}
          </Notice>
        )}
        {rows.length > 0 && !empty && (
          <RadioGroup
            label={t('import.mode')}
            value={mode}
            onChange={setMode}
            options={[
              { value: 'append', label: t(`import.append.${kind}`, { count: batch[kind].length }) },
              { value: 'replace', label: t(`import.replace.${kind}`, { count: batch[kind].length }), hint: t('import.replaceHint') },
            ]}
          />
        )}
        {rows.length > 0 && !empty && mode === 'append' && same > 0 && (
          <RadioGroup
            label={t('import.twins', { count: same })}
            value={twins}
            onChange={setTwins}
            options={[
              { value: 'file', label: t('import.twinsFile'), hint: t('import.twinsFileHint') },
              { value: 'table', label: t('import.twinsTable') },
            ]}
          />
        )}
        {otherUnits && rows.length > 0 && (
          <Checkbox
            label={t(options.width_unit === 'in' ? 'import.toInches' : 'import.toMetric')}
            hint={t('import.unitsHint')}
            checked={switchUnits}
            onChange={setSwitchUnits}
          />
        )}
        {tooMany && <Notice tone="problem">{t('import.tooMany', { total, limit: limits.rows })}</Notice>}
        {refused !== null && <Notice tone="problem">{errorText(refused, lang)}</Notice>}
      </div>
    </Dialog>
  )
}

function optionsFrom(kind: ImportKind, inspection: Inspection): ReadOptions {
  const { sheet, header_row, mapping, width_unit, thickness_unit, weight_unit, price_unit, decimal, date_order } = inspection
  return { kind, sheet, header_row, mapping, width_unit, thickness_unit, weight_unit, price_unit, decimal, date_order }
}

type OptionProps = { options: ReadOptions; setOptions: (options: ReadOptions) => void }

function FileLine({ file, inspection, options, setOptions, onSheet }: OptionProps & {
  file: File
  inspection: Inspection
  onSheet: (sheet: string) => void
}) {
  const { t } = useI18n()
  const { sheets, sheet, rows } = inspection
  return (
    <div className={css.file}>
      <div>
        <strong>{file.name}</strong>
        <div className="muted small">{t('count.rows', { count: rows })}</div>
      </div>
      {sheets.length > 1 && (
        <SelectField
          label={t('import.sheet')}
          value={sheet ?? ''}
          options={sheets.map((name) => ({ value: name, label: name }))}
          onChange={onSheet}
        />
      )}
      <NumberField
        kind="integer"
        label={t('import.headerRow')}
        hint={t('import.headerRowHint')}
        className={css.headerRow}
        required
        min={0}
        max={1000}
        value={options.header_row}
        onCommit={(row) => row !== null && setOptions({ ...options, header_row: row })}
      />
    </div>
  )
}

/** 0 -> A, 27 -> AB */
function columnLetter(index: number): string {
  const rest = Math.floor(index / 26)
  return (rest > 0 ? columnLetter(rest - 1) : '') + String.fromCodePoint(65 + (index % 26))
}

function Mapping({ kind, inspection, options, setOptions, missing }: OptionProps & {
  kind: ImportKind
  inspection: Inspection
  missing: ReadonlySet<string>
}) {
  const { t } = useI18n()
  const id = useId()
  const { columns, fields, header_row } = inspection
  // the names were read from the row the server found; with another one only the letters are certain
  const nameOf = (c: Inspection['columns'][number]) => {
    const letter = columnLetter(c.index)
    const text = options.header_row === header_row ? c.name : c.samples[0]
    return text && text !== letter ? `${letter}: ${text}` : letter
  }
  const choices = [
    { value: '', label: t('import.noColumn') },
    ...columns.map((c) => ({ value: String(c.index), label: nameOf(c) })),
  ]
  const used = new Set(Object.values(options.mapping))
  const unused = columns.filter((c) => !used.has(c.index) && c.samples.length > 0)
  return (
    <section className={css.section}>
      <h3>{t('import.columns')}</h3>
      <div className={css.mapping}>
        {fields.map(({ name, required }) => {
          const column = options.mapping[name] ?? null
          const samples = columns.find((c) => c.index === column)?.samples ?? []
          const label = fieldLabel(kind, name)
          return (
            <div key={name} className={css.field}>
              <label htmlFor={`${id}-${name}`}>
                {label ? t(label) : name}
                {required && <span className={css.required}> {t('import.required')}</span>}
              </label>
              <Select
                id={`${id}-${name}`}
                value={column === null ? '' : String(column)}
                options={choices}
                aria-invalid={missing.has(name) || undefined}
                onChange={(value) =>
                  setOptions({ ...options, mapping: { ...options.mapping, [name]: value === '' ? null : Number(value) } })
                }
              />
              <span className={`${css.samples} muted small`} title={samples.join(' · ')}>
                {samples.slice(0, 3).join(' · ')}
              </span>
            </div>
          )
        })}
      </div>
      {unused.length > 0 && <p className="muted small">{t('import.unused', { columns: unused.map(nameOf).join(', ') })}</p>}
    </section>
  )
}

const LENGTHS = ['mm', 'in'] as const
const WEIGHTS = ['kg', 't', 'lb'] as const

/** Only what matters for the chosen columns. */
function UnitChoices({ kind, options, setOptions }: OptionProps & { kind: ImportKind }) {
  const { t } = useI18n()
  const has = (...names: string[]) => names.some((name) => (options.mapping[name] ?? null) !== null)
  const choice = <Name extends 'width_unit' | 'thickness_unit' | 'weight_unit' | 'price_unit' | 'decimal' | 'date_order'>(
    name: Name, label: PlainKey, values: readonly ReadOptions[Name][],
  ) => (
    <SelectField
      label={t(label)}
      value={options[name] as string}
      options={values.map((value) => ({ value: value as string, label: t(`import.${name}.${value}` as PlainKey) }))}
      onChange={(value) => setOptions({ ...options, [name]: value })}
    />
  )
  return (
    <section className={css.section}>
      <h3>{t('import.units')}</h3>
      <div className={css.units}>
        {has('thickness_mm') && choice('thickness_unit', 'import.thicknessUnit', LENGTHS)}
        {has('width_mm', 'edge_trim_mm') && choice('width_unit', 'import.widthUnit', LENGTHS)}
        {has('weight_kg', 'consumed_kg', 'min_strip_kg', 'max_strip_kg') && choice('weight_unit', 'import.weightUnit', WEIGHTS)}
        {has('price_per_kg') && choice('price_unit', 'import.priceUnit', ['kg', 't', 'lb', 'cwt'])}
        {choice('decimal', 'import.decimal', ['.', ','])}
        {kind === 'orders' && has('due') && choice('date_order', 'import.dateOrder', ['ymd', 'dmy', 'mdy'])}
      </div>
    </section>
  )
}

/** Named one by one, so that nobody misses a row that was no total. */
function SkippedTotals({ totals }: { totals: ReadResult['skipped_totals'] }) {
  const { t } = useI18n()
  const rows = totals.slice(0, TOTALS_NAMED).map(({ row, text }) => `${row} (${text})`)
  if (totals.length > TOTALS_NAMED) rows.push('…')
  return <p className="muted">{t('import.totals', { count: totals.length, rows: rows.join(', ') })}</p>
}

type Numbered = ReadResult['errors'][number] & { n: number }

function ErrorList({ errors }: { errors: ReadResult['errors'] }) {
  const { t, lang } = useI18n()
  const { units } = useFormat()
  const rows = errors.map((e, n): Numbered => ({ ...e, n }))
  const what = (e: Numbered): string => {
    // which limit was passed, or which list of words applies
    const variant = e.params.limit ?? e.params.field
    const key = [`import.code.${e.code}.${variant}`, `import.code.${e.code}`].find(hasText)
    // the English text of the server says more than ours: it gives examples
    if (lang === 'en' || !key) return e.message
    const values = Object.entries(localized(e.params, units, lang)).map(([name, value]) => [name.replace(/_(mm|kg|pct|price)$/, ''), value])
    return translate(lang, key, Object.fromEntries(values))
  }
  const columns: Column<Numbered>[] = [
    { key: 'row', header: t('import.row'), width: 90, align: 'right', sort: (e) => e.row, cell: (e) => e.row },
    { key: 'column', header: t('import.column'), width: 170, sort: (e) => e.column, cell: (e) => e.column },
    { key: 'value', header: t('import.value'), width: 170, sort: (e) => e.value, cell: (e) => e.value },
    { key: 'what', header: t('import.what'), cell: what },
  ]
  return (
    <>
      <Table label={t('import.errors')} columns={columns} rows={rows} rowKey={(e) => String(e.n)} height={rows.length > 5 ? 200 : undefined} />
      <p className="muted small">{t('import.errorsHint')}</p>
    </>
  )
}

/** The first rows as they will be in the batch, in the units of the batch. */
function Preview({ kind, result, options }: { kind: ImportKind; result: ReadResult; options: ReadOptions }) {
  const { t } = useI18n()
  const f = useFormat()
  const rows = result.rows.slice(0, PREVIEW_ROWS).map((row, n) => ({ n, row: row as unknown as Record<string, unknown> }))
  const names = givenFields(options).filter((name) => kind !== 'actual' || (name !== 'run' && name !== 'order'))
  const columns = names.map((name): Column<(typeof rows)[number]> => {
    const label = fieldLabel(kind, name)
    return {
      key: name,
      header: label ? t(label) : name,
      width: name === 'strips' ? undefined : 118,
      align: /_(mm|kg|pct)$/.test(name) ? 'right' : 'left',
      cell: ({ row }) => previewText(name, row[name], t, f),
    }
  })
  return (
    <div className={css.section}>
      <p className="muted small">{t('import.preview', { width: f.units.width, weight: f.units.weight })}</p>
      <Table label={t('import.firstRows')} columns={columns} rows={rows} rowKey={(r) => String(r.n)} />
    </div>
  )
}

// a size such as 2x1250 fills both columns, and a tolerance can stand for both directions
const SOURCES: Record<string, readonly string[]> = {
  thickness_mm: ['thickness_mm', 'width_mm'],
  width_mm: ['width_mm', 'thickness_mm'],
  over_pct: ['over_pct', 'under_pct'],
}
/** The fields the file says something about. */
const givenFields = ({ mapping }: ReadOptions): string[] =>
  Object.keys(mapping).filter((name) => (SOURCES[name] ?? [name]).some((source) => (mapping[source] ?? null) !== null))

function previewText(name: string, value: unknown, t: Translate, f: Format): string {
  if (Array.isArray(value)) return (value as RunRow['strips']).map((s) => `${s.count} × ${s.order}`).join(' + ')
  if (typeof value === 'boolean') return t(value ? 'data.yes' : 'data.no')
  if (value === null || value === undefined) return name === 'consumed_kg' ? t('data.actual.whole') : ''
  if (name === 'thickness_mm') return f.thickness(Number(value))
  if (name === 'price_per_kg') return f.price(Number(value))
  if (name.endsWith('_mm')) return f.width(Number(value))
  if (name.endsWith('_kg')) return f.weight(Number(value))
  if (name.endsWith('_pct')) return f.percent(Number(value), 1)
  if (name === 'due') return f.date(String(value))
  const key = `${name}.${String(value)}`
  return (name === 'kind' || name === 'priority') && hasText(key) ? t(key as PlainKey) : String(value)
}
