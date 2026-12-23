import { api, asApiError } from './client'
import type { JobEvent } from './types'

const FIRST_WAIT_MS = 1000
const LONGEST_WAIT_MS = 15_000

export type JobListener = {
  /** Each event once, in order. The last one is always `result` or `error`; nothing follows it. */
  onEvent: (event: JobEvent) => void
  /** false while the connection is down and being tried again. */
  onConnection?: (connected: boolean) => void
}

/**
 * Follows a planning job until it ends and returns a function that stops listening (the job itself keeps running).
 *
 * The server replays all events on every connection, so after a dropped line the ones already handled are skipped.
 * If the job ended or vanished meanwhile (server restart), that is reported as its last event.
 */
export function followJob(job: string, { onEvent, onConnection }: JobListener): () => void {
  let source: EventSource | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let handled = 0
  let wait = FIRST_WAIT_MS
  let over = false

  function finish(last?: JobEvent) {
    if (over) return
    over = true
    source?.close()
    clearTimeout(timer)
    if (last) onEvent(last)
  }

  function open() {
    let position = 0
    source = new EventSource(`/api/jobs/${encodeURIComponent(job)}/events`)
    source.onopen = () => onConnection?.(true)
    source.onmessage = (message: MessageEvent<string>) => {
      if (over) return
      const event = JSON.parse(message.data) as JobEvent
      wait = FIRST_WAIT_MS
      position += 1
      if (event.type === 'result' || event.type === 'error') finish(event)
      else if (position > handled) {
        handled = position
        onEvent(event)
      }
    }
    // EventSource would retry by itself, but not after an HTTP error and not with a growing pause.
    source.onerror = () => {
      if (over) return
      source?.close()
      onConnection?.(false)
      timer = setTimeout(retry, wait)
      wait = Math.min(wait * 2, LONGEST_WAIT_MS)
    }
  }

  async function retry() {
    try {
      const state = await api.job(job)
      if (over) return
      if (state.state === 'failed') {
        finish({ type: 'error', ...(state.error ?? { code: 'job_failed', message: 'The planning run failed' }) })
        return
      }
      if (state.state === 'done' && state.plan_id) {
        const plan = await api.plan(state.plan_id)
        finish({ type: 'result', plan_id: plan.id, stopped: plan.stopped ?? 'time' })
        return
      }
    } catch (e) {
      // anything else passes: the network comes back, and after a session ran out the user signs in again
      const { status, message } = asApiError(e)
      if (status === 404) {
        finish({ type: 'error', code: 'job_lost', message })
        return
      }
    }
    if (!over) open()
  }

  open()
  return () => finish()
}
