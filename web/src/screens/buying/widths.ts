import type { Advice, AdviceWidth } from '../../api/types'
import { scaleFor } from '../../lib/gaugeLayout'

export type Range = { from_mm: number; to_mm: number; loss_pct: number }

/** Differences below this are not worth another width in stock, in percent of the metal value. */
export const SAME_PCT = 0.1

/**
 * Neighbouring widths that lose hardly more than the best one, put together: "1,560 to 1,600 mm" instead of five entries.
 * The range with the lowest loss comes first.
 */
export function bestRanges(widths: readonly AdviceWidth[], tolerance = SAME_PCT): Range[] {
  const least = Math.min(...widths.map((w) => w.loss_pct))
  const ranges: Range[] = []
  let open: Range | null = null
  for (const { width_mm, loss_pct } of widths) {
    if (loss_pct > least + tolerance) open = null
    else if (open) {
      open.to_mm = width_mm
      open.loss_pct = Math.min(open.loss_pct, loss_pct)
    } else {
      open = { from_mm: width_mm, to_mm: width_mm, loss_pct }
      ranges.push(open)
    }
  }
  return ranges.toSorted((a, b) => a.loss_pct - b.loss_pct)
}

export function bestInStock(widths: readonly AdviceWidth[]): AdviceWidth | null {
  return widths.filter((w) => w.in_stock).reduce<AdviceWidth | null>((best, w) => (best && best.loss_pct <= w.loss_pct ? best : w), null)
}

/** How much the best width would save against the best one in stock, in weight; null when no width in stock fits. */
export function gainOf({ widths, weight_kg }: Pick<Advice, 'widths' | 'weight_kg'>): number | null {
  const stock = bestInStock(widths)
  return stock && ((stock.loss_pct - Math.min(...widths.map((w) => w.loss_pct))) / 100) * weight_kg
}

/** Materials without a fitting width in stock first, the heaviest of them at the top, then those with the most to gain. */
export function byNeed(a: Advice, b: Advice): number {
  const [gainA, gainB] = [gainOf(a), gainOf(b)]
  if (gainA === null || gainB === null) {
    return Number(gainB === null) - Number(gainA === null) || b.weight_kg - a.weight_kg
  }
  return gainB - gainA
}

const FLAT = 2.5 // so much higher the scale may get before the part that matters is too flat to read

/**
 * Upper end of the loss scale. It shows the whole line if it can. Often some widths waste ten times more than the good
 * ones and would flatten the part that matters; then the line leaves the scale at the top. Widths in stock stay inside.
 */
export function topLoss(widths: readonly AdviceWidth[]): number {
  const losses = widths.map((w) => w.loss_pct)
  const stock = widths.filter((w) => w.in_stock).map((w) => w.loss_pct * 1.1)
  const [most, near] = [Math.max(...losses), Math.max(3, Math.min(...losses) * 3, ...stock)]
  return most <= near * FLAT ? most : near
}

type Point = readonly [x: number, y: number]

/** Cuts a line where it leaves the scale at the top: the parts inside, and from where to where it is above. */
export function splitAtTop(points: readonly Point[], top: number): { inside: Point[][]; above: { from: number; to: number }[] } {
  const inside: Point[][] = []
  const above: { from: number; to: number }[] = []
  let part: Point[] = []
  let left = points[0]?.[0] ?? 0 // where it went out
  points.forEach(([x, y], i) => {
    const before = points[i - 1]
    if (before && before[1] > top !== y > top) {
      const crossing = before[0] + ((top - before[1]) / (y - before[1])) * (x - before[0])
      part.push([crossing, top])
      if (y > top) {
        inside.push(part)
        part = []
        left = crossing
      } else above.push({ from: left, to: crossing })
    }
    if (y <= top) part.push([x, y])
  })
  const last = points.at(-1)
  if (part.length > 0) inside.push(part)
  else if (last) above.push({ from: left, to: last[0] })
  return { inside, above }
}

/** Round numbers of the user's unit inside the range, given back in millimetres. */
export function widthTicks(from_mm: number, to_mm: number, unit_mm: number, wished: number): number[] {
  const { ticks } = scaleFor((to_mm - from_mm) / unit_mm, wished)
  const step = (ticks[1] ?? 1) * unit_mm
  const first = Math.ceil(from_mm / step - 1e-9)
  const last = Math.floor(to_mm / step + 1e-9)
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => (first + i) * step)
}
