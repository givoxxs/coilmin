import type {
  Advice, Batch, BatchPatch, BatchSummary, Check, ImportKind, Inspection, Job, Lang, Line, Plan, ReadOptions, ReadResult,
  RunRow, Session, Settings, WeightUnit, WidthUnit,
} from './types'

export type FieldError = { path: string; message: string }

/**
 * Every failed call throws one of these. `code` is the server's code or, when there was no usable answer,
 * `offline` (no connection) or `bad_answer` (something other than Coilmin replied).
 */
export class ApiError extends Error {
  readonly code: string
  readonly status: number // 0: no answer
  readonly params: Record<string, unknown>

  constructor(code: string, status: number, message: string, params: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.params = params
  }

  /** Which fields the server refused (422), e.g. {path: "coils.3.width_mm", message: "..."}. */
  get fields(): FieldError[] {
    const f = this.params.fields
    return Array.isArray(f) ? (f as FieldError[]) : []
  }
}

/** Anything thrown by a call, as an ApiError. */
export function asApiError(e: unknown): ApiError {
  return e instanceof ApiError ? e : new ApiError('bad_answer', 0, e instanceof Error ? e.message : String(e))
}

let onSignedOut: () => void = () => {}

/** The app shell listens here to show the login screen when a session has run out. */
export function whenSignedOut(listener: () => void): void {
  onSignedOut = listener
}

type Options = { body?: unknown; form?: FormData; signal?: AbortSignal }

async function call<T>(method: string, path: string, { body, form, signal }: Options = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: form ?? (body === undefined ? undefined : JSON.stringify(body)),
    })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ApiError('offline', 0, 'No connection to the Coilmin server')
  }
  const text = await response.text()
  let data: unknown
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    throw new ApiError('bad_answer', response.status, `Unexpected answer from the server (${response.status})`)
  }
  if (response.ok) return data as T
  const error = (data as { error?: { code?: string; message?: string; params?: Record<string, unknown> } } | null)?.error
  if (response.status === 401 && path !== '/login') onSignedOut()
  if (!error?.code) {
    throw new ApiError('bad_answer', response.status, `Unexpected answer from the server (${response.status})`)
  }
  throw new ApiError(error.code, response.status, error.message ?? error.code, error.params)
}

const id = encodeURIComponent

export type SearchHit = {
  kind: 'batch' | 'plan' | 'orders' | 'coils'
  batch: string
  name: string
  id: string
  label: string
}

export const api = {
  search: (query: string, exclude: string | undefined, offset: number, signal: AbortSignal) =>
    call<SearchHit[]>('POST', '/search', { body: { query, exclude, offset }, signal }),
  session: (signal?: AbortSignal) => call<Session>('GET', '/session', { signal }),
  login: (password: string) => call<unknown>('POST', '/login', { body: { password } }),
  logout: () => call<unknown>('POST', '/logout'),

  lines: (signal?: AbortSignal) => call<Line[]>('GET', '/lines', { signal }),
  createLine: (settings: Settings) => call<Line>('POST', '/lines', { body: { settings } }),
  updateLine: (line: string, settings: Settings) => call<Line>('PUT', `/lines/${id(line)}`, { body: { settings } }),
  deleteLine: (line: string) => call<unknown>('DELETE', `/lines/${id(line)}`),

  batches: (signal?: AbortSignal) => call<BatchSummary[]>('GET', '/batches', { signal }),
  createBatch: (batch: { name: string; line_id?: string; settings?: Settings; sample?: 'metric' | 'inch'; lang?: Lang }) =>
    call<Batch>('POST', '/batches', { body: batch }),
  batch: (batch: string, signal?: AbortSignal) => call<Batch>('GET', `/batches/${id(batch)}`, { signal }),
  patchBatch: (batch: string, rev: number, patch: BatchPatch) =>
    call<Batch>('PATCH', `/batches/${id(batch)}`, { body: { rev, ...patch } }),
  duplicateBatch: (batch: string) => call<Batch>('POST', `/batches/${id(batch)}/duplicate`),
  deleteBatch: (batch: string) => call<unknown>('DELETE', `/batches/${id(batch)}`),

  inspectImport(file: File, kind: ImportKind, sheet?: string | null): Promise<Inspection> {
    const form = new FormData()
    form.set('file', file)
    form.set('kind', kind)
    if (sheet) form.set('sheet', sheet)
    return call<Inspection>('POST', '/import/inspect', { form })
  },
  readImport<K extends ImportKind>(file: File, options: ReadOptions<K>): Promise<ReadResult<K>> {
    const form = new FormData()
    form.set('file', file)
    form.set('options', JSON.stringify(options))
    return call<ReadResult<K>>('POST', '/import/read', { form })
  },

  solve: (batch: string, request: { seconds: number; locked: RunRow[]; start_plan: string | null; name: string }) =>
    call<{ job: string }>('POST', `/batches/${id(batch)}/solve`, { body: request }),
  job: (job: string, signal?: AbortSignal) => call<Job>('GET', `/jobs/${id(job)}`, { signal }),
  stopJob: (job: string) => call<unknown>('POST', `/jobs/${id(job)}/stop`),

  plan: (plan: string, signal?: AbortSignal) => call<Plan>('GET', `/plans/${id(plan)}`, { signal }),
  renamePlan: (plan: string, name: string) => call<unknown>('PATCH', `/plans/${id(plan)}`, { body: { name } }),
  deletePlan: (plan: string) => call<unknown>('DELETE', `/plans/${id(plan)}`),
  check: (batch: string, request: { runs: RunRow[]; floor_from: string | null }, signal?: AbortSignal) =>
    call<Check>('POST', `/batches/${id(batch)}/check`, { body: request, signal }),
  storePlan: (batch: string, request: { name: string; runs: RunRow[]; floor_from: string | null }) =>
    call<Plan>('POST', `/batches/${id(batch)}/plans`, { body: request }),
  advice: (batch: string, step_mm: number, signal?: AbortSignal) =>
    call<Advice[]>('POST', `/batches/${id(batch)}/advice`, { body: { step_mm }, signal }),
}

/** Addresses for plain links: `<a href={downloads.ticketsPdf(...)} download>`. */
export const downloads = {
  template: (kind: ImportKind, width_unit: WidthUnit, weight_unit: WeightUnit, lang: Lang) =>
    `/api/templates/${kind}.xlsx?${new URLSearchParams({ width_unit, weight_unit, lang })}`,
  certificateJson: (plan: string) => `/api/plans/${id(plan)}/certificate.json`,
  certificateHtml: (plan: string, lang: Lang) => `/api/plans/${id(plan)}/certificate.html?lang=${lang}`,
  ticketsPdf: (plan: string, lang: Lang, paper: 'a4' | 'letter') =>
    `/api/plans/${id(plan)}/tickets.pdf?${new URLSearchParams({ lang, paper })}`,
  planXlsx: (plan: string, lang: Lang) => `/api/plans/${id(plan)}/plan.xlsx?lang=${lang}`,
  planCsv: (plan: string) => `/api/plans/${id(plan)}/plan.csv`,
}
