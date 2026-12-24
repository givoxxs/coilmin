import { useCallback, useSyncExternalStore } from 'react'
import type { Batch, BatchPatch, Constraints, ImportKind, Settings } from '../../api/types'
import type { Save, SaveResult } from '../../app/batchStore'
import { useToast } from '../../components/Toast'
import { useI18n } from '../../i18n'

/** One change of the user: what it did, and the touched parts of the batch before and after. */
export type Step = { text: string; before: BatchPatch; after: BatchPatch }

/** Rows of a file that an import could not take over. The list lacks them until somebody looks after them. */
export type LeftOut = { id: number; kind: ImportKind; text: string; step: Step }

/** What an import has done to a list. `ids` are the coils or orders it took from the file; what was run has no names. */
export type Imported = { kind: ImportKind; ids: readonly string[]; replaced: boolean; leftOut: string | null }

/** `settledBy`: a later import has made up for it. Taking that one back brings the note back as well. */
type Note = LeftOut & { ids: readonly string[]; settledBy?: Step }

const MOST = 50

class History {
  private steps: readonly Step[] = []
  private notes: readonly Note[] = []
  private shown: readonly LeftOut[] = []
  private count = 0
  private readonly listeners = new Set<() => void>()

  last = (): Step | undefined => this.steps.at(-1)
  leftOut = (): readonly LeftOut[] => this.shown
  has = (step: Step): boolean => this.steps.includes(step)
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }
  add(step: Step): void {
    this.set([...this.steps, step].slice(-MOST))
  }
  drop(step: Step): void {
    const notes = this.notes.filter((n) => n.step !== step)
    this.set(this.steps.filter((s) => s !== step), notes.map((n) => (n.settledBy === step ? { ...n, settledBy: undefined } : n)))
  }
  /**
   * What an earlier import has left out counts no more once the whole list is replaced, or the same file comes again. A file
   * with other rows makes up for nothing.
   */
  imported(step: Step, { kind, ids, replaced, leftOut }: Imported): void {
    const now = new Set(ids)
    const again = (n: Note) => n.kind === kind && (replaced || (n.ids.length > 0 && n.ids.every((id) => now.has(id))))
    const notes = this.notes.map((n) => (!n.settledBy && again(n) ? { ...n, settledBy: step } : n))
    this.set(this.steps, leftOut === null ? notes : [...notes, { id: ++this.count, kind, text: leftOut, step, ids }])
  }
  close = ({ id }: LeftOut): void => this.set(this.steps, this.notes.filter((n) => n.id !== id))
  private set(steps: readonly Step[], notes = this.notes): void {
    this.steps = steps
    this.notes = notes
    this.shown = notes.filter((n) => !n.settledBy)
    for (const listener of this.listeners) listener()
  }
}

// per batch and for as long as the page is open, so that undo still works after a look at another tab
const histories = new Map<string, History>()

function historyOf(batch: string): History {
  let history = histories.get(batch)
  if (!history) histories.set(batch, (history = new History()))
  return history
}

type ApplyOptions = {
  announce?: boolean | string
  /** For a list from a file; `leftOut` reminds of the rows that are missing. */
  imported?: Imported
}

export type Changes = {
  /**
   * Saves a change and remembers how to take it back. `text` says what was done; `announce` shows it, or a text of its own,
   * with an undo button.
   */
  apply: (text: string, change: (batch: Batch) => BatchPatch, options?: ApplyOptions) => Promise<SaveResult>
  undo: (step?: Step) => void
  last: Step | undefined
  leftOut: readonly LeftOut[]
  has: (step: Step) => boolean
  close: (note: LeftOut) => void
}

