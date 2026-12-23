import type { Batch } from '../../api/types'

/** Ordered weight of one grade and thickness against the coils it could be cut from. */
export type Cover = {
  key: string
  grade: string
  thickness_mm: number
  orders: number
  ordered_kg: number // customer orders
  strips_kg: number // widths for stock, which need not be cut
  coils: number
  stock_kg: number
}

/** The spelling of a grade does not matter: "S235 JR" is "s235jr", as in engine/coilmin/compile.py. */
export const gradeKey = (grade: string): string => grade.replace(/[\s_\-./]+/g, '').toLowerCase()

/**
 * One line per ordered grade and thickness, then the stock nobody has ordered anything from. A coil that suits two lines
 * counts in both. Skipped rows and coils the line cannot take are left out.
 */
export function coverage({ coils, orders, settings, constraints, issues }: Batch): Cover[] {
  const unusable = new Set(issues.filter((i) => i.scope === 'coil' && i.level === 'error').map((i) => i.id))
  for (const id of constraints.skip_coils) unusable.add(id)
  const skipped = new Set(constraints.skip_orders)
  const swaps = new Set(settings.substitutions.map((s) => `${gradeKey(s.order_grade)}|${gradeKey(s.coil_grade)}`))
  const stock = coils.filter((c) => !unusable.has(c.id)).map((c) => ({ ...c, name: gradeKey(c.grade) }))

  const lines = new Map<string, Cover>()
  const line = (grade: string, thickness_mm: number): Cover => {
    const key = `${gradeKey(grade)}|${thickness_mm}`
    let found = lines.get(key)
    if (!found) {
      found = { key, grade, thickness_mm, orders: 0, ordered_kg: 0, strips_kg: 0, coils: 0, stock_kg: 0 }
      lines.set(key, found)
    }
    return found
  }
  for (const order of orders) {
    if (skipped.has(order.id)) continue
    const group = line(order.grade, order.thickness_mm)
    group.orders += 1
    group[order.kind === 'stock' ? 'strips_kg' : 'ordered_kg'] += order.weight_kg
  }
  const wanted = new Set<string>()
  for (const group of lines.values()) {
    const name = gradeKey(group.grade)
    for (const coil of stock) {
      const fits = coil.name === name || swaps.has(`${name}|${coil.name}`)
      if (!fits || Math.abs(coil.thickness_mm - group.thickness_mm) > settings.thickness_tolerance_mm + 1e-9) continue
      group.coils += 1
      group.stock_kg += coil.weight_kg
      wanted.add(coil.id)
    }
  }
  for (const coil of stock) {
    if (wanted.has(coil.id)) continue
    const group = line(coil.grade, coil.thickness_mm)
    group.coils += 1
    group.stock_kg += coil.weight_kg
  }
  const { compare } = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })
  return [...lines.values()].toSorted((a, b) => compare(a.grade, b.grade) || a.thickness_mm - b.thickness_mm)
}
