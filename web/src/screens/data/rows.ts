import type { Batch, BatchPatch, CoilRow, Constraints, ImportKind, OrderRow, RunRow } from '../../api/types'
import { isEmpty, type Sheet, SHEET_FIELDS, type Values, valuesOf } from './fields'

/** Changes to the lists of a batch, as patches for `save`. All of them keep the exclusions in step with the rows. */

export type RowProblem = 'required' | 'duplicate' | 'stripLimits'

/** What keeps a row from being saved, by field. */
export function checkRow(sheet: Sheet, row: Values, taken: ReadonlySet<string>): Record<string, RowProblem> {
  const found: Record<string, RowProblem> = {}
  for (const field of SHEET_FIELDS[sheet]) if (field.required && isEmpty(row[field.name])) found[field.name] = 'required'
  if (taken.has(String(row.id))) found.id = 'duplicate'
  if (row.min_strip_kg && row.max_strip_kg && row.min_strip_kg > row.max_strip_kg) found.max_strip_kg = 'stripLimits'
  return found
}

/** An id for a copy: SO-7300 becomes SO-7300-2, or the next number that is free. */
export function copyId(id: string, taken: ReadonlySet<string>): string {
  for (let n = 2; ; n++) if (!taken.has(`${id}-${n}`)) return `${id}-${n}`
}

const rowsPatch = (sheet: Sheet, rows: readonly Values[]): BatchPatch =>
  sheet === 'coils' ? { coils: rows as unknown as CoilRow[] } : { orders: rows as unknown as OrderRow[] }

/** Stores a complete row: in place of the row that had the id `before`, or at the end when `before` is null. */
export function putRow(batch: Batch, sheet: Sheet, before: string | null, row: Values): BatchPatch {
  const rows = valuesOf(batch, sheet)
  if (before === null) return rowsPatch(sheet, [...rows, row])
  const patch = rowsPatch(sheet, rows.map((r) => (r.id === before ? row : r)))
  return row.id === before ? patch : { ...patch, ...renamed(batch, sheet, before, String(row.id)) }
}

function renamed(batch: Batch, sheet: Sheet, from: string, to: string): BatchPatch {
  const swap = (id: string) => (id === from ? to : id)
  const { forbidden, skip_coils, skip_orders } = batch.constraints
  const constraints: Constraints =
    sheet === 'coils'
      ? { forbidden: forbidden.map((f) => ({ ...f, coil: swap(f.coil) })), skip_coils: skip_coils.map(swap), skip_orders }
      : { forbidden: forbidden.map((f) => ({ ...f, order: swap(f.order) })), skip_coils, skip_orders: skip_orders.map(swap) }
  const actual = batch.actual.map((run): RunRow =>
    sheet === 'coils'
      ? { ...run, coil: swap(run.coil) }
      : { ...run, strips: run.strips.map((s) => ({ ...s, order: swap(s.order) })) },
  )
  return { ...changedOnly(batch, { constraints, actual }) }
}

export function removeRows(batch: Batch, sheet: Sheet, ids: ReadonlySet<string>): BatchPatch {
  return withRows(batch, sheet, valuesOf(batch, sheet).filter((r) => !ids.has(String(r.id))))
}

/** New rows, and the exclusions without those whose coil or order is gone. */
function withRows(batch: Batch, sheet: Sheet, rows: readonly Values[]): BatchPatch {
  const patch = rowsPatch(sheet, rows)
  const coils = new Set((patch.coils ?? batch.coils).map((c) => c.id))
  const orders = new Set((patch.orders ?? batch.orders).map((o) => o.id))
  const { forbidden, skip_coils, skip_orders } = batch.constraints
  const constraints: Constraints = {
    forbidden: forbidden.filter((f) => coils.has(f.coil) && orders.has(f.order)),
    skip_coils: skip_coils.filter((id) => coils.has(id)),
    skip_orders: skip_orders.filter((id) => orders.has(id)),
  }
  return { ...patch, ...changedOnly(batch, { constraints }) }
}

/** Leaves out what stays the same, so that it cannot collide with a change somebody else makes to it. */
function changedOnly(batch: Batch, patch: BatchPatch): BatchPatch {
  const entries = Object.entries(patch) as [keyof BatchPatch, unknown][]
  return Object.fromEntries(entries.filter(([field, value]) => JSON.stringify(batch[field]) !== JSON.stringify(value)))
}

export type ImportMode = 'replace' | 'append'
/** Which row stays when an id is in the file and in the table. */
export type Twins = 'file' | 'table'

/** `given` are the fields the file has a column for; the others keep what the table says about a row that is in both. */
export function importRows(
  batch: Batch,
  { kind, rows, given, mode, twins }: {
    kind: ImportKind
    rows: readonly (CoilRow | OrderRow | RunRow)[]
    given: readonly string[]
    mode: ImportMode
    twins: Twins
  },
): BatchPatch {
  if (kind === 'actual') {
    const runs = rows as readonly RunRow[]
    return { actual: mode === 'replace' ? [...runs] : [...batch.actual, ...runs] }
  }
  const fresh = rows as readonly Values[]
  if (mode === 'replace') return withRows(batch, kind, fresh)
  const old = valuesOf(batch, kind)
  const incoming = new Map(fresh.map((r) => [r.id, r]))
  const known = new Set(old.map((r) => r.id))
  const merged = (row: Values): Values => {
    const twin = incoming.get(row.id)
    return twin ? { ...row, ...Object.fromEntries(given.map((name) => [name, twin[name] ?? null])) } : row
  }
  return rowsPatch(kind, [
    ...(twins === 'file' ? old.map(merged) : old),
    ...fresh.filter((r) => !known.has(r.id)),
  ])
}

const LIST = { coils: 'skip_coils', orders: 'skip_orders' } as const

/** Leaves coils or orders out of the plan without deleting them, or takes them in again. */
export function skipRows(batch: Batch, sheet: Sheet, ids: readonly string[], skip: boolean): BatchPatch {
  const list = LIST[sheet]
  const others = batch.constraints[list].filter((id) => !ids.includes(id))
  return { constraints: { ...batch.constraints, [list]: skip ? [...others, ...ids] : others } }
}

export const skippedIn = (batch: Batch, sheet: Sheet): readonly string[] => batch.constraints[LIST[sheet]]

export function forbidPair(batch: Batch, coil: string, order: string, forbid: boolean): BatchPatch {
  const others = batch.constraints.forbidden.filter((f) => f.coil !== coil || f.order !== order)
  return { constraints: { ...batch.constraints, forbidden: forbid ? [...others, { coil, order }] : others } }
}

/** Coils and orders that a plan names and the batch does not have. */
export function unknownIds(batch: Batch, runs: readonly RunRow[]): string[] {
  const coils = new Set(batch.coils.map((c) => c.id))
  const orders = new Set(batch.orders.map((o) => o.id))
  const named = runs.flatMap((run) => [
    ...(coils.has(run.coil) ? [] : [run.coil]),
    ...run.strips.map((s) => s.order).filter((id) => !orders.has(id)),
  ])
  return [...new Set(named)]
}
