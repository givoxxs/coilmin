import type { Lang } from '../api/types'
import { toKg, toMm, toPricePerKg, type Units } from './units'

/** What a typed text means. `value: null` is an empty field, which is not a mistake by itself. */
export type Parsed = { ok: true; value: number | null } | { ok: false }

const BAD: Parsed = { ok: false }
const SPACES = /[\s\u00a0\u2009\u202f]+/g

/**
 * Reads a number the way people write it in Excel, mails and on paper: 1,234.5 and 1.234,5 and 1 234,5 and 5 1/4.
 * Only "1,234" and "1.234" are truly ambiguous; there the language decides (English 1234 and 1.234, Vietnamese the reverse).
 */
export function parseNumber(text: string, lang: Lang): Parsed {
  let s = text.trim().replace(SPACES, ' ').replace(/[\u2212\u2013]/g, '-').replace(/['\u2019]/g, '')
  if (!s) return { ok: true, value: null }
  let sign = 1
  if (/^[+-]/.test(s)) {
    if (s[0] === '-') sign = -1
    s = s.slice(1).trim()
  }
  const value = parseFraction(s, lang) ?? parseScientific(s) ?? parsePlain(s, lang)
  return value === null ? BAD : { ok: true, value: sign * value }
}

/** 1/4, 5 1/4, 5-1/4 */
function parseFraction(s: string, lang: Lang): number | null {
  const m = /^(?:(.+?)[ -] ?)?(\d+) ?\/ ?(\d+)$/.exec(s)
  if (!m) return null
  const whole = m[1] === undefined ? 0 : parsePlain(m[1], lang)
  const under = Number(m[3])
  return whole === null || under === 0 ? null : whole + Number(m[2]) / under
}

/** 1.5E+04, as Excel shows long numbers in narrow columns */
function parseScientific(s: string): number | null {
  return /^\d+([.,]\d+)?e[+-]?\d+$/i.test(s) ? Number(s.replace(',', '.')) : null
}

/** Digits in groups of three with this mark between them */
const GROUPED = { ',': /^[1-9]\d{0,2}(,\d{3})+$/, '.': /^[1-9]\d{0,2}(\.\d{3})+$/ }

function parsePlain(s: string, lang: Lang): number | null {
  if (/^\d{1,3}( \d{3})+([.,]\d*)?$/.test(s)) s = s.replaceAll(' ', '')
  if (!/^(\d[\d.,]*|[.,]\d+)$/.test(s)) return null

  const separators = s.replace(/\d/g, '')
  if (!separators) return Number(s)
  const last = separators.at(-1) as '.' | ','

  if (new Set(separators).size === 2) {
    // both marks: the last one is the decimal mark and may appear once
    const [whole, rest] = [s.slice(0, s.lastIndexOf(last)), s.slice(s.lastIndexOf(last) + 1)]
    const other = last === '.' ? ',' : '.'
    return GROUPED[other].test(whole) ? Number(`${whole.replaceAll(other, '')}.${rest}`) : null
  }
  if (separators.length > 1) return GROUPED[last].test(s) ? Number(s.replaceAll(last, '')) : null
  const thousands = lang === 'en' ? ',' : '.'
  if (last === thousands && GROUPED[last].test(s)) return Number(s.replace(last, ''))
  return Number(s.replace(last, '.'))
}

/** Splits "5 1/4 in" into the number and the unit somebody typed after it. */
function splitUnit(text: string): [string, string] {
  const m = /^(.*?)\s*(mm|in|inch|inches|["\u201d\u2033]|kg|kgs|t|to|tons?|tonnes?|lbs?|%)?\s*$/i.exec(text)
  return m ? [m[1] ?? '', (m[2] ?? '').toLowerCase()] : [text, '']
}

function convert(text: string, lang: Lang, turn: (value: number, unit: string) => number | null): Parsed {
  const [number, unit] = splitUnit(text)
  const parsed = parseNumber(number, lang)
  if (!parsed.ok) return BAD
  if (parsed.value === null) return unit ? BAD : parsed
  const value = turn(parsed.value, unit)
  return value === null ? BAD : { ok: true, value }
}

/** Width or thickness to mm. Without a unit the number is in the user's unit; "60 in" is understood in a mm field too. */
export function parseWidth(text: string, units: Units, lang: Lang): Parsed {
  return convert(text, lang, (value, unit) => {
    if (!unit) return toMm(value, units.width)
    if (unit === 'mm') return value
    return /^(in|["\u201d\u2033])/.test(unit) ? toMm(value, 'in') : null
  })
}

/** Weight to kg. A bare "ton" is a metric tonne unless the user works in pounds, where it could be either and is refused. */
export function parseWeight(text: string, units: Units, lang: Lang): Parsed {
  return convert(text, lang, (value, unit) => {
    if (!unit) return toKg(value, units.weight)
    if (unit.startsWith('kg')) return value
    if (unit.startsWith('lb')) return toKg(value, 'lb')
    if (unit === 't' || unit.startsWith('tonne')) return toKg(value, 't')
    return unit.startsWith('to') && units.weight !== 'lb' ? toKg(value, 't') : null
  })
}

/** A price per the user's weight unit to a price per kg. */
export function parsePrice(text: string, units: Units, lang: Lang): Parsed {
  const parsed = parseMoney(text, units, lang)
  return parsed.ok && parsed.value !== null ? { ok: true, value: toPricePerKg(parsed.value, units.weight) } : parsed
}

/** Plain money; a currency code or sign around it is ignored. */
export function parseMoney(text: string, units: Pick<Units, 'currency'>, lang: Lang): Parsed {
  const bare = text.replace(new RegExp(`${units.currency}|[$€£¥₫đ]`, 'gi'), '')
  return bare.trim() || !text.trim() ? parseNumber(bare, lang) : BAD
}

export function parsePercent(text: string, lang: Lang): Parsed {
  return convert(text, lang, (value, unit) => (unit === '' || unit === '%' ? value : null))
}
