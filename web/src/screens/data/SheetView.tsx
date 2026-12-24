import { useState } from 'react'
import { downloads } from '../../api/client'
import type { Batch, Issue, Settings } from '../../api/types'
import type { SaveResult } from '../../app/batchStore'
import { useSession } from '../../app/session'
import { Button, IconButton } from '../../components/Button'
import { ConfirmDialog, Dialog } from '../../components/Dialog'
import { Checkbox, Input } from '../../components/Field'
import { Icon, type IconName } from '../../components/Icon'
import { Menu } from '../../components/Menu'
import { type NumberKind, unitOf } from '../../components/NumberField'
import { type Column, type RowTone, Table } from '../../components/Table'
import { type Translate, useI18n } from '../../i18n'
import { errorText } from '../../i18n/describe'
import { groupBy } from '../../lib/groupBy'
import { type Format, useFormat } from '../../lib/useFormat'
import { useKept } from '../../lib/useKept'
import { Cell } from './Cell'
import css from './Data.module.css'
import { isEmpty, isUsed, NEW_ROW, type Sheet, SHEET_FIELDS, type SheetField, sortValue, type Value, type Values, valuesOf } from './fields'
import type { Changes } from './history'
import { checkRow, copyId, putRow, removeRows, type RowProblem, skippedIn, skipRows } from './rows'
import { UndoButton } from './UndoButton'

/** A row that cannot be saved as it is: a new one with gaps, or one whose last change does not fit yet. */
export type Draft = {
  key: string
  of: string | null // id of the saved row it belongs to
  values: Values
  refused?: Record<string, string> // what the server said, by field
}

export const NO_DRAFTS: readonly Draft[] = []
export const draftsKey = (batch: string, sheet: Sheet) => `drafts/${batch}/${sheet}`

/** A row of the table: what is saved, or the draft that stands in for it. */
type Shown = {
  key: string
  id: string | null
  values: Values
  draft: Draft | undefined
  problems: Record<string, RowProblem>
  issues: readonly Issue[]
  skipped: boolean
}

let nextKey = 1

/** Gives every row a key that stays when its id is edited, so that the row and the cursor in it stay as well. */
export class RowKeys {
  private readonly byId = new Map<string, string>()
  of(id: string): string {
    let key = this.byId.get(id)
    if (!key) this.byId.set(id, (key = `row-${nextKey++}`))
    return key
  }
  move(from: string | null, to: string, key: string): void {
    if (from !== null) this.byId.delete(from)
    this.byId.set(to, key)
  }
}