export function useChanges(batch: string, save: Save): Changes {
  const { t } = useI18n()
  const toast = useToast()
  const history = historyOf(batch)
  const last = useSyncExternalStore(history.subscribe, history.last)
  const leftOut = useSyncExternalStore(history.subscribe, history.leftOut)

  const undo = useCallback(
    (step = history.last()) => {
      if (!step || !history.has(step)) return // taken back already
      history.drop(step)
      let nothing = false
      void save((b) => {
        const back = revert(b, step)
        nothing = Object.keys(back).length === 0
        return back
      })
      // `save` has already worked out what the change comes to
      if (nothing) toast({ tone: 'warning', text: t('data.undoTooLate', { what: step.text }) })
      else toast({ text: t('data.undone', { what: step.text }) })
    },
    [history, save, toast, t],
  )
  const apply = useCallback<Changes['apply']>(
    async (text, change, { announce = false, imported } = {}) => {
      const step: Step = { text, before: {}, after: {} }
      history.add(step)
      const result = await save((b) => {
        // called again when somebody else saved in between; the last call is the one that counts
        step.after = change(b)
        step.before = pick(b, step.after)
        return step.after
      })
      if (!result.ok) {
        history.drop(step)
        return result
      }
      step.after = pick(result.batch, step.after) // as the server has stored it
      if (imported) history.imported(step, imported)
      if (announce) {
        toast({
          tone: imported?.leftOut ? 'warning' : 'done',
          text: announce === true ? text : announce,
          action: { label: t('do.undo'), run: () => undo(step) },
        })
      }
      return result
    },
    [history, save, toast, t, undo],
  )
  return { apply, undo, last, leftOut, has: history.has, close: history.close }
}

function pick(batch: Batch, like: BatchPatch): BatchPatch {
  return Object.fromEntries((Object.keys(like) as (keyof BatchPatch)[]).map((field) => [field, batch[field]]))
}

/** Equal content; the server sends the fields of a row in an order of its own. */
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (typeof a !== 'object' || typeof b !== 'object' || !a || !b) return false
  const [mine, theirs] = [Object.entries(a), new Map(Object.entries(b))]
  return mine.length === theirs.size && mine.every(([key, value]) => theirs.has(key) && same(value, theirs.get(key)))
}

/** The patch that takes a change back but leaves alone what was changed again since, by whomever. */
export function revert(now: Batch, { before, after }: Pick<Step, 'before' | 'after'>): BatchPatch {
  const back: BatchPatch = {}
  if (before.coils && after.coils) back.coils = revertRows(now.coils, before.coils, after.coils)
  if (before.orders && after.orders) back.orders = revertRows(now.orders, before.orders, after.orders)
  if (before.constraints && after.constraints) {
    back.constraints = revertConstraints(now.constraints, before.constraints, after.constraints)
  }
  if (before.actual && same(now.actual, after.actual)) back.actual = before.actual
  if (before.settings && after.settings) back.settings = revertSettings(now.settings, before.settings, after.settings)
  const fields = Object.keys(back) as (keyof BatchPatch)[]
  return Object.fromEntries(fields.filter((field) => !same(back[field], now[field])).map((field) => [field, back[field]]))
}

function revertSettings(now: Settings, before: Settings, after: Settings): Settings {
  const fields = (Object.keys(before) as (keyof Settings)[]).filter(
    (field) => !same(before[field], after[field]) && same(now[field], after[field]),
  )
  const back: Settings = { ...now, ...Object.fromEntries(fields.map((field) => [field, before[field]])) }
  if (before.currency === after.currency) return back
  // an amount means nothing in another currency: both go back with it, changed again or not, or stay with it
  const { price_per_kg, line_cost_per_hour } = now.currency === after.currency ? before : now
  return { ...back, price_per_kg, line_cost_per_hour }
}

function revertRows<Row extends { id: string }>(now: readonly Row[], before: readonly Row[], after: readonly Row[]): Row[] {
  if (same(now, after)) return [...before]
  const [was, became] = [new Map(before.map((r) => [r.id, r])), new Map(after.map((r) => [r.id, r]))]
  const rows = now.flatMap((row) => {
    if (!same(row, became.get(row.id))) return [row] // new, or changed again
    const old = was.get(row.id)
    return old ? [old] : []
  })
  const there = new Set(now.map((r) => r.id))
  for (const [at, row] of before.entries()) if (!became.has(row.id) && !there.has(row.id)) rows.splice(at, 0, row)
  return rows
}

function revertList<T>(now: readonly T[], before: readonly T[], after: readonly T[]): T[] {
  const has = (list: readonly T[], item: T) => list.some((x) => same(x, item))
  const kept = now.filter((x) => has(before, x) || !has(after, x))
  return [...kept, ...before.filter((x) => !has(after, x) && !has(now, x))]
}

function revertConstraints(now: Constraints, before: Constraints, after: Constraints): Constraints {
  if (same(now, after)) return before
  return {
    forbidden: revertList(now.forbidden, before.forbidden, after.forbidden),
    skip_coils: revertList(now.skip_coils, before.skip_coils, after.skip_coils),
    skip_orders: revertList(now.skip_orders, before.skip_orders, after.skip_orders),
  }
}
