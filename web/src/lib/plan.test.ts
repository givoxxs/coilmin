import { describe, expect, it } from 'vitest'
import type { Piece } from '../api/types'
import { demo } from '../fixtures/demo'
import { groupPieces, usedShare } from './coilGroups'
import { type Flag, placeFlags, type Placed, scaleFor } from './gaugeLayout'
import { assignStripColors, STRIP_COLORS, stripColor } from './stripColors'

describe('assignStripColors', () => {
  const runs = [...demo.plan.runs, ...demo.hand.runs]
  const colors = assignStripColors(runs)

  it('gives every order in the plans a colour', () => {
    for (const run of runs) for (const { order } of run.strips) expect(colors.has(order)).toBe(true)
  })

  it('never gives two orders in one coil the same colour', () => {
    for (const run of runs) {
      const orders = [...new Set(run.strips.map((s) => s.order))]
      expect(new Set(orders.map((o) => colors.get(o))).size, `coil ${run.coil}`).toBe(orders.length)
    }
  })

  it('still answers when a coil has more orders than there are colours', () => {
    const strips = Array.from({ length: 20 }, (_, i) => ({ order: `O${i}`, count: 1 }))
    const many = assignStripColors([{ strips }])
    expect(many.size).toBe(20)
    expect(new Set(many.values()).size).toBe(STRIP_COLORS.length)
  })

  it('separates physical neighbours even when the counts are sorted by order id', () => {
    const strips = Array.from({ length: 20 }, (_, i) => ({ order: String(i).padStart(2, '0'), count: 1 }))
    const pieces = [0, 12, 1, 13, 2, 14, 3, 15, 4, 16, 5, 17, 6, 18, 7, 19, 8, 9, 10, 11].map(
      (i) => ({ kind: 'strip' as const, order: String(i).padStart(2, '0') }),
    )
    const assigned = assignStripColors([{ strips, pieces }])
    for (const [i, piece] of pieces.entries()) {
      const next = pieces[i + 1]
      if (next) expect(assigned.get(piece.order)).not.toBe(assigned.get(next.order))
    }
  })

  it('gives an order without strips a grey', () => {
    expect(STRIP_COLORS.map((c) => c.fill)).not.toContain(stripColor(colors, 'nobody').fill)
  })
})

describe('label ink on strip colours', () => {
  const channel = (hex: string, at: number) => {
    const c = Number.parseInt(hex.slice(at, at + 2), 16) / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  const light = (hex: string) => 0.2126 * channel(hex, 1) + 0.7152 * channel(hex, 3) + 0.0722 * channel(hex, 5)
  it.each(STRIP_COLORS)('$ink on $fill can be read', ({ fill, ink }) => {
    const [a, b] = [light(fill), light(ink)].toSorted((x, y) => y - x) as [number, number]
    expect((a + 0.05) / (b + 0.05)).toBeGreaterThanOrEqual(4.5)
  })
})

describe('groupPieces', () => {
  it('joins neighbours of one order and keeps everything else apart', () => {
    const strip = (order: string, from_mm: number): Piece => ({
      kind: 'strip', order, width_mm: 10, from_mm, to_mm: from_mm + 10, kg: 1, coil_kg: 1,
    })
    const edge = (from_mm: number): Piece => ({ kind: 'edge', width_mm: 5, from_mm, to_mm: from_mm + 5, kg: 1 })
    const groups = groupPieces([edge(0), strip('A', 5), strip('A', 15), strip('B', 25), strip('A', 35), edge(45)])
    expect(groups.map((g) => [g.kind, g.order, g.count, g.from_mm, g.to_mm])).toEqual([
      ['edge', null, 1, 0, 5],
      ['strip', 'A', 2, 5, 25],
      ['strip', 'B', 1, 25, 35],
      ['strip', 'A', 1, 35, 45],
      ['edge', null, 1, 45, 50],
    ])
  })

  it('covers the whole width of every coil of a real plan', () => {
    for (const run of demo.plan.runs) {
      const groups = groupPieces(run.pieces)
      expect(groups[0]?.from_mm).toBeCloseTo(0, 6)
      expect(groups.at(-1)?.to_mm).toBeCloseTo(run.width_mm, 3)
    }
  })
})

it('usedShare is the part of the length, never above 1', () => {
  expect(usedShare({ whole: true, consumed_kg: 5, coil_kg: 10 })).toBe(1)
  expect(usedShare({ whole: false, consumed_kg: 5, coil_kg: 10 })).toBe(0.5)
  expect(usedShare({ whole: false, consumed_kg: 11, coil_kg: 10 })).toBe(1)
  expect(usedShare({ whole: false, consumed_kg: 5, coil_kg: 0 })).toBe(1)
})

describe('placeFlags', () => {
  const touching = (flags: Flag[], places: Placed[]) =>
    places.some((a, i) =>
      places.some((b, j) => {
        if (i >= j || a.row !== b.row) return false
        return a.left < b.left + (flags[j]?.width ?? 0) && b.left < a.left + (flags[i]?.width ?? 0)
      }),
    )

  it('never lets two texts touch or run out of the picture', () => {
    for (const total of [300, 640, 1200]) {
      for (let a = 0; a <= total; a += total / 9) {
        for (let b = a; b <= total; b += total / 9) {
          for (let c = b; c <= total; c += total / 9) {
            const flags: Flag[] = [
              { x: a, width: 180, prefer: 'left' },
              { x: b, width: 90, prefer: 'right' },
              { x: c, width: 120, prefer: 'right' },
            ]
            const places = placeFlags(flags, total)
            expect(touching(flags, places), `${total}: ${a} ${b} ${c}`).toBe(false)
            for (const [i, p] of places.entries()) {
              expect(p.left).toBeGreaterThanOrEqual(0)
              expect(p.left + (flags[i]?.width ?? 0)).toBeLessThanOrEqual(total)
            }
          }
        }
      }
    }
  })

  it('uses one row when there is room', () => {
    const flags: Flag[] = [{ x: 200, width: 100, prefer: 'left' }, { x: 600, width: 100, prefer: 'right' }]
    expect(placeFlags(flags, 1000)).toEqual([{ left: 94, row: 0 }, { left: 606, row: 0 }])
  })
})

describe('scaleFor', () => {
  it.each([
    [38580, 40000, 10_000],
    [13168, 14000, 2000],
    [410, 500, 100],
    [10, 10, 2],
    [0.07, 0.07, 0.01],
  ])('a scale up to %s ends at %s in steps of %s', (most, end, step) => {
    const scale = scaleFor(most, 7)
    expect(scale.end).toBeCloseTo(end, 9)
    expect(scale.ticks[0]).toBe(0)
    expect(scale.ticks[1]).toBeCloseTo(step, 9)
  })

  it('reaches the largest value with no more steps than wished', () => {
    for (let most = 0.003; most < 1e7; most *= 1.37) {
      for (const wished of [2, 5, 9]) {
        const { end, ticks } = scaleFor(most, wished)
        expect(end).toBeGreaterThanOrEqual(most * 0.998)
        expect(ticks.length - 1).toBeLessThanOrEqual(wished)
      }
    }
  })

  it('has a scale even when nothing is lost', () => expect(scaleFor(0, 5)).toEqual({ end: 1, ticks: [0] }))
})
