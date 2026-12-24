import type { Lang, WeightUnit } from '../api/types'
import { kgTo, LOCALE, mmTo, pricePer, toKg, type Units } from './units'

const cache = new Map<string, Intl.NumberFormat>()

function numberFormat(lang: Lang, options: Intl.NumberFormatOptions): Intl.NumberFormat {
  const key = lang + JSON.stringify(options)
  let format = cache.get(key)
  if (!format) cache.set(key, (format = new Intl.NumberFormat(LOCALE[lang], options)))
  return format
}

/** Shown where there is no value. */
export const NO_VALUE = '–'

export function formatNumber(value: number, lang: Lang, most = 3, least = 0): string {
  if (!Number.isFinite(value)) return NO_VALUE
  // -0.2 rounded to whole numbers would read "-0"
  const shown = Number(value.toFixed(most)) === 0 ? 0 : value
  return numberFormat(lang, { maximumFractionDigits: most, minimumFractionDigits: least }).format(shown)
}

/** True when nothing is lost by showing this many digits. */
function exactAt(value: number, digits: number): boolean {
  const scaled = value * 10 ** digits
  return Math.abs(scaled - Math.round(scaled)) < 1e-4
}

type Show = { unit?: boolean }

function withUnit(text: string, unit: string, { unit: show = true }: Show): string {
  return show && text !== NO_VALUE ? `${text}\u00a0${unit}` : text
}

export function formatWidth(mm: number, units: Units, lang: Lang, show: Show = {}): string {
  const value = mmTo(mm, units.width)
  // 5 1/16 in is written 5.0625; a converted 149 mm needs no fourth digit
  const digits = units.width === 'mm' ? 2 : exactAt(value, 4) ? 4 : 3
  return withUnit(formatNumber(value, lang, digits), units.width, show)
}

export function formatThickness(mm: number, units: Units, lang: Lang, show: Show = {}): string {
  const value = mmTo(mm, units.width)
  const text = units.width === 'mm' ? formatNumber(value, lang, 3, 2) : formatNumber(value, lang, 4, 3)
  return withUnit(text, units.width, show)
}

const weightDigits = (value: number, unit: WeightUnit): number => (unit === 't' ? 3 : Math.abs(value) < 100 ? 1 : 0)

export function formatWeight(kg: number, units: Units, lang: Lang, show: Show = {}): string {
  const value = kgTo(kg, units.weight)
  const text = formatNumber(value, lang, weightDigits(value, units.weight), units.weight === 't' ? 2 : 0)
  return withUnit(text, units.weight, show)
}

/** A weight (in kg) the way it is written in this unit. */
export function weightAsWritten(kg: number, unit: WeightUnit): number {
  const value = kgTo(kg, unit)
  return toKg(Number(value.toFixed(weightDigits(value, unit))), unit)
}

/** Digits a currency normally has: 2 for USD, 0 for VND. */
export function currencyDigits(currency: string): number {
  return numberFormat('en', { style: 'currency', currency }).resolvedOptions().maximumFractionDigits ?? 2
}

/** Whether a file that says "VND" or only "$" can mean this currency. */
export function sameCurrency(named: string, currency: string): boolean {
  if (named !== '$') return named === currency
  return numberFormat('en', { style: 'currency', currency, currencyDisplay: 'narrowSymbol' }).format(0).includes('$')
}

/** Whole numbers from 1000 up, cents below. Pass `digits` in a column where all figures should have the same number of them. */
export function formatMoney(value: number, units: Pick<Units, 'currency'>, lang: Lang, digits?: number): string {
  if (!Number.isFinite(value)) return NO_VALUE
  const most = digits ?? (Math.abs(value) >= 999.995 ? 0 : currencyDigits(units.currency))
  const shown = Number(value.toFixed(most)) === 0 ? 0 : value
  return numberFormat(lang, {
    style: 'currency',
    currency: units.currency,
    maximumFractionDigits: most,
    minimumFractionDigits: most,
  }).format(shown)
}

/** Digits that keep a price per kg, t or lb useful: 0.9280, 928.00, 25,000. */
function priceDigits(value: number): number {
  const size = Math.abs(value)
  return size >= 10_000 ? 0 : size >= 10 ? 2 : 4
}

export function formatPrice(perKg: number, units: Units, lang: Lang, show: Show = {}): string {
  const value = pricePer(perKg, units.weight)
  const least = Math.min(priceDigits(value), 2)
  return withUnit(formatNumber(value, lang, priceDigits(value), least), priceUnit(units), show)
}

export function priceUnit(units: Units): string {
  return `${units.currency}/${units.weight}`
}

/** `value` is in percent: 2.57 becomes "2.57%". */
export function formatPercent(value: number | null, lang: Lang, digits = 2): string {
  const text = formatNumber(value ?? Number.NaN, lang, digits, digits)
  return text === NO_VALUE ? text : `${text}%`
}

/** "2026-12-23" is that day everywhere, a timestamp is shown in the user's own time zone. */
export function formatDate(iso: string, lang: Lang): string {
  const dayOnly = iso.length === 10
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const [day, month] = lang === 'vi' ? (['2-digit', '2-digit'] as const) : (['numeric', 'short'] as const) // 24/12/2026
  return date.toLocaleDateString(LOCALE[lang], {
    day,
    month,
    year: 'numeric',
    timeZone: dayOnly ? 'UTC' : undefined,
  })
}

export function formatDateTime(iso: string, lang: Lang): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const time = date.toLocaleTimeString(LOCALE[lang], { hour: '2-digit', minute: '2-digit' })
  return `${formatDate(iso.length === 10 ? `${iso}T00:00` : iso, lang)}${lang === 'vi' ? '' : ','} ${time}`
}

export function formatDuration(seconds: number, lang: Lang): string {
  const [min, sec] = lang === 'vi' ? ['phút', 'giây'] : ['min', 's']
  const whole = Math.max(0, Math.round(seconds))
  const minutes = Math.floor(whole / 60)
  return minutes ? `${minutes}\u00a0${min} ${String(whole % 60).padStart(2, '0')}\u00a0${sec}` : `${whole}\u00a0${sec}`
}
