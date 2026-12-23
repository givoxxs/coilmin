import type { Lang } from '../api/types'

const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

/**
 * A day the way people write it: 2026-12-31, 31.12.2026, 31/12/26, Dec 31, 2026 and 31 thg 12, 2026. Where day and month
 * could be either way round, the language decides (English month first). null when it is not a day between 2000 and 2100.
 */
export function parseDate(text: string, lang: Lang): string | null {
  const s = text.trim().toLowerCase()
  const numbers = /^(\d{1,4})\s*([-/. ])\s*(\d{1,2})\s*[-/. ]\s*(\d{1,4})\.?$/.exec(s)
  if (numbers) {
    const [a, b, c] = [Number(numbers[1]), Number(numbers[3]), Number(numbers[4])]
    if (a > 31) return day(a, b, c)
    const monthFirst = b > 12 || (a <= 12 && lang === 'en' && numbers[2] !== '.')
    return monthFirst ? day(c, a, b) : day(c, b, a)
  }
  const vietnamese = /^(\d{1,2})\s*(?:thg|tháng)\s*(\d{1,2})(?:,|\s*năm)?\s*(\d{4})$/.exec(s)
  if (vietnamese) return day(Number(vietnamese[3]), Number(vietnamese[2]), Number(vietnamese[1]))
  const named = /^(?:(\d{1,2})\.?\s+)?([a-z]{3,9})\.?,?\s+(?:(\d{1,2}),?\s+)?(\d{4}|\d{2})$/.exec(s)
  const month = named ? MONTHS.indexOf((named[2] ?? '').slice(0, 3)) + 1 : 0
  const date = named?.[1] ?? named?.[3]
  return named && month && date && !(named[1] && named[3]) ? day(Number(named[4]), month, Number(date)) : null
}

function day(year: number, month: number, date: number): string | null {
  const full = year < 100 ? 2000 + year : year
  const found = new Date(Date.UTC(full, month - 1, date))
  const real = found.getUTCMonth() === month - 1 && found.getUTCDate() === date
  return real && full >= 2000 && full <= 2100 ? found.toISOString().slice(0, 10) : null
}