/** The coils or the orders as a table to type in. */
export function SheetView({ sheet, batch, changes, keys, goTo, onGoTo, onImport }: {
  sheet: Sheet
  batch: Batch
  changes: Changes
  keys: RowKeys
  goTo: { row: string; column: string } | null
  onGoTo: (key: string) => void
  onImport: () => void
}) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const { limits } = useSession()
  const [drafts, setDrafts] = useKept(draftsKey(batch.id, sheet), NO_DRAFTS)
  const [preview, setPreview] = useState(0)
  const [roomy, setRoomy] = useKept('sheetRoomy', false)
  const [allColumns, setAllColumns] = useKept(`columns/${sheet}`, false)
  const [filter, setFilter] = useState<Filter>({ text: '', onlyProblems: false, keys: null })
  const [deleting, setDeleting] = useState(false)

  const rows = shownRows(batch, sheet, drafts, keys)
  const saved = valuesOf(batch, sheet)
  const full = rows.length >= limits.rows
  const visible = rows.filter((r) => !filter.keys || filter.keys.has(r.key) || r.draft || r.key === goTo?.row)

  const setDraft = (draft: Draft) =>
    setDrafts((old) => (old.some((d) => d.key === draft.key) ? old.map((d) => (d.key === draft.key ? draft : d)) : [...old, draft]))
  const dropDraft = (key: string) => setDrafts((old) => old.filter((d) => d.key !== key))

  const edit = async (row: Shown, field: SheetField, value: Value) => {
    const values = { ...row.values, [field.name]: value }
    const draft = { key: row.key, of: row.id, values }
    if (Object.keys(checkRow(sheet, values, takenIds(rows, row.key))).length > 0) {
      setDraft(draft)
      return
    }
    const id = String(values.id)
    keys.move(row.id, id, row.key)
    dropDraft(row.key)
    const what = row.id === null ? t('data.did.add', { id }) : t('data.did.edit', { id, field: t(field.label) })
    const result = await changes.apply(what, (b) => putRow(b, sheet, row.id, values))
    if (result.ok || result.error.code === 'stale_rev') return
    // nothing typed gets lost: the row stays as it was typed, with the reason
    keys.move(id, row.id ?? '', row.key)
    setDraft({ ...draft, refused: refusedFields(result, errorText(result.error, lang)) })
  }
  const add = (values: Values) => {
    const key = `row-${nextKey++}`
    setDraft({ key, of: null, values })
    onGoTo(key)
  }
  const duplicate = async (row: Shown) => {
    const id = copyId(String(row.values.id), takenIds(rows, null))
    const values = { ...row.values, id }
    if (row.draft) {
      add(values)
      return
    }
    const result = await changes.apply(t('data.did.add', { id }), (b) => putRow(b, sheet, null, values))
    if (result.ok) onGoTo(keys.of(id))
  }
  const remove = (row: Shown) => {
    dropDraft(row.key)
    if (row.id === null) return
    const { id } = row
    void changes.apply(t('data.did.delete', { id }), (b) => removeRows(b, sheet, new Set([id])), { announce: true })
  }
  const removeAll = () => {
    const ids = new Set(saved.map((r) => String(r.id)))
    setDrafts(() => [])
    setDeleting(false)
    const what = t(`data.did.deleteAll.${sheet}`, { count: ids.size })
    void changes.apply(what, (b) => removeRows(b, sheet, ids), { announce: true })
  }
  const plan = (ids: readonly string[], on: boolean) => {
    const [only] = ids
    const what =
      ids.length === 1 && only !== undefined
        ? t(on ? 'data.did.use' : 'data.did.skip', { id: only })
        : t('data.did.useAll', { count: ids.length })
    void changes.apply(what, (b) => skipRows(b, sheet, ids, !on))
  }
  const search = (text: string, onlyProblems: boolean) => {
    const wanted = text.trim().toLowerCase()
    const found = rows.filter((r) => (!onlyProblems || needsAttention(r)) && matches(r, wanted))
    // fixed until the search changes, so that a row does not vanish while somebody corrects it
    setFilter({ text, onlyProblems, keys: wanted || onlyProblems ? new Set(found.map((r) => r.key)) : null })
  }

  const fields = SHEET_FIELDS[sheet]
  const hidden = allColumns ? [] : fields.filter((field) => field.extra && !rows.some((r) => isUsed(field, r.values[field.name])))
  const columns: Column<Shown>[] = [
    {
      key: 'use',
      header: t('data.col.use'),
      hint: t(`data.hint.use.${sheet}`),
      width: 48,
      align: 'center',
      cell: (r) =>
        r.id !== null && (
          <Checkbox hideLabel label={t('data.useRow', { id: r.id })} checked={!r.skipped} onChange={(on) => plan([r.id ?? ''], on)} />
        ),
    },
    ...fields
      .filter((field) => !hidden.includes(field))
      .map((field): Column<Shown> => ({
        key: field.name,
        header: t(field.label),
        unit: unitText(field, f),
        hint: field.hint && t(field.hint),
        width: field.width,
        align: isNumber(field) ? 'right' : 'left',
        control: true,
        sort: (r) => sortValue(field, r.values),
        cell: (r) => (
          <Cell
            field={field}
            value={r.values[field.name] ?? null}
            label={t('data.cell', { field: t(field.label), id: String(r.values.id || t('data.newRow')) })}
            standard={isEmpty(r.values[field.name]) ? standardOf(field, r.values, batch.settings, f) : undefined}
            missing={r.problems[field.name] === 'required'}
            problem={problemOf(r, field, t)}
            onCommit={(value) => void edit(r, field, value)}
          />
        ),
        foot: footOf(field, visible, f),
      })),
    {
      key: 'state',
      header: t('data.col.state'),
      cell: (r) => <RowState row={r} fields={fields} t={t} f={f} />,
    },
    {
      key: 'actions',
      header: '',
      width: 66,
      cell: (r) => {
        const id = String(r.values.id || t('data.newRow'))
        return (
          <span className={css.actions}>
            {r.draft && r.id !== null ? (
              <IconButton small icon="undo" label={t('data.discard', { id })} onClick={() => dropDraft(r.key)} />
            ) : (
              <IconButton small icon="copy" label={t('data.duplicate', { id })} disabled={full} onClick={() => void duplicate(r)} />
            )}
            <IconButton small icon="trash" label={t('data.delete', { id })} onClick={() => remove(r)} />
          </span>
        )
      },
    },
  ]

  const skipped = skippedIn(batch, sheet)
  const attention = rows.filter(needsAttention).length

  return (
    <div className={css.view}>
      <div className={css.tools}>
        <Button icon="upload" look={rows.length === 0 ? 'primary' : 'plain'} onClick={onImport}>
          {t(`data.import.${sheet}`)}
        </Button>
        <Button icon="plus" disabled={full} onClick={() => add(NEW_ROW[sheet])}>
          {t('data.addRow')}
        </Button>
        <UndoButton changes={changes} />
        <span className={css.space} />
        {rows.length > 0 && (
          <>
            <Checkbox
              label={t(sheet === 'coils' ? 'data.onlyCoils' : 'data.onlyOrders', { count: attention })}
              checked={filter.onlyProblems}
              disabled={attention === 0 && !filter.onlyProblems}
              onChange={(on) => search(filter.text, on)}
            />
            <Input
              type="search"
              className={css.search}
              aria-label={t(`data.find.${sheet}`)}
              placeholder={t(`data.find.${sheet}`)}
              value={filter.text}
              onChange={(e) => search(e.target.value, filter.onlyProblems)}
            />
          </>
        )}
        <Menu
          label={t(`data.more.${sheet}`)}
          items={[
            {
              label: t(`data.template.${sheet}`),
              icon: 'download',
              href: downloads.template(sheet, f.units.width, f.units.weight, lang),
              download: true,
            },
            {
              label: t('data.preview'),
              icon: 'layers',
              disabled: visible.length ? undefined : t('table.empty'),
              onSelect: () => setPreview(50),
            },
            {
              label: t(roomy ? 'data.compact' : 'data.roomy'),
              onSelect: () => setRoomy((old) => !old),
            },
            {
              label: t(allColumns ? 'data.fewerColumns' : 'data.allColumns'),
              onSelect: () => setAllColumns((all) => !all),
            },
            {
              label: t(`data.useAll.${sheet}`),
              disabled: skipped.length === 0 ? t('data.nothingSkipped') : undefined,
              onSelect: () => plan(skipped, true),
            },
            {
              label: t(`data.deleteAll.${sheet}`),
              icon: 'trash',
              danger: true,
              disabled: rows.length === 0 ? t('table.empty') : undefined,
              onSelect: () => setDeleting(true),
            },
          ]}
        />
      </div>
      {full && <p className="muted small">{t('data.full', { limit: limits.rows })}</p>}
      <Table
        label={t(`data.view.${sheet}`)}
        columns={columns}
        rows={visible}
        roomy={roomy}
        rowKey={(r) => r.key}
        tone={toneOf}
        goTo={goTo}
        empty={filter.keys ? t('data.nothingFound') : <EmptySheet sheet={sheet} t={t} />}
      />
      <div className={`muted small ${css.below}`}>
        {hidden.length > 0 && (
          <p>
            {t('data.hiddenColumns', { fields: hidden.map((field) => t(field.label)).join(', ') })}{' '}
            <button type="button" className={css.link} onClick={() => setAllColumns(() => true)}>
              {t('data.allColumns')}
            </button>
          </p>
        )}
        {rows.length > 0 && <p>{t('data.keys')}</p>}
      </div>
      <Dialog open={preview > 0} title={t('data.preview')} onClose={() => setPreview(0)}>
        <div className={css.preview}>
          {visible.slice(0, preview).map(({ key, values, skipped: excluded, draft }) => (
            <button type="button" key={key} onClick={() => {
              setPreview(0)
              onGoTo(key)
            }}>
              <strong>{values.id || t('data.newRow')}</strong>
              <span>{values.grade}</span>
              <span>
                {typeof values.width_mm === 'number' ? f.width(values.width_mm) : '—'}
                {' × '}
                {typeof values.thickness_mm === 'number' ? f.thickness(values.thickness_mm) : '—'}
              </span>
              <span>{typeof values.weight_kg === 'number' ? f.weight(values.weight_kg) : '—'}</span>
              <span>{sheet === 'coils' ? values.location : values.customer}</span>
              <span>{excluded && t('data.skipped')}{draft && <Icon name="warning" />}</span>
            </button>
          ))}
        </div>
        {visible.length > preview && <Button onClick={() => setPreview(preview + 50)}>{t('data.loadMore')}</Button>}
      </Dialog>
      <ConfirmDialog
        open={deleting}
        danger
        title={t(`data.deleteAllTitle.${sheet}`, { count: rows.length })}
        confirm={t('do.delete')}
        onClose={() => setDeleting(false)}
        onConfirm={removeAll}
      >
        <p>{t('data.deleteAllBody')}</p>
      </ConfirmDialog>
    </div>
  )
}

