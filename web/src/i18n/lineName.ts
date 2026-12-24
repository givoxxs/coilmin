import type { PlainKey, Translate } from '.'

/** The lines Coilmin comes with. The server stores their names in English, long before it knows who will read them. */
const SHIPPED: ReadonlyMap<string, PlainKey> = new Map([
  ['Slitting line (mm, kg)', 'lines.shipped.metric'],
  ['Slitting line (inch, lb)', 'lines.shipped.inch'],
  ['Demo slitting line', 'lines.shipped.demo'],
])

/** The name of a line as the user reads it. A name somebody typed is never touched. */
export function lineName(name: string, t: Translate): string {
  const key = SHIPPED.get(name)
  return key ? t(key) : name
}
