import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type ApiError, asApiError } from '../../api/client'
import type { Batch, Check, Problem, RunRow, Totals, ViewOrder, ViewRun } from '../../api/types'
import { useRemote } from '../../lib/useRemote'
import { addRun, type Broken, changes, type DraftRun, matchRuns, reuse, sortProblems, startDraft, toRows } from './edits'
import { useSessionState } from './useSessionState'

const PAUSE_MS = 180 // between the last click and the question to the server
const STEPS_KEPT = 20

type Stored = { runs: readonly DraftRun[]; past: (readonly DraftRun[])[]; base: string }
const NOTHING: Stored | null = null

/** What the server says about the runs, sorted to where it belongs. */
export type Priced = {
  totals: Totals
  runs: ReadonlyMap<string, ViewRun> // by key of the run
  orders: ViewOrder[]
  problems: Problem[]
  broken: Broken
  unknown: { key: string; code: string; params: Record<string, string | number>; message: string }[]
}

export type Draft = {
  active: boolean
  outdated: boolean // `base` is no longer what the user began to change
  settled: boolean // `base` already is what the changes made of it: they are being saved, or have been
  runs: readonly DraftRun[] // the plan itself while nothing is changed
  changed: ReadonlySet<string>
  removed: number
  priced: Priced | null // null until the first answer; stays while the next one is on its way
  before: Totals | null // the unchanged runs on the data of today
  checking: boolean
  error: ApiError | null
  edit: (next: (runs: readonly DraftRun[]) => DraftRun[]) => void
  undo: (() => void) | null
  /** For a settled draft: ends it, or goes on with the runs that have no strips yet. */
  settle: () => void
  /** Throws the changes away and returns a function that brings them back. */
  discard: () => () => void
}

/** Back at the start there is nothing to save any more, and the draft ends. */
function isChanged(base: readonly RunRow[], runs: readonly DraftRun[]): boolean {
  const { keys, removed } = changes(base, runs)
  return keys.size > 0 || removed > 0
}

const sameRows = (a: readonly DraftRun[], b: readonly DraftRun[]) => JSON.stringify(toRows(a).rows) === JSON.stringify(toRows(b).rows)

export function sortCheck(check: Pick<Check, 'view' | 'run_problems'>, rows: readonly RunRow[], keys: readonly string[]): Priced {
  const { byKey, keyOf } = matchRuns(rows, keys, check)
  return {
    totals: check.view.totals,
    runs: byKey,
    orders: check.view.orders,
    problems: check.view.problems,
    broken: sortProblems(check.view.problems, keyOf, byKey),
    unknown: check.run_problems.map((p) => ({ ...p, key: keys[p.run] ?? '' })),
  }
}

/**
 * Changes made by hand to `base`, kept in this browser window until they are saved or thrown away, with the price and
 * the broken rules from the server after each step. `name` says whose changes these are; a component must not change it.
 */
export function useDraft({ name, batch, base, floorFrom }: {
  name: string
  batch: Batch
  base: readonly RunRow[]
  floorFrom: string | null
}): Draft {
  const [stored, keep] = useSessionState<Stored | null>(`draft.${name}`, NOTHING)
  const active = stored !== null
  const untouched = useMemo(() => startDraft(base), [base])
  const baseText = useMemo(() => JSON.stringify(base), [base])
  const runs = stored?.runs ?? untouched
  const [answer, setAnswer] = useState<{ runs: readonly DraftRun[]; rev: number; priced: Priced } | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const last = useRef<Priced | null>(null)
  const { id, rev } = batch

  const load = useCallback(
    async (signal: AbortSignal) => {
      const rows = toRows(startDraft(base)).rows
      // `rev`: the same runs cost something else once the data has changed
      return active ? { rev, totals: (await api.check(id, { runs: rows, floor_from: floorFrom }, signal)).view.totals } : null
    },
    [active, base, floorFrom, id, rev],
  )
  const { data: before } = useRemote(load)

  useEffect(() => {
    if (!stored) return undefined
    const { rows, keys } = toRows(stored.runs)
    const controller = new AbortController()
    const ask = async () => {
      try {
        const check = await api.check(id, { runs: rows, floor_from: floorFrom }, controller.signal)
        const priced = sortCheck(check, rows, keys)
        last.current = { ...priced, runs: reuse(last.current?.runs ?? new Map(), priced.runs) }
        setAnswer({ runs: stored.runs, rev, priced: last.current })
        setError(null)
      } catch (e) {
        if (!controller.signal.aborted) setError(asApiError(e))
      }
    }
    const timer = setTimeout(ask, PAUSE_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [stored, id, rev, floorFrom])

  const edit = useCallback<Draft['edit']>(
    (next) =>
      keep((old) => {
        const now = old?.runs ?? untouched
        const after = next(now)
        const from = old?.base ?? baseText
        return isChanged(JSON.parse(from), after)
          ? { runs: after, past: [...(old?.past ?? []), now].slice(-STEPS_KEPT), base: from }
          : undefined
      }),
    [keep, untouched, baseText],
  )
  const undo = useCallback(
    () =>
      keep((old) => {
        const back = old?.past.at(-1)
        return old && back && isChanged(JSON.parse(old.base), back) ? { ...old, runs: back, past: old.past.slice(0, -1) } : undefined
      }),
    [keep],
  )
  const settle = useCallback(
    () =>
      keep((old) => {
        const empty = old?.runs.filter((run) => run.strips.length === 0) ?? []
        if (empty.length === 0) return undefined
        return { runs: empty.reduce((all, { coil }) => addRun(all, coil).runs, startDraft(base)), past: [], base: baseText }
      }),
    [keep, base, baseText],
  )
  const discard = () => {
    keep(() => undefined)
    setAnswer(null)
    return () => keep(() => stored ?? undefined)
  }

  const moved = stored !== null && stored.base !== baseText
  const settled = useMemo(() => moved && sameRows(startDraft(base), runs), [moved, base, runs])
  // the keys of the runs count from the plan the user began with
  const from = stored?.base
  const { keys, removed } = useMemo(
    () => (from === undefined ? { keys: new Set<string>(), removed: 0 } : changes(JSON.parse(from), runs)),
    [from, runs],
  )
  return {
    active,
    outdated: moved && !settled,
    settled,
    runs,
    changed: keys,
    removed,
    priced: active && answer ? answer.priced : null,
    before: before?.totals ?? null,
    checking: active && !error && (answer?.runs !== stored.runs || answer.rev !== rev),
    error: active ? error : null,
    edit,
    undo: stored && stored.past.length > 0 ? undo : null,
    settle,
    discard,
  }
}
