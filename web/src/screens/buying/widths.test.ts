import { describe, expect, it } from 'vitest'
import type { AdviceWidth } from '../../api/types'
import { bestInStock, bestRanges, gainOf, splitAtTop, topLoss, widthTicks } from './widths'

const line = (...losses: [number, number, boolean?][]): AdviceWidth[] =>
  losses.map(([width_mm, loss_pct, in_stock = false]) => ({ width_mm, loss_pct, in_stock }))

describe('bestRanges', () => {
  it('joins neighbours that are as good and puts the best range first', () => {
    const widths = line([1000, 0.7], [1010, 0.72], [1020, 3], [1030, 0.65], [1040, 0.68], [1050, 0.9])
    expect(bestRanges(widths)).toEqual([
      { from_mm: 1030, to_mm: 1040, loss_pct: 0.65 },
      { from_mm: 1000, to_mm: 1010, loss_pct: 0.7 },
    ])
  })

  it('gives a single width as a range of one, and nothing for nothing', () => {
    expect(bestRanges(line([740, 2.16], [750, 5]))).toEqual([{ from_mm: 740, to_mm: 740, loss_pct: 2.16 }])
    expect(bestRanges([])).toEqual([])
  })
})

it('gainOf compares the best width with the best one in stock', () => {
  const widths = line([740, 2], [1250, 8, true], [1500, 14, true])
  expect(bestInStock(widths)?.width_mm).toBe(1250)
  expect(gainOf({ widths, weight_kg: 1000 })).toBeCloseTo(60, 9)
  expect(gainOf({ widths: line([740, 2]), weight_kg: 1000 })).toBeNull() // nothing in stock fits
  expect(bestInStock(line([740, 2]))).toBeNull()
})

describe('topLoss', () => {
  it('cuts off wasteful widths but never one in stock', () => {
    expect(topLoss(line([400, 40], [800, 0.7], [1000, 0.9, true]))).toBe(3)
    expect(topLoss(line([400, 60], [800, 0.7], [1000, 20, true]))).toBeCloseTo(22, 9)
  })
  it('shows the whole line when that does not flatten the good widths', () => {
    expect(topLoss(line([400, 7], [800, 0.7]))).toBe(7)
    expect(topLoss(line([400, 8], [800, 0.7]))).toBe(3)
  })
  it('does not reach above the data', () => {
    expect(topLoss(line([400, 1.4], [800, 0.7]))).toBe(1.4)
  })
})

describe('splitAtTop', () => {
  it('ends the line exactly at the top and tells where it is above', () => {
    expect(splitAtTop([[0, 6], [10, 2], [20, 1], [30, 5]], 3)).toEqual({
      inside: [[[7.5, 3], [10, 2], [20, 1], [25, 3]]],
      above: [{ from: 0, to: 7.5 }, { from: 25, to: 30 }],
    })
  })
  it('keeps a line that never leaves in one part, and draws none that never enters', () => {
    expect(splitAtTop([[0, 1], [10, 3]], 3)).toEqual({ inside: [[[0, 1], [10, 3]]], above: [] })
    expect(splitAtTop([[0, 4], [10, 5]], 3)).toEqual({ inside: [], above: [{ from: 0, to: 10 }] })
    expect(splitAtTop([], 3)).toEqual({ inside: [], above: [] })
  })
})

describe('widthTicks', () => {
  it('are round numbers inside the range', () => {
    const ticks = widthTicks(387, 1600, 1, 7)
    expect(ticks.length).toBeGreaterThan(3)
    for (const mm of ticks) expect(mm % 100).toBe(0)
    expect(ticks[0]).toBeGreaterThanOrEqual(387)
    expect(ticks.at(-1)).toBeLessThanOrEqual(1600)
  })
  it('are round inches for inches', () => {
    for (const mm of widthTicks(300, 1500, 25.4, 7)) expect((mm / 25.4) % 1).toBeCloseTo(0, 6)
  })
})
