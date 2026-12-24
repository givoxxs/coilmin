import type { Translate } from '../../i18n'
import { parseDate } from '../../lib/parseDate'
import { fold } from '../../lib/searchText'
import type { Format } from '../../lib/useFormat'
import { isEmpty, type SheetField, type Value, type Values } from './fields'

/**
 * Finds rows by what their cells show, and by the plain value behind it: 17/12/2026 and 2026-12-17, 15.000 and 15000,
 * "Phải giao" and must. The texts of a row are made when it is first looked at and kept until it changes, as there may be
 * thousands. What the rules say for an empty cell is no content of it.
 */
export function rowFinder(f: Format, t: Translate) {
  const known = new WeakMap<Values, Record<string, string>>()
  const days = new Map<string, string>() // writing a date takes a tenth of a millisecond, and many rows share one
  const date = (iso: string): string => {
    const text = days.get(iso) ?? f.date(iso)
    days.set(iso, text)
    return text
  }
  const writer = { ...f, date }
  const textOf = (values: Values, field: SheetField): string => {
    let texts = known.get(values)
    if (!texts) known.set(values, (texts = {}))
    return (texts[field.name] ??= fold(writings(field, values[field.name], writer, t).join('\n')))
  }
  return (typed: string, fields: readonly SheetField[]): ((values: Values) => boolean) => {
    const wanted = fold(typed.trim())
    const day = parseDate(typed, f.lang) // 17.12.26 as well
    return (values) =>
      !wanted || fields.some((field) => {
        const text = textOf(values, field)
        return text.includes(wanted) || (day !== null && text.includes(day))
      })
  }
}

/** The ways to write the content of a cell, first the one it shows. */
function writings(field: SheetField, value: Value | undefined, f: Format, t: Translate): string[] {
  if (value === undefined || isEmpty(value)) return []
  const { kind } = field
  const raw = String(value)
  const choice = field.choices?.find((c) => c.value === value)
  if (choice) return [t(choice.label), raw]
  if (kind === 'date') {
    const [year, month, day] = raw.split('-').map(Number)
    return [f.date(raw), raw, f.lang === 'vi' ? `${day}/${month}/${year}` : `${month}/${day}/${year}`]
  }
  if (typeof value !== 'number') return [raw]
  const shown =
    kind === 'width' || kind === 'thickness' || kind === 'weight' || kind === 'price' ? f[kind](value, { unit: false }) : f.number(value, 4)
  const [thousands, point, other] = f.lang === 'vi' ? (['.', ',', '.'] as const) : ([',', '.', ','] as const)
  const plain = shown.replaceAll(thousands, '')
  return [shown, plain, plain.replace(point, other), raw]
}
