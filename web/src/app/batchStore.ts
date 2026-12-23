import { api, type ApiError, asApiError } from '../api/client'
import type { Batch, BatchPatch } from '../api/types'

/**
 * What to change. Every field is replaced as a whole, so when the new value builds on the old one pass a function:
 * `save((b) => ({coils: b.coils.filter(...)}))`. It always sees the newest state, also while an earlier change is on its way.
 */
export type Change = BatchPatch | ((batch: Batch) => BatchPatch)
export type PatchField = keyof BatchPatch

export type SaveResult = { ok: true; batch: Batch } | { ok: false; error: ApiError }
export type Save = (change: Change) => Promise<SaveResult>

/** Somebody else saved the same fields; the user decides which version stays. */
export type Conflict = { fields: PatchField[]; choose: (mine: boolean) => void }

export type BatchState = {
  batch: Batch | null // including changes that are still being saved
  error: ApiError | null // the batch could not be loaded
  saving: boolean
  waiting: boolean // a change cannot reach the server now and is tried again
  conflict: Conflict | null
}

type Waiting = { change: Change; done: (result: SaveResult) => void }

export const RETRY_MS = 4000

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)
/** The network is down, or the session ran out and the login dialog is open: the change is not lost, only late. */
const unreachable = (e: ApiError) => e.code === 'offline' || e.status === 401
const patchFor = (change: Change, batch: Batch) => (typeof change === 'function' ? change(batch) : change)

/**
 * One batch as the server has it plus a queue of changes on their way there. Changes show at once and are sent one after
 * the other, each with the `rev` the previous answer brought, so quick typing never collides with itself.
 */
export class BatchStore {
  private saved: Batch | null = null
  private queue: Waiting[] = []
  private state: BatchState = { batch: null, error: null, saving: false, waiting: false, conflict: null }
  private listeners = new Set<() => void>()
  private working = false

  private readonly id: string
  private readonly onMerged: () => void

  constructor(id: string, onMerged: () => void = () => {}) {
    this.id = id
    this.onMerged = onMerged
  }

  getState = (): BatchState => this.state

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  load = async (): Promise<void> => {
    try {
      this.accept(await api.batch(this.id))
      this.show({ error: null })
    } catch (e) {
      // a failed refresh of a batch that is already on screen changes nothing
      if (!this.saved) this.show({ error: asApiError(e) })
    }
  }

  save: Save = (change) =>
    new Promise((done) => {
      this.queue.push({ change, done })
      this.show({ saving: true })
      if (!this.working) void this.work()
    })

  private async work(): Promise<void> {
    this.working = true
    for (let next = this.queue[0]; next; next = this.queue[0]) {
      const result = await this.send(next.change)
      if (!result) continue // try the same change again
      this.queue.shift()
      if (!result.ok && result.error.code === 'stale_rev') {
        // the user took the other version: later changes were made to the one that is gone now
        for (const dropped of this.queue.splice(0)) dropped.done(result)
      }
      // only now, without the change in the queue: it must not be applied again on top of the answer that contains it
      this.show({ saving: this.queue.length > 0, waiting: false })
      next.done(result)
    }
    this.working = false
  }

  /** null: not decided yet, send it once more. */
  private async send(change: Change): Promise<SaveResult | null> {
    const base = this.saved
    if (!base) throw new Error('save before the batch was loaded')
    const patch = patchFor(change, base)
    try {
      this.saved = await api.patchBatch(this.id, base.rev, patch)
      return { ok: true, batch: this.saved }
    } catch (e) {
      const error = asApiError(e)
      if (unreachable(error)) return this.waitAWhile()
      if (error.code === 'stale_rev') return this.settle(patch, base, error)
      return { ok: false, error }
    }
  }

  private async waitAWhile(): Promise<null> {
    this.show({ waiting: true })
    await new Promise((resolve) => setTimeout(resolve, RETRY_MS))
    return null
  }

  private async settle(patch: BatchPatch, base: Batch, stale: ApiError): Promise<SaveResult | null> {
    let theirs: Batch
    try {
      theirs = await api.batch(this.id)
    } catch (e) {
      const error = asApiError(e)
      return unreachable(error) ? this.waitAWhile() : { ok: false, error }
    }
    const fields = (Object.keys(patch) as PatchField[]).filter(
      (field) => !same(theirs[field], base[field]) && !same(theirs[field], patch[field]),
    )
    if (fields.length > 0) {
      const mine = await new Promise<boolean>((choose) => this.show({ conflict: { fields, choose } }))
      this.saved = theirs
      this.show({ conflict: null })
      if (!mine) return { ok: false, error: stale }
      // send exactly what the user saw, not the change applied to the other version
      const waiting = this.queue[0]
      if (waiting) waiting.change = patch
      return null
    }
    this.saved = theirs
    this.onMerged()
    return null
  }

  private accept(batch: Batch): void {
    // an answer that was overtaken by a save must not bring back the older state
    if (!this.saved || batch.rev >= this.saved.rev) this.saved = batch
    this.show({})
  }

  private show(change: Partial<BatchState>): void {
    let batch = this.saved
    if (batch) for (const { change: waiting } of this.queue) batch = { ...batch, ...patchFor(waiting, batch) }
    this.state = { ...this.state, ...change, batch }
    for (const listener of this.listeners) listener()
  }
}
