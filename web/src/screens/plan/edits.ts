import type { Check, Problem, RunRow, ViewRun } from '../../api/types'

/** A run while somebody changes the plan by hand. `key` stays the same whatever happens to the runs around it. */
export type DraftRun = RunRow & { key: string }

export function startDraft(runs: readonly RunRow[]): DraftRun[] {
  return runs.map((run, i) => ({ ...run, key: `p${i}` }))
}

const change = (runs: readonly DraftRun[], key: string, next: (run: DraftRun) => DraftRun): DraftRun[] =>
  runs.map((run) => (run.key === key ? next(run) : run))

/** Strips of one order side by side; 0 takes the order out of the run, an order that is not in it yet is added. */
export function setCount(runs: readonly DraftRun[], key: string, order: string, count: number): DraftRun[] {
  const wanted = Math.max(0, Math.min(500, Math.round(count)))
  return change(runs, key, (run) => {
    const known = run.strips.some((s) => s.order === order)
    const strips = known
      ? run.strips.map((s) => (s.order === order ? { order, count: wanted } : s))
      : [...run.strips, { order, count: wanted }]
    return { ...run, strips: strips.filter((s) => s.count > 0) }
  })
}

/** null: the whole coil */
export const setConsumed = (runs: readonly DraftRun[], key: string, consumed_kg: number | null): DraftRun[] =>
  change(runs, key, (run) => ({ ...run, consumed_kg }))

export const setLeftover = (runs: readonly DraftRun[], key: string, keep_remnant: boolean): DraftRun[] =>
  change(runs, key, (run) => ({ ...run, keep_remnant }))

export const removeRun = (runs: readonly DraftRun[], key: string): DraftRun[] => runs.filter((run) => run.key !== key)

export function addRun(runs: readonly DraftRun[], coil: string): { runs: DraftRun[]; key: string } {
  const numbers = runs.map((run) => (run.key.startsWith('n') ? Number(run.key.slice(1)) : 0))
  const key = `n${Math.max(0, ...numbers) + 1}`
  return { runs: [...runs, { key, coil, strips: [], consumed_kg: null, keep_remnant: false }], key }
}

const content = (run: RunRow) =>
  JSON.stringify([
    run.coil,
    run.strips.map((s) => [s.order, s.count]).toSorted(([a], [b]) => String(a).localeCompare(String(b))),
    run.consumed_kg,
    run.keep_remnant,
  ])

/** Runs that are new or differ from the plan the draft started from, and how many of its runs are gone. */
export function changes(base: readonly RunRow[], draft: readonly DraftRun[]): { keys: Set<string>; removed: number } {
  const before = new Map(startDraft(base).map((run) => [run.key, content(run)]))
  const keys = new Set(draft.filter((run) => before.get(run.key) !== content(run)).map((run) => run.key))
  const left = new Set(draft.map((run) => run.key))
  return { keys, removed: [...before.keys()].filter((key) => !left.has(key)).length }
}

/** What is sent: a coil without any strip is not a run yet. `keys[i]` belongs to `rows[i]`. */
export function toRows(runs: readonly DraftRun[]): { rows: RunRow[]; keys: string[] } {
  const filled = runs.filter((run) => run.strips.length > 0)
  return {
    keys: filled.map((run) => run.key),
    rows: filled.map(({ coil, strips, consumed_kg, keep_remnant }) => ({ coil, strips, consumed_kg, keep_remnant })),
  }
}

/**
 * Which picture belongs to which run. The server leaves out runs it cannot express (unknown coil, no known order), so
 * its list can be shorter than the one that was sent; "run 3" in its messages counts the ones that are left.
 */
export function matchRuns(rows: readonly RunRow[], keys: readonly string[], check: Pick<Check, 'view' | 'run_problems'>): {
  byKey: Map<string, ViewRun>
  keyOf: string[] // view run number - 1 to key
} {
  const noCoil = new Set<number>()
  const unknown = new Map<number, Set<string>>()
  for (const p of check.run_problems) {
    if (p.code === 'run_unknown_coil') noCoil.add(p.run)
    if (p.code === 'run_unknown_order') unknown.set(p.run, (unknown.get(p.run) ?? new Set()).add(String(p.params.order)))
  }
  const keyOf = keys.filter((_, i) => !noCoil.has(i) && rows[i]?.strips.some((s) => !unknown.get(i)?.has(s.order)))
  const byKey = new Map<string, ViewRun>()
  for (const [i, key] of keyOf.entries()) {
    const run = check.view.runs[i]
    if (run) byKey.set(key, run)
  }
  return { byKey, keyOf }
}

export type Broken = { byRun: Map<string, Problem[]>; byOrder: Map<string, Problem[]> }

const add = (to: Map<string, Problem[]>, key: string, p: Problem) => to.set(key, [...(to.get(key) ?? []), p])

/** Sorts broken rules to the runs and orders they are about. A problem of a coil belongs to all its runs. */
export function sortProblems(problems: readonly Problem[], keyOf: readonly string[], byKey: ReadonlyMap<string, ViewRun>): Broken {
  const byRun = new Map<string, Problem[]>()
  const byOrder = new Map<string, Problem[]>()
  for (const p of problems) {
    const run = /^run (\d+)/.exec(p.where)
    const [, scope, id = ''] = /^(coil|order) (.+)$/.exec(p.where) ?? []
    const key = run && keyOf[Number(run[1]) - 1]
    if (key) add(byRun, key, p)
    else if (scope === 'order') add(byOrder, id, p)
    else if (scope === 'coil') for (const [k, r] of byKey) if (r.coil === id) add(byRun, k, p)
  }
  return { byRun, byOrder }
}

/** Keeps the old object of every run that has not changed, so that only the others are drawn again. */
export function reuse(old: ReadonlyMap<string, ViewRun>, now: ReadonlyMap<string, ViewRun>): Map<string, ViewRun> {
  return new Map(
    [...now].map(([key, run]) => {
      const before = old.get(key)
      return [key, before && JSON.stringify(before) === JSON.stringify(run) ? before : run]
    }),
  )
}
