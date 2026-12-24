import { describe, expect, it } from 'vitest'
import { demo } from '../fixtures/demo'
import { median, moneyDoubts } from './money'

const rules = (price_per_kg: number, line_cost_per_hour: number) => ({ price_per_kg, line_cost_per_hour })
const coils = (...prices: (number | null)[]) => prices.map((price_per_kg, i) => ({ id: `C${i + 1}`, price_per_kg }))

describe('median', () => {
  it('takes the middle, whatever the order, and nothing from nothing', () => {
    expect(median([30, 1, 2])).toBe(2)
    expect(median([4, 1, 2, 3])).toBe(2.5)
    expect(median([])).toBeNull()
  })
})

describe('moneyDoubts', () => {
  it('finds prices in dong under rules in dollars, and the other way round', () => {
    expect(moneyDoubts(rules(1.1, 420), coils(18_900, null, 17_500, 24_000))).toEqual([{ code: 'coils', own: 18_900, price: 1.1 }])
    expect(moneyDoubts(rules(17_500, 1_500_000), coils(0.9, 0.95))).toEqual([{ code: 'coils', own: 0.925, price: 17_500 }])
  })

  it('finds an hour of the line that costs less than a kilogram of steel, unless time is free on purpose', () => {
    expect(moneyDoubts(rules(17_500, 420), [])).toEqual([{ code: 'hour', hour: 420, price: 17_500 }])
    expect(moneyDoubts(rules(17_500, 0), [])).toEqual([])
    expect(moneyDoubts(rules(17_500, 17_500), [])).toEqual([])
  })

  it('names the few coils whose price is in another currency than all the others', () => {
    expect(moneyDoubts(rules(17_500, 1_500_000), coils(17_000, 0.72, 18_900, null, 0.7, 16_500, 17_500))).toEqual([
      { code: 'some', ids: ['C2', 'C5'], price: 17_500 },
    ])
    expect(moneyDoubts(rules(1.1, 420), coils(18_900, 0.9, 1))).toEqual([{ code: 'some', ids: ['C1'], price: 1.1 }])
  })

  it('leaves alone what is only expensive', () => {
    expect(moneyDoubts(rules(1, 420), coils(20))).toEqual([])
    expect(moneyDoubts(rules(20, 420), coils(1))).toEqual([])
    expect(moneyDoubts(rules(1.1, 420), coils(null, null))).toEqual([])
  })

  it('has no objection to the demo and to the two lines that come with the program', () => {
    const sample = coils(0.9, 0.928, 1.074, 1.123, 1.324) // samples/make.py, euros per kg
    expect(moneyDoubts(demo.settings, sample)).toEqual([])
    for (const price of [1.1, 1.102311]) expect(moneyDoubts(rules(price, 420), sample)).toEqual([])
  })
})
