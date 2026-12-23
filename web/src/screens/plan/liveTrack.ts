import type { JobEvent, JobPhase } from '../../api/types'

export type Point = { s: number; cost: number | null; floor: number }

export type Track = {
  state: 'waiting' | 'running'
  position: number // in the queue
  limit: number // seconds the search may take
  phase: JobPhase
  points: Point[]
}

export const NO_TRACK: Track = { state: 'waiting', position: 1, limit: 0, phase: 'start', points: [] }

export function addEvent(track: Track, event: JobEvent): Track {
  switch (event.type) {
    case 'queued':
      return { ...track, state: 'waiting', position: event.position }
    case 'started':
      return { ...track, state: 'running', limit: event.seconds }
    case 'progress': {
      const point = { s: event.seconds, cost: event.cost, floor: event.floor }
      return { ...track, state: 'running', phase: event.phase, points: [...track.points, point] }
    }
    default:
      return track
  }
}

/**
 * Upper end of the money scale. The first plans leave most orders out and cost many times more than a finished one; on a
 * scale that shows them, everything interesting would lie on the bottom line. So it reaches to twice the best plan.
 */
export function topOf(points: readonly Point[]): number {
  const costs = points.map((p) => p.cost).filter((c) => c !== null)
  const best = Math.min(...costs)
  const most = Math.max(...costs, ...points.map((p) => p.floor))
  return Number.isFinite(best) ? Math.min(most, best * 2) : Math.max(0, most)
}

/** A staircase through the points, drawn on to `until`. Points without a value start it later. */
export function steps(values: readonly { s: number; value: number | null }[], until: number): { s: number; value: number }[] {
  const out: { s: number; value: number }[] = []
  for (const { s, value } of values) {
    if (value === null) continue
    const last = out.at(-1)
    if (last && last.value === value) continue
    if (last) out.push({ s, value: last.value })
    out.push({ s, value })
  }
  const last = out.at(-1)
  if (last && until > last.s) out.push({ s: until, value: last.value })
  return out
}

/**
 * Seconds since the search began. The clock of the server may differ from this one, so its start time counts only if it
 * agrees with what the events say; otherwise the newest event is the measure.
 */
export function startOf(now: number, seen: { at: number; s: number }[], started_at: string | null, limit: number): number {
  const byEvents = seen.length > 0 ? Math.min(...seen.map((e) => e.at - e.s * 1000)) : now
  const byServer = started_at ? Date.parse(started_at) : Number.NaN
  const age = (now - byServer) / 1000
  const last = seen.at(-1)?.s ?? 0
  return age >= last - 1 && age <= limit + 90 ? byServer : byEvents
}
