import { describe, expect, it } from 'vitest'
import type { Lang } from '../api/types'
import { formatNumber, formatPercent, formatPrice, formatThickness, formatWeight, formatWidth } from './format'
import { type Parsed, parseMoney, parseNumber, parsePercent, parsePrice, parseWeight, parseWidth } from './parse'
import type { Units } from './units'

const metric: Units = { width: 'mm', weight: 'kg', currency: 'EUR' }
const tonnes: Units = { width: 'mm', weight: 't', currency: 'VND' }
const inch: Units = { width: 'in', weight: 'lb', currency: 'USD' }

/** The number, or 'bad' */
const read = (p: Parsed) => (p.ok ? p.value : 'bad')

describe('parseNumber', () => {
  it.each<[string, Lang, number | null | 'bad']>([
    ['1234', 'en', 1234],
    ['1,234.5', 'en', 1234.5],
    ['1.234,5', 'en', 1234.5], // copied from a European file
    ['1.234,5', 'vi', 1234.5],
    ['1,234.5', 'vi', 1234.5],
    ['1,234,567', 'vi', 1234567], // two commas can only be thousands
    ['1.234.567', 'en', 1234567],
    ['1,234', 'en', 1234], // ambiguous: the language decides
    ['1,234', 'vi', 1.234],
    ['1.234', 'en', 1.234],
    ['1.234', 'vi', 1234],
    ['0,8', 'en', 0.8],
    ['0,500', 'en', 0.5], // no thousands start with zero
    ['0.500', 'vi', 0.5],
    ['74,5', 'en', 74.5],
    ['1234,5', 'en', 1234.5],
    ['1 234,5', 'en', 1234.5],
    ['18\u00a0500', 'vi', 18500],
    ["1'234.5", 'en', 1234.5],
    ['.5', 'en', 0.5],
    ['5.', 'en', 5],
    ['  12 ', 'en', 12],
    ['-3', 'en', -3],
    ['\u22123', 'en', -3],
    ['1.5E+04', 'en', 15000],
    ['5 1/4', 'en', 5.25],
    ['5-1/4', 'en', 5.25],
    ['1/8', 'en', 0.125],
    ['1,234 1/2', 'en', 1234.5],
    ['', 'en', null],
    ['   ', 'en', null],
    ['abc', 'en', 'bad'],
    ['12 34', 'en', 'bad'],
    ['1,23,456', 'en', 'bad'],
    ['1.2.3', 'en', 'bad'],
    ['1,234.5.6', 'en', 'bad'],
    ['5 1/0', 'en', 'bad'],
    ['1/2/3', 'en', 'bad'],
    ['--5', 'en', 'bad'],
    ['Infinity', 'en', 'bad'],
    ['=A1', 'en', 'bad'],
  ])('%j in %s is %s', (text, lang, wanted) => {
    const got = read(parseNumber(text, lang))
    if (typeof wanted === 'number') expect(got).toBeCloseTo(wanted, 9)
    else expect(got).toBe(wanted)
  })
})

describe('units typed with the number', () => {
  it('takes a bare number in the unit of the user', () => {
    expect(read(parseWidth('100', metric, 'en'))).toBe(100)
    expect(read(parseWidth('5 1/4', inch, 'en'))).toBe(133.35)
    expect(read(parseWeight('18.5', tonnes, 'en'))).toBe(18500)
    expect(read(parseWeight('1000', inch, 'en'))).toBeCloseTo(453.59237, 9)
  })

  it('believes a unit that is typed', () => {
    expect(read(parseWidth('60 in', metric, 'en'))).toBe(1524)
    expect(read(parseWidth('60"', metric, 'en'))).toBe(1524)
    expect(read(parseWidth('1500mm', inch, 'en'))).toBe(1500)
    expect(read(parseWeight('18 t', metric, 'en'))).toBe(18000)
    expect(read(parseWeight('18 ton', metric, 'en'))).toBe(18000)
    expect(read(parseWeight('500 lbs', metric, 'en'))).toBeCloseTo(226.796185, 9)
  })

  it('refuses a unit of something else, and a unit without a number', () => {
    expect(read(parseWidth('18 t', metric, 'en'))).toBe('bad')
    expect(read(parseWeight('100 mm', metric, 'en'))).toBe('bad')
    expect(read(parseWidth('mm', metric, 'en'))).toBe('bad')
  })

  it('does not guess which ton somebody means who works in pounds', () => {
    expect(read(parseWeight('10 tons', inch, 'en'))).toBe('bad')
    expect(read(parseWeight('10 t', inch, 'en'))).toBe(10000)
  })

  it('reads money, prices and percent', () => {
    expect(read(parseMoney('€ 1,200', metric, 'en'))).toBe(1200)
    expect(read(parseMoney('1.200.000 ₫', tonnes, 'vi'))).toBe(1200000)
    expect(read(parseMoney('EUR', metric, 'en'))).toBe('bad')
    expect(read(parsePrice('928', { ...metric, weight: 't' }, 'en'))).toBe(0.928)
    expect(read(parsePercent('2,5 %', 'vi'))).toBe(2.5)
    expect(read(parsePercent('2 kg', 'en'))).toBe('bad')
  })
})

describe('what a field shows can be typed in again', () => {
  const plain = { unit: false }
  const languages: Lang[] = ['en', 'vi']

  // relative; an inch figure is rounded to 1/1000 in and a pound to whole pounds, so nothing finer can come back
  const near = (parsed: Parsed, value: number, tolerance: number) => {
    expect(parsed.ok && parsed.value !== null && Math.abs(parsed.value - value) <= tolerance, `${JSON.stringify(parsed)} for ${value}`).toBe(true)
  }

  it.each(languages)('widths and thicknesses in %s', (lang) => {
    for (const mm of [0.35, 0.5, 1.234, 5, 74.5, 128.5875, 149, 1000, 1219.2, 1524]) {
      for (const units of [metric, inch]) {
        near(parseWidth(formatWidth(mm, units, lang, plain), units, lang), mm, units === inch ? 0.0128 : 0.0051)
        near(parseWidth(formatThickness(mm, units, lang, plain), units, lang), mm, units === inch ? 0.0013 : 0.0006)
      }
    }
  })

  it.each(languages)('weights, prices, percent and plain numbers in %s', (lang) => {
    for (const kg of [12.5, 999, 1000, 1234, 18500, 1234567]) {
      near(parseWeight(formatWeight(kg, metric, lang, plain), metric, lang), kg, 0.5)
      near(parseWeight(formatWeight(kg, tonnes, lang, plain), tonnes, lang), kg, 0.5)
      near(parseWeight(formatWeight(kg, inch, lang, plain), inch, lang), kg, 0.23)
    }
    for (const price of [0.928, 1.1, 2.75, 25000]) {
      for (const units of [metric, tonnes, inch]) {
        near(parsePrice(formatPrice(price, units, lang, plain), units, lang), price, price * 1e-3)
      }
    }
    for (const value of [0, 0.13, 2.57, 100]) near(parsePercent(formatPercent(value, lang), lang), value, 1e-9)
    for (const value of [0, 1.234, 1234, 12345.678]) near(parseNumber(formatNumber(value, lang), lang), value, 1e-9)
  })
})
