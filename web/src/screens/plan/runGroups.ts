import type { CoilRow, Problem, ViewRun } from '../../api/types'
import type { DraftRun } from './edits'
import type { Priced } from './useDraft'

export type RunItem = {
  row: DraftRun
  run: ViewRun | null // no picture: nothing on it yet, or the server does not know the coil or its orders
  coil: CoilRow | undefined
  changed: boolean
  problems: readonly Problem[]
  unknown: Priced['unknown']
}

/** Coils of one grade and thickness; `setups` holds the runs that share their knives. */
export type RunGroup = { key: string; grade: string; thickness_mm: number | null; setups: RunItem[][]; runs: number; kg: number; loss: number | null }

const NONE: readonly never[] = []

/**
 * Strips that are wider than their coil: the edges are then less than nothing, and so are their costs. Rule R3 alone does not
 * say this, it is also broken by a coil that was cut with a little less edge trim than the line should have.
 */
export const tooWide = (run: Pick<ViewRun, 'pieces'>): boolean => run.pieces.some((p) => p.width_mm < 0)

export function runItems(
  runs: readonly DraftRun[], priced: Priced, coils: ReadonlyMap<string, CoilRow>, changed: ReadonlySet<string>,
): RunItem[] {
  return runs.map((row) => ({
    row,
    run: row.strips.length > 0 ? (priced.runs.get(row.key) ?? null) : null,
    coil: coils.get(row.coil),
    changed: changed.has(row.key),
    problems: priced.broken.byRun.get(row.key) ?? NONE,
    unknown: priced.unknown.filter((p) => p.key === row.key),
  }))
}

export function groupRuns(items: readonly RunItem[]): RunGroup[] {
  const groups = new Map<string, RunGroup>()
  const setups = new Map<string, RunItem[]>()
  for (const item of items) {
    const { run, coil, row } = item
    const [grade, thickness_mm] = [run?.grade ?? coil?.grade ?? '', run?.thickness_mm ?? coil?.thickness_mm ?? null]
    const key = `${grade}|${thickness_mm}`
    let group = groups.get(key)
    if (!group) {
      group = { key, grade, thickness_mm, setups: [], runs: 0, kg: 0, loss: 0 }
      groups.set(key, group)
    }
    group.runs += 1
    group.kg += run?.consumed_kg ?? 0
    group.loss = group.loss === null || (run && tooWide(run)) ? null : group.loss + (run?.metal_cost ?? 0)
    const setup = run ? `${key}|${run.setup}` : row.key
    const same = setups.get(setup)
    if (same) same.push(item)
    else {
      const block = [item]
      setups.set(setup, block)
      group.setups.push(block)
    }
  }
  return [...groups.values()]
}
