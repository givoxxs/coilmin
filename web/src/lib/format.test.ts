import { describe, expect, it } from 'vitest'
import {
  currencyDigits, formatDate, formatDateTime, formatDuration, formatMoney, formatNumber, formatPercent, formatPrice,
  formatThickness, formatWeight, formatWidth, sameCurrency, weightAsWritten,
} from './format'
import type { Units } from './units'

const metric: Units = { width: 'mm', weight: 'kg', currency: 'EUR' }
const inch: Units = { width: 'in', weight: 'lb', currency: 'USD' }
const vnd: Units = { width: 'mm', weight: 't', currency: 'VND' }
/** Non-breaking spaces keep number and unit on one line; plain ones are easier to read here. */
const plain = (text: string) => text.replaceAll('\u00a0', ' ')

describe('formatting', () => {
  it('writes widths in the unit of the user, with no more digits than they carry', () => {
    expect(plain(formatWidth(149, metric, 'en'))).toBe('149 mm')
    expect(plain(formatWidth(74.5, metric, 'vi'))).toBe('74,5 mm')
    expect(plain(formatWidth(1524, inch, 'en'))).toBe('60 in')
    expect(plain(formatWidth(128.5875, inch, 'en'))).toBe('5.0625 in')
    expect(plain(formatWidth(149, inch, 'en'))).toBe('5.866 in')
    expect(formatWidth(149, metric, 'en', { unit: false })).toBe('149')
  })

  it('writes thicknesses with their usual digits', () => {
    expect(plain(formatThickness(1, metric, 'en'))).toBe('1.00 mm')
    expect(plain(formatThickness(0.355, metric, 'en'))).toBe('0.355 mm')
    expect(plain(formatThickness(1.524, inch, 'en'))).toBe('0.060 in')
  })

  it('writes weights per language', () => {
    expect(plain(formatWeight(18500, metric, 'en'))).toBe('18,500 kg')
    expect(plain(formatWeight(18500, metric, 'vi'))).toBe('18.500 kg')
    expect(plain(formatWeight(18500, vnd, 'vi'))).toBe('18,50 t')
    expect(plain(formatWeight(1000, inch, 'en'))).toBe('2,205 lb')
  })

  it('rounds a weight the way it is written, so that differences of two of them add up', () => {
    expect([18499.5, 99.96, 12.34].map((kg) => weightAsWritten(kg, 'kg'))).toEqual([18500, 100, 12.3])
    expect(weightAsWritten(18500.4, 't')).toBe(18500)
    expect(plain(formatWeight(weightAsWritten(1000, 'lb'), inch, 'en'))).toBe('2,205 lb')
  })

  it('writes money with the digits people expect', () => {
    expect(formatMoney(13168.4, metric, 'en')).toBe('€13,168')
    expect(formatMoney(13.5, metric, 'en')).toBe('€13.50')
    expect(formatMoney(999.999, metric, 'en')).toBe('€1,000')
    expect(plain(formatMoney(1234567, vnd, 'vi'))).toBe('1.234.567 ₫')
    expect(formatMoney(-0.001, metric, 'en')).toBe('€0.00')
    expect(formatMoney(1234.5, metric, 'en', 2)).toBe('€1,234.50')
    expect([currencyDigits('USD'), currencyDigits('VND')]).toEqual([2, 0])
  })

  it('knows which currencies a file can mean', () => {
    expect([sameCurrency('VND', 'VND'), sameCurrency('VND', 'USD'), sameCurrency('$', 'CAD'), sameCurrency('$', 'EUR')]).toEqual([
      true, false, true, false,
    ])
  })

  it('keeps prices useful per kg, tonne and pound', () => {
    expect(plain(formatPrice(0.928, metric, 'en'))).toBe('0.928 EUR/kg')
    expect(plain(formatPrice(0.928, { ...metric, weight: 't' }, 'en'))).toBe('928.00 EUR/t')
    expect(plain(formatPrice(25000, { ...vnd, weight: 'kg' }, 'vi'))).toBe('25.000 VND/kg')
  })

  it('never shows "-0", NaN or Infinity', () => {
    expect(formatNumber(-0.0001, 'en', 2)).toBe('0')
    expect(formatPercent(Number.NaN, 'en')).toBe('–')
    expect(formatMoney(Infinity, metric, 'en')).toBe('–')
    expect(formatWeight(Number.NaN, metric, 'en')).toBe('–')
  })

  it('writes percent, dates and durations', () => {
    expect(formatPercent(2.566, 'en')).toBe('2.57%')
    expect(formatPercent(2.566, 'vi')).toBe('2,57%')
    expect(formatDate('2026-12-23', 'en')).toBe('Dec 23, 2026')
    expect(formatDate('2026-12-03', 'vi')).toBe('03/12/2026')
    expect(formatDate('next week', 'en')).toBe('next week')
    expect(formatDateTime('2026-12-23T09:05:00', 'vi')).toBe('23/12/2026 09:05')
    expect(plain(formatDuration(65, 'en'))).toBe('1 min 05 s')
    expect(plain(formatDuration(8.4, 'vi'))).toBe('8 giây')
  })
})
