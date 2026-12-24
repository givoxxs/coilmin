import type { Batch, CoilRow, ImportKind, OrderRow } from '../../api/types'
import type { NumberKind } from '../../components/NumberField'
import type { PlainKey } from '../../i18n'
import type { SortValue } from '../../lib/tableOrder'

export type Sheet = 'coils' | 'orders'

/** A coil or an order while it is being typed: any field can still be missing (null, or '' for a text). */
export type Values = Record<string, string | number | null>
export type Value = Values[string]

export type SheetField = {
  name: string
  label: PlainKey
  hint?: PlainKey
  kind: 'id' | 'text' | 'date' | 'choice' | NumberKind
  /** Pixels: enough for the longest word of the heading and for usual values, so that a sheet fits on a laptop. */
  width: number
  required?: boolean
  /** Shown only when a row uses it or when the user asks for all columns. */
  extra?: boolean
  /** What nearly every row says; it does not count as using the column. */
  usual?: string
  // limits of engine/coilmin/domain.py
  above?: number
  min?: number
  max?: number
  length?: number
  choices?: readonly { value: string; label: PlainKey }[]
}

const ID = { kind: 'id', required: true, length: 80 } as const
const SIZE = { required: true, above: 0 } as const
const PERCENT = { kind: 'percent', min: 0, max: 100, width: 78, extra: true } as const
const FINISH = { name: 'finish', label: 'data.col.finish', kind: 'text', width: 84, length: 200 } as const

const COIL_FIELDS: readonly SheetField[] = [
  { name: 'id', label: 'data.col.coil', width: 104, ...ID },
  { name: 'grade', label: 'data.col.grade', kind: 'text', width: 96, required: true, length: 80 },
  { name: 'thickness_mm', label: 'data.col.thickness_mm', kind: 'thickness', width: 84, max: 100, ...SIZE },
  { name: 'width_mm', label: 'data.col.width_mm', kind: 'width', width: 84, max: 5000, ...SIZE },
  { name: 'weight_kg', label: 'data.col.weight_kg', kind: 'weight', width: 88, max: 1_000_000, ...SIZE },
  { name: 'price_per_kg', label: 'data.col.price_per_kg', hint: 'data.hint.price_per_kg', kind: 'price', width: 96, above: 0, max: 1e9 },
  { name: 'edge_trim_mm', label: 'data.col.edge_trim_mm', hint: 'data.hint.edge_trim_mm', kind: 'width', width: 98, min: 0, max: 200, extra: true },
  { ...FINISH, hint: 'data.hint.finish' },
  { name: 'location', label: 'data.col.location', kind: 'text', width: 84, length: 200 },
]

const ORDER_FIELDS: readonly SheetField[] = [
  { name: 'id', label: 'data.col.order', width: 104, ...ID },
  { name: 'customer', label: 'data.col.customer', kind: 'text', width: 120, length: 200 },
  { name: 'grade', label: 'data.col.grade', kind: 'text', width: 96, required: true, length: 80 },
  { name: 'thickness_mm', label: 'data.col.thickness_mm', kind: 'thickness', width: 82, max: 100, ...SIZE },
  { name: 'width_mm', label: 'data.col.strip_mm', kind: 'width', width: 84, max: 5000, ...SIZE },
  { name: 'weight_kg', label: 'data.col.ordered_kg', kind: 'weight', width: 84, max: 1_000_000, ...SIZE },
  { name: 'under_pct', label: 'data.col.under_pct', hint: 'data.hint.under_pct', ...PERCENT },
  { name: 'over_pct', label: 'data.col.over_pct', hint: 'data.hint.over_pct', ...PERCENT },
  { name: 'min_strip_kg', label: 'data.col.min_strip_kg', hint: 'data.hint.min_strip_kg', kind: 'weight', width: 100, above: 0, max: 1_000_000, extra: true },
  { name: 'max_strip_kg', label: 'data.col.max_strip_kg', hint: 'data.hint.max_strip_kg', kind: 'weight', width: 100, above: 0, max: 1_000_000, extra: true },
  { ...FINISH, hint: 'data.hint.finish', extra: true },
  { name: 'due', label: 'data.col.due', kind: 'date', width: 100 },
  {
    name: 'priority', label: 'data.col.priority', hint: 'data.hint.priority', kind: 'choice', width: 106,
    choices: [
      { value: 'must', label: 'priority.must' },
      { value: 'normal', label: 'priority.normal' },
      { value: 'low', label: 'priority.low' },
    ],
  },
  {
    name: 'kind', label: 'data.col.kind', hint: 'data.hint.kind', kind: 'choice', width: 122, extra: true, usual: 'order',
    choices: [
      { value: 'order', label: 'data.kindOrder' },
      { value: 'stock', label: 'kind.stock' },
    ],
  },
]

export const SHEET_FIELDS: Record<Sheet, readonly SheetField[]> = { coils: COIL_FIELDS, orders: ORDER_FIELDS }

const ACTUAL_LABELS: Record<string, PlainKey> = {
  run: 'data.col.run',
  coil: 'data.col.coil',
  order: 'data.col.order',
  strips: 'data.col.strips',
  consumed_kg: 'data.col.consumed_kg',
  keep_remnant: 'data.col.keep_remnant',
}

/** What the import calls a field of the contract. */
export function fieldLabel(kind: ImportKind, name: string): PlainKey | undefined {
  return kind === 'actual' ? ACTUAL_LABELS[name] : SHEET_FIELDS[kind].find((f) => f.name === name)?.label
}

const NEW_COIL: Values = {
  id: '', grade: '', thickness_mm: null, width_mm: null, weight_kg: null, price_per_kg: null, edge_trim_mm: null, finish: '',
  location: '',
}
const NEW_ORDER: Values = {
  id: '', customer: '', grade: '', thickness_mm: null, width_mm: null, weight_kg: null, under_pct: null, over_pct: null,
  min_strip_kg: null, max_strip_kg: null, finish: '', due: null, kind: 'order', priority: 'normal',
}
export const NEW_ROW: Record<Sheet, Values> = { coils: NEW_COIL, orders: NEW_ORDER }

export const valuesOf = (batch: Batch, sheet: Sheet): readonly Values[] => batch[sheet] as readonly (CoilRow | OrderRow)[]

/** Whether a row says something in this column that is worth a look. */
export const isUsed = (field: SheetField, value: Value | undefined): boolean => !isEmpty(value) && value !== field.usual

export const isEmpty = (value: Value | undefined): boolean => value === null || value === undefined || value === ''

/** Choices sort in their own order (must ship first), everything else by its value. */
export function sortValue(field: SheetField, values: Values): SortValue {
  const value = values[field.name]
  return field.choices ? field.choices.findIndex((c) => c.value === value) : value
}