type Filter = { text: string; onlyProblems: boolean; keys: ReadonlySet<string> | null }

const needsAttention = (r: Shown) => Boolean(r.draft) || (!r.skipped && r.issues.some((i) => i.level !== 'info'))

const matches = (r: Shown, wanted: string) =>
  !wanted || Object.values(r.values).some((v) => typeof v === 'string' && v.toLowerCase().includes(wanted))

function shownRows(batch: Batch, sheet: Sheet, drafts: readonly Draft[], keys: RowKeys): Shown[] {
  const saved = valuesOf(batch, sheet)
  const scope = sheet === 'coils' ? 'coil' : 'order'
  const issues = groupBy(batch.issues.filter((i) => i.scope === scope), (i) => i.id)
  const skipped = new Set(skippedIn(batch, sheet))
  const byId = new Map(drafts.map((d) => [d.of, d]))
  const rows = saved.map((values): Shown => {
    const id = String(values.id)
    const draft = byId.get(id)
    return {
      key: draft?.key ?? keys.of(id),
      id,
      values: draft?.values ?? values,
      draft,
      problems: {},
      issues: issues.get(id) ?? [],
      skipped: skipped.has(id),
    }
  })
  const there = new Set(rows.map((r) => r.id))
  for (const draft of drafts) {
    if (draft.of !== null && there.has(draft.of)) continue // a saved row, or it was one until somebody else deleted it
    rows.push({ key: draft.key, id: null, values: draft.values, draft, problems: {}, issues: [], skipped: false })
  }
  for (const row of rows) if (row.draft) row.problems = checkRow(sheet, row.values, takenIds(rows, row.key))
  return rows
}

