import type { Lang } from '../api/types'
import { LOCALE } from './units'

export type SortValue = string | number | null | undefined
export type Sort = { column: string; down: boolean } | null

const missing = (v: SortValue) => v === null || v === undefined || v === ''

/** Names with numbers in them sort as people expect (C-9 before C-10); rows without a value always come last. */
export function compareBy<Row>(value: (row: Row) => SortValue, down: boolean, lang: Lang): (a: Row, b: Row) => number {
  const { compare } = new Intl.Collator(LOCALE[lang], { numeric: true, sensitivity: 'base' })
  return (rowA, rowB) => {
    const [a, b] = [value(rowA), value(rowB)]
    if (missing(a) || missing(b)) return Number(missing(a)) - Number(missing(b))
    const order = typeof a === 'number' && typeof b === 'number' ? a - b : compare(String(a), String(b))
    return down ? -order : order
  }
}

/**
 * The order of rows after an edit, given the order before it. Changing a value does not make its row jump away from under
 * the cursor, a new row comes last, and a renamed one stays in place. null: too much has changed, sort again.
 */
export function keepOrder(before: readonly string[], keys: readonly string[]): string[] | null {
  const now = new Set(keys)
  const known = new Set(before)
  const added = keys.filter((key) => !known.has(key))
  if (added.length > 1) return null
  const gone = before.filter((key) => !now.has(key))
  const [fresh] = added
  if (fresh !== undefined && gone.length === 1) return before.map((key) => (now.has(key) ? key : fresh))
  return [...before.filter((key) => now.has(key)), ...added]
}

/** Which rows to draw: those in view plus a few around them, and always the one that has the focus. */
export function visibleRows(
  { count, rowHeight, top, height, keep }: { count: number; rowHeight: number; top: number; height: number; keep: number },
): number[] {
  const around = 8
  const first = Math.max(0, Math.floor(top / rowHeight) - around)
  const last = Math.min(count - 1, Math.ceil((top + height) / rowHeight) + around)
  const rows = Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => first + i)
  if (keep >= 0 && keep < first) return [keep, ...rows]
  if (keep > last && keep < count) return [...rows, keep]
  return rows
}
