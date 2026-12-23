import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Batch, BatchPatch, CoilRow } from '../api/types'
import { type Call, fakeServer, offline, refuse, someBatch } from '../testing/server'
import { BatchStore, RETRY_MS } from './batchStore'

afterEach(() => {
  vi.useRealTimers()
})

const coil = (id: string) => ({ id }) as CoilRow

/** A server that keeps one batch and checks `rev` like the real one. */
function server(first: Batch = someBatch()) {
  const kept = { batch: first, down: false }
  const calls = fakeServer({
    'GET /batches/b1': () => kept.batch,
    'PATCH /batches/b1': async ({ body }: Call) => {
      if (kept.down) throw offline
      const { rev, ...patch } = body as BatchPatch & { rev: number }
      if (rev !== kept.batch.rev) return refuse(409, 'stale_rev')
      kept.batch = { ...kept.batch, ...patch, rev: rev + 1 }
      return kept.batch
    },
  })
  const someoneElse = (patch: BatchPatch) => {
    kept.batch = { ...kept.batch, ...patch, rev: kept.batch.rev + 1 }
  }
  return { kept, calls, someoneElse, patches: () => calls.filter((c) => c.method === 'PATCH').map((c) => c.body) }
}

async function loaded(onMerged?: () => void) {
  const store = new BatchStore('b1', onMerged)
  await store.load()
  return store
}

describe('BatchStore', () => {
  it('shows a change at once and sends quick changes one after the other', async () => {
    const { kept, patches } = server()
    const store = await loaded()
    const first = store.save((b) => ({ coils: [...b.coils, coil('A')] }))
    const second = store.save((b) => ({ coils: [...b.coils, coil('B')] }))
    expect(store.getState().batch?.coils.map((c) => c.id)).toEqual(['A', 'B'])
    expect(store.getState().saving).toBe(true)
    expect((await first).ok && (await second).ok).toBe(true)
    expect(patches()).toMatchObject([{ rev: 1 }, { rev: 2 }])
    expect(kept.batch.coils.map((c) => c.id)).toEqual(['A', 'B'])
    expect(store.getState()).toMatchObject({ saving: false, batch: { rev: 3 } })
  })

  it('never shows a change twice, not even while the answer comes in', async () => {
    server()
    const store = await loaded()
    const shown: string[] = []
    store.subscribe(() => shown.push((store.getState().batch?.coils ?? []).map((c) => c.id).join()))
    await store.save((b) => ({ coils: [...b.coils, coil('A')] }))
    expect(new Set(shown)).toEqual(new Set(['A']))
  })

  it('takes back a change the server refuses and hands out the reason', async () => {
    fakeServer({
      'GET /batches/b1': () => someBatch(),
      'PATCH /batches/b1': () => refuse(422, 'validation_failed', { fields: [{ path: 'name', message: 'x' }] }),
    })
    const store = await loaded()
    const saving = store.save({ name: '' })
    expect(store.getState().batch?.name).toBe('')
    expect(await saving).toMatchObject({ ok: false, error: { code: 'validation_failed' } })
    expect(store.getState().batch?.name).toBe('Week 52')
  })

  it('merges by itself when somebody else changed something different', async () => {
    const { kept, someoneElse } = server()
    const merged = vi.fn()
    const store = await loaded(merged)
    someoneElse({ name: 'Renamed' })
    expect((await store.save({ coils: [coil('A')] })).ok).toBe(true)
    expect(kept.batch).toMatchObject({ name: 'Renamed', coils: [{ id: 'A' }] })
    expect(store.getState().batch?.name).toBe('Renamed')
    expect(merged).toHaveBeenCalledOnce()
  })

  it('asks when both changed the same, and keeps mine if I say so', async () => {
    const { kept, someoneElse } = server()
    const store = await loaded()
    someoneElse({ coils: [coil('THEIRS')] })
    const saving = store.save((b) => ({ coils: [...b.coils, coil('MINE')] }))
    await vi.waitFor(() => expect(store.getState().conflict?.fields).toEqual(['coils']))
    store.getState().conflict?.choose(true)
    expect((await saving).ok).toBe(true)
    expect(kept.batch.coils).toEqual([{ id: 'MINE' }])
    expect(store.getState().conflict).toBeNull()
  })

  it('drops my change and those built on it when the other version wins', async () => {
    const { kept, someoneElse } = server()
    const store = await loaded()
    someoneElse({ coils: [coil('THEIRS')] })
    const first = store.save({ coils: [coil('MINE')] })
    const second = store.save((b) => ({ coils: [...b.coils, coil('MORE')] }))
    await vi.waitFor(() => expect(store.getState().conflict).not.toBeNull())
    store.getState().conflict?.choose(false)
    expect([(await first).ok, (await second).ok]).toEqual([false, false])
    expect(kept.batch.coils).toEqual([{ id: 'THEIRS' }])
    expect(store.getState().batch?.coils).toEqual([{ id: 'THEIRS' }])
  })

  it('holds a change while the server is away and sends it later', async () => {
    vi.useFakeTimers()
    const { kept } = server()
    const store = await loaded()
    kept.down = true
    const saving = store.save({ name: 'Late' })
    await vi.advanceTimersByTimeAsync(10)
    expect(store.getState()).toMatchObject({ waiting: true, saving: true, batch: { name: 'Late' } })
    kept.down = false
    await vi.advanceTimersByTimeAsync(RETRY_MS)
    expect((await saving).ok).toBe(true)
    expect(kept.batch.name).toBe('Late')
    expect(store.getState().waiting).toBe(false)
  })

  it('does not go back to an older state when a slow answer arrives late', async () => {
    const { kept } = server()
    const store = await loaded()
    const old = kept.batch
    await store.save({ name: 'New' })
    kept.batch = old
    await store.load()
    expect(store.getState().batch?.name).toBe('New')
  })

  it('reports a batch that cannot be loaded, but not a failed refresh', async () => {
    fakeServer({ 'GET /batches/b1': () => refuse(404, 'batch_not_found') })
    const store = await loaded()
    expect(store.getState()).toMatchObject({ batch: null, error: { status: 404 } })
    server()
    await store.load()
    fakeServer({})
    await store.load()
    expect(store.getState()).toMatchObject({ batch: { name: 'Week 52' }, error: null })
  })
})
