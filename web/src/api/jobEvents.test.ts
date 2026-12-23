import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { connection, fakeEvents, FakeSource } from '../testing/eventSource'
import { fakeServer, offline, refuse } from '../testing/server'
import { followJob } from './jobEvents'
import type { JobEvent } from './types'

const queued: JobEvent = { type: 'queued', position: 1 }
const started: JobEvent = { type: 'started', seconds: 60 }
const progress = (seconds: number): JobEvent => ({ type: 'progress', seconds, phase: 'floor', cost: 100, floor: seconds })
const result: JobEvent = { type: 'result', plan_id: 'p1', stopped: 'time' }

beforeEach(() => {
  vi.useFakeTimers()
  fakeEvents()
})
afterEach(() => {
  vi.useRealTimers()
})

function follow() {
  const events: JobEvent[] = []
  const connected: boolean[] = []
  const stop = followJob('j1', { onEvent: (e) => events.push(e), onConnection: (c) => connected.push(c) })
  return { events, connected, stop }
}

describe('followJob', () => {
  it('passes the events on and closes the connection after the result', () => {
    const { events } = follow()
    connection(0).send(queued, started, progress(1), result, progress(2))
    expect(events).toEqual([queued, started, progress(1), result])
    expect(connection(0).closed).toBe(true)
  })

  it('reports each event once although the server repeats them after a dropped connection', async () => {
    fakeServer({ 'GET /jobs/j1': () => ({ id: 'j1', state: 'running', plan_id: null, error: null }) })
    const { events, connected } = follow()
    connection(0).onopen?.()
    connection(0).send(queued, started, progress(1))
    connection(0).onerror?.()
    await vi.advanceTimersByTimeAsync(1000)
    connection(1).onopen?.()
    connection(1).send(queued, started, progress(1), progress(2), result)
    expect(events).toEqual([queued, started, progress(1), progress(2), result])
    expect(connected).toEqual([true, false, true])
  })

  it('keeps trying while the server is away or the session has run out', async () => {
    const answers = [() => Promise.reject(offline), () => refuse(401, 'login_required'), () => ({ state: 'running' })]
    fakeServer({ 'GET /jobs/j1': () => answers.shift()?.() })
    const { events } = follow()
    for (let n = 0; n < 3; n += 1) {
      connection(n).onerror?.()
      await vi.advanceTimersByTimeAsync(15_000)
    }
    connection(3).send(result)
    expect(events).toEqual([result])
  })

  it('finds the plan of a job that ended while nobody was listening', async () => {
    fakeServer({
      'GET /jobs/j1': () => ({ id: 'j1', state: 'done', plan_id: 'p1', error: null }),
      'GET /plans/p1': () => ({ id: 'p1', stopped: 'proven' }),
    })
    const { events } = follow()
    connection(0).onerror?.()
    await vi.advanceTimersByTimeAsync(1000)
    expect(events).toEqual([{ type: 'result', plan_id: 'p1', stopped: 'proven' }])
    expect(FakeSource.all).toHaveLength(1)
  })

  it.each([
    [() => ({ state: 'failed', plan_id: null, error: { code: 'out_of_memory', message: 'x' } }), 'out_of_memory'],
    [() => refuse(404, 'job_not_found'), 'job_lost'],
  ])('ends with an error when the job has failed or is gone', async (job, code) => {
    fakeServer({ 'GET /jobs/j1': job })
    const { events } = follow()
    connection(0).onerror?.()
    await vi.advanceTimersByTimeAsync(1000)
    expect(events).toMatchObject([{ type: 'error', code }])
  })

  it('says nothing more once stopped', async () => {
    const calls = fakeServer({})
    const { events, stop } = follow()
    connection(0).onerror?.()
    stop()
    await vi.advanceTimersByTimeAsync(60_000)
    connection(0).send(progress(1))
    expect(events).toEqual([])
    expect(calls).toEqual([])
  })
})