/** Ids of all other rows, saved or not. */
const takenIds = (rows: readonly Shown[], except: string | null): Set<string> =>
  new Set(rows.filter((r) => r.key !== except && r.values.id).map((r) => String(r.values.id)))

function refusedFields(result: SaveResult & { ok: false }, reason: string): Record<string, string> {
  const fields = result.error.fields.map(({ path, message }) => [path.split('.').at(-1) ?? '', message] as const)
  const named = fields.filter(([name]) => !/^\d*$/.test(name))
  return named.length > 0 ? Object.fromEntries(named) : { id: fields[0]?.[1] ?? reason }
}

function problemOf(row: Shown, field: SheetField, t: Translate): string | undefined {
  const problem = row.problems[field.name]
  // a gap in a row that is still being filled in is no mistake yet
  if (problem && problem !== 'required') return t(`data.check.${problem}`)
  return row.draft?.refused?.[field.name]
}

const isNumber = (field: SheetField) => !['id', 'text', 'date', 'choice'].includes(field.kind)

function unitText(field: SheetField, f: Format): string | undefined {
  return isNumber(field) ? unitOf(field.kind as NumberKind, f) : undefined
}

/** What the rules of the batch say for a cell that is left empty. */
function standardOf(field: SheetField, values: Values, settings: Settings, f: Format): string | undefined {
  const bare = { unit: false }
  const small = Number(values.weight_kg) < settings.small_order_kg
  switch (field.name) {
    case 'price_per_kg':
      return f.price(settings.price_per_kg, bare)
    case 'under_pct':
      return f.number(small ? settings.small_under_pct : settings.under_pct)
    case 'over_pct':
      return f.number(small ? settings.small_over_pct : settings.over_pct)
    case 'edge_trim_mm': {
      const thickness = Number(values.thickness_mm)
      const band = settings.bands.find((b) => b.max_thickness_mm === null || thickness <= b.max_thickness_mm)
      return band && f.width(band.edge_trim_mm, bare)
    }
    default:
      return undefined
  }
}

