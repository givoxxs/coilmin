import type { Piece, StripCount } from '../api/types'

/**
 * Twelve colours for orders, in this order. Checked with OKLab distances under simulated red- and green-blindness
 * (Machado 2009): neighbours in the list differ by 14 or more, any two by 7.5 or more; label ink on each has 4.5:1.
 */
export const STRIP_COLORS = [
  { fill: '#4c97c9', ink: '#16212b' },
  { fill: '#7e4401', ink: '#ffffff' },
  { fill: '#a2bb40', ink: '#16212b' },
  { fill: '#49489d', ink: '#ffffff' },
  { fill: '#fd8298', ink: '#16212b' },
  { fill: '#aa5d76', ink: '#ffffff' },
  { fill: '#21beb7', ink: '#16212b' },
  { fill: '#767622', ink: '#ffffff' },
  { fill: '#ad9efd', ink: '#16212b' },
  { fill: '#b98f45', ink: '#16212b' },
  { fill: '#7965ca', ink: '#ffffff' },
  { fill: '#83306c', ink: '#ffffff' },
] as const

/** What it costs when two orders of one coil get the same colour, or two that look alike; touching each other or not. */
const PRICE = { same: { touching: 1_000_000, apart: 10_000 }, close: { touching: 1_000, apart: 100 } }

/** Pairs that are harder to tell apart (distance below 15, or below 8 for colour-blind people); kept out of one coil. */
const CLOSE = new Set(['0/6', '0/8', '0/10', '1/7', '2/9', '3/10', '3/11', '4/6', '5/11', '7/9'])

const close = (a: number, b: number) => CLOSE.has(a < b ? `${a}/${b}` : `${b}/${a}`)

/** Order id to position in STRIP_COLORS. */
export type StripColors = ReadonlyMap<string, number>

/** The strips of a coil by order, and side by side as they are cut, where that is known. */
type Cut = { strips: readonly StripCount[]; pieces?: readonly Pick<Piece, 'kind' | 'order'>[] }

/**
 * Gives every order one colour for the whole plan, so that orders cut from the same coil differ, clearly if possible.
 * There can be more orders in a coil than colours; then at least those whose strips touch differ.
 * To compare two plans pass the runs of both together; then an order has the same colour in both.
 */
export function assignStripColors(runs: readonly Cut[]): StripColors {
  const together = new Map<string, Map<string, 'touching' | 'apart'>>()
  for (const { strips, pieces } of runs) {
    for (const { order } of strips) {
      const others = together.get(order) ?? new Map<string, 'touching' | 'apart'>()
      for (const s of strips) {
        if (s.order !== order && !others.has(s.order)) others.set(s.order, 'apart')
      }
      together.set(order, others)
    }
    // Pieces are drawn left to right. An edge, scrap or remnant interrupts adjacency.
    let previous: string | undefined
    for (const { order } of pieces ?? []) {
      if (previous && order && previous !== order) {
        together.get(previous)?.set(order, 'touching')
        together.get(order)?.set(previous, 'touching')
      }
      previous = order
    }
  }
  const slots = STRIP_COLORS.map((_, slot) => slot)
  const used = slots.map(() => 0)
  const colors = new Map<string, number>()
  // the orders with the most neighbours choose first, while there is still a choice
  const sorted = [...together].toSorted(([, a], [, b]) => b.size - a.size)
  for (const [order, others] of sorted) {
    const near = [...others].map(([o, how]) => ({ slot: colors.get(o), how })).filter((n) => n.slot !== undefined)
    const price = (slot: number) =>
      near.reduce(
        (sum, n) => sum + (n.slot === slot ? PRICE.same[n.how] : close(n.slot as number, slot) ? PRICE.close[n.how] : 0),
        used[slot] ?? 0,
      )
    const best = slots.reduce((a, b) => (price(b) < price(a) ? b : a))
    used[best] = (used[best] ?? 0) + 1
    colors.set(order, best)
  }
  return colors
}

/** Orders without a strip in the plan have no colour; they get a grey. */
export function stripColor(colors: StripColors, order: string): { fill: string; ink: string } {
  const slot = colors.get(order)
  return (slot !== undefined && STRIP_COLORS[slot]) || { fill: '#dce3e9', ink: '#16212b' }
}
