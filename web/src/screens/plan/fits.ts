import type { Band, CoilRow, Constraints, OrderRow, Settings } from '../../api/types'

// A quick guess in the browser, only to offer sensible choices first. The server decides.

const HAIR = 1e-6

const sameName = (a: string, b: string) => plain(a) === plain(b)
const plain = (name: string) => name.replaceAll(/[\s_\-./]+/g, '').toLowerCase()

export function bandFor(settings: Pick<Settings, 'bands'>, thickness_mm: number): Band | undefined {
  return settings.bands.find((b) => b.max_thickness_mm === null || thickness_mm <= b.max_thickness_mm + HAIR)
}

/** Least trim on each side of this coil. */
export function edgeOf(settings: Pick<Settings, 'bands'>, coil: Pick<CoilRow, 'thickness_mm' | 'edge_trim_mm'>): number {
  return coil.edge_trim_mm ?? bandFor(settings, coil.thickness_mm)?.edge_trim_mm ?? 0
}

export function mayServe(settings: Settings, constraints: Constraints, coil: CoilRow, order: OrderRow): boolean {
  const band = bandFor(settings, coil.thickness_mm)
  if (!band || constraints.skip_orders.includes(order.id)) return false
  const grade =
    sameName(coil.grade, order.grade) ||
    settings.substitutions.some((s) => sameName(s.order_grade, order.grade) && sameName(s.coil_grade, coil.grade))
  const uncut = Math.abs(coil.width_mm - order.width_mm) < HAIR
  const room = coil.width_mm - 2 * edgeOf(settings, coil)
  return (
    grade &&
    Math.abs(coil.thickness_mm - order.thickness_mm) <= settings.thickness_tolerance_mm + HAIR &&
    (!order.finish || !coil.finish || sameName(order.finish, coil.finish)) &&
    (uncut || (order.width_mm >= band.min_strip_mm - HAIR && order.width_mm <= room + HAIR)) &&
    !constraints.forbidden.some((f) => f.coil === coil.id && f.order === order.id)
  )
}

/** Coils the line can take at all. */
export function runnable(settings: Settings, constraints: Constraints, coil: CoilRow): boolean {
  return (
    !constraints.skip_coils.includes(coil.id) &&
    coil.width_mm <= settings.max_coil_width_mm + HAIR &&
    bandFor(settings, coil.thickness_mm) !== undefined &&
    coil.width_mm > 2 * edgeOf(settings, coil)
  )
}