function footOf(field: SheetField, rows: readonly Shown[], f: Format): string | undefined {
  if (field.name === 'id') return f.number(rows.length)
  if (field.name !== 'weight_kg') return undefined
  return f.weight(rows.reduce((sum, r) => sum + Number(r.values.weight_kg ?? 0), 0), { unit: false })
}

function toneOf(row: Shown): RowTone | undefined {
  if (row.draft) return 'warning'
  if (row.skipped) return 'quiet'
  if (row.issues.some((i) => i.level === 'error')) return 'problem'
  return row.issues.some((i) => i.level === 'warning') ? 'warning' : undefined
}

/** Whether the row takes part in the plan and if not, why. */
function RowState({ row, fields, t, f }: { row: Shown; fields: readonly SheetField[]; t: Translate; f: Format }) {
  if (row.draft) {
    const reasons = fields.map((field) => problemOf(row, field, t)).filter(Boolean)
    const gaps = fields.filter((field) => row.problems[field.name] === 'required').map((field) => t(field.label))
    const text = reasons.length > 0 ? t('data.notSaved', { reason: reasons.join(' ') }) : t('data.gaps', { fields: gaps.join(', ') })
    return <State icon="pencil" tone="warning" text={text} />
  }
  if (row.skipped) return <span className="muted">{t('data.skipped')}</span>
  const [worst] = row.issues.toSorted((a, b) => LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level))
  if (!worst) return null
  const { icon, tone } = STATE[worst.level]
  return <State icon={icon} tone={tone} text={row.issues.map(f.issue).join(' ')} />
}

const LEVELS: readonly Issue['level'][] = ['error', 'warning', 'info']
const STATE = {
  error: { icon: 'problem', tone: 'problem' },
  warning: { icon: 'warning', tone: 'warning' },
  info: { icon: 'info', tone: 'quiet' },
} as const

function State({ icon, tone, text }: { icon: IconName; tone: 'problem' | 'warning' | 'quiet'; text: string }) {
  return (
    <span className={`${css.state} ${css[tone]}`} title={text}>
      <Icon name={icon} size={14} />
      <span>{text}</span>
    </span>
  )
}

function EmptySheet({ sheet, t }: { sheet: Sheet; t: Translate }) {
  return (
    <div className={css.emptySheet}>
      <strong>{t(`data.empty.${sheet}`)}</strong>
      <span>{t('data.emptyHow')}</span>
    </div>
  )
}
