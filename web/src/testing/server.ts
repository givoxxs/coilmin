import { vi } from 'vitest'
import type { Batch, BatchSummary, Session } from '../api/types'
import { demo } from '../fixtures/demo'

export type Call = { method: string; path: string; body: unknown }
type Answer = { status?: number; body: unknown }
type Handler = (call: Call) => Answer | Promise<Answer> | unknown

/** Marks an answer with a status other than 200. */
export const answer = (status: number, body: unknown): Answer => ({ status, body })
export const refuse = (status: number, code: string, params: object = {}): Answer =>
  answer(status, { error: { code, message: `English text for ${code}`, params } })
/** Throw this from a handler to act like a dead network. */
export const offline = new TypeError('Failed to fetch')

const isAnswer = (v: unknown): v is Answer => typeof v === 'object' && v !== null && 'status' in v && 'body' in v

/**
 * Stands in for the API: `fakeServer({'GET /batches': () => [...]})`. Returns the list of calls made, which grows.
 * A call without a handler answers 404, so a test notices requests it did not expect.
 */
export function fakeServer(handlers: Record<string, Handler>): Call[] {
  const calls: Call[] = []
  vi.stubGlobal('fetch', async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const path = url.replace(/^\/api/, '')
    const body: unknown = typeof init.body === 'string' ? JSON.parse(init.body) : (init.body ?? null)
    const call = { method, path, body }
    calls.push(call)
    const handler = handlers[`${method} ${path}`]
    const result = handler ? await handler(call) : refuse(404, 'no_handler')
    const { status = 200, body: data } = isAnswer(result) ? result : { body: result }
    return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
  })
  return calls
}

export const session: Session = {
  auth_required: false,
  signed_in: true,
  version: '1.0.0',
  limits: { upload_mb: 10, rows: 5000, max_seconds: 600 },
}

export function someBatch(change: Partial<Batch> = {}): Batch {
  return {
    id: 'b1',
    name: 'Week 52',
    rev: 1,
    created_at: '2026-12-21T08:00:00Z',
    updated_at: '2026-12-21T09:30:00Z',
    running_job: null,
    sample: false,
    settings: demo.settings,
    coils: [],
    orders: [],
    constraints: { forbidden: [], skip_coils: [], skip_orders: [] },
    actual: [],
    issues: [],
    plans: [],
    ...change,
  } as Batch
}

export function someSummary(change: Partial<BatchSummary> = {}): BatchSummary {
  return {
    id: 'b1',
    name: 'Week 52',
    created_at: '2026-12-21T08:00:00Z',
    updated_at: '2026-12-21T09:30:00Z',
    running_job: null,
    plans: 0,
    sample: false,
    coils: 12,
    orders: 34,
    grades: ['DC01'],
    latest: null,
    ...change,
  }
}
