/** Something to point at on a horizontal scale: where it is, how wide its text is, which side the text would rather stand. */
export type Flag = { x: number; width: number; prefer: 'left' | 'right' }

/** `row` 0 is next to the scale; `left` is where the text begins. */
export type Placed = { left: number; row: number }

const GAP = 12 // free pixels between two texts
const LINE = 6 // distance between a text and its own line

/**
 * Finds places for the texts so that none touches another, none is cut off, and no line runs through somebody else's
 * text. There are never more than four flags, so simply all arrangements are tried and the tidiest one is taken.
 */
export function placeFlags(flags: readonly Flag[], total: number): Placed[] {
  let best: { cost: number; places: Placed[] } | null = null

  const options = (flag: Flag): { left: number; cost: number }[] => {
    const end = Math.max(0, total - flag.width)
    const right = { left: flag.x + LINE, cost: flag.prefer === 'right' ? 0 : 1 }
    const left = { left: flag.x - LINE - flag.width, cost: flag.prefer === 'left' ? 0 : 1 }
    const inside = [right, left].filter((o) => o.left >= 0 && o.left <= end)
    // neither side has room: slide the text along until it is inside
    return inside.length > 0 ? inside : [{ left: Math.max(0, Math.min(end, flag.x - flag.width / 2)), cost: 2 }]
  }

  const clash = (a: Placed, i: number, b: Placed, j: number): boolean => {
    const [fa, fb] = [flags[i] as Flag, flags[j] as Flag]
    if (a.row === b.row) return a.left < b.left + fb.width + GAP && b.left < a.left + fa.width + GAP
    // the line of the farther text passes the nearer one
    const [near, nearFlag, x] = a.row < b.row ? [a, fa, fb.x] : [b, fb, fa.x]
    return x > near.left - LINE / 2 && x < near.left + nearFlag.width + LINE / 2
  }

  const place = (i: number, places: Placed[], cost: number) => {
    if (best && cost >= best.cost) return
    const flag = flags[i]
    if (!flag) {
      best = { cost, places }
      return
    }
    for (let row = 0; row < flags.length; row += 1) {
      for (const option of options(flag)) {
        const next = { left: option.left, row }
        if (places.every((p, j) => !clash(p, j, next, i))) place(i + 1, [...places, next], cost + option.cost + row * 3)
      }
    }
  }
  place(0, [], 0)
  // so narrow that nothing works: one under the other
  return (best as { places: Placed[] } | null)?.places ?? flags.map((_, row) => ({ left: 0, row }))
}

/** Round steps for a scale from 0: a step of 1, 2 or 5 times a power of ten and an end that is not below `most`. */
export function scaleFor(most: number, wishedSteps: number): { end: number; ticks: number[] } {
  if (!(most > 0)) return { end: 1, ticks: [0] }
  const rough = most / Math.max(1, wishedSteps)
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = ([1, 2, 5, 10].find((m) => m * power >= rough * 0.999) ?? 10) * power
  const count = Math.ceil((most / step) * 0.999)
  return { end: count * step, ticks: Array.from({ length: count + 1 }, (_, i) => Number((i * step).toPrecision(12))) }
}
