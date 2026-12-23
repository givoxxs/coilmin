import { vi } from 'vitest'
import type { JobEvent } from '../api/types'

/** Every connection the code opens, to be driven by the test. */
export class FakeSource {
  static all: FakeSource[] = []
  onopen: (() => void) | null = null
  onmessage: ((m: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  readonly url: string
  constructor(url: string) {
    this.url = url
    FakeSource.all.push(this)
  }
  close() {
    this.closed = true
  }
  send(...events: JobEvent[]) {
    for (const e of events) this.onmessage?.({ data: JSON.stringify(e) })
  }
}

/** Replaces EventSource; the list of connections starts empty. */
export function fakeEvents(): void {
  FakeSource.all = []
  vi.stubGlobal('EventSource', FakeSource)
}

export function connection(n: number): FakeSource {
  const source = FakeSource.all[n]
  if (!source) throw new Error(`connection ${n} was never opened`)
  return source
}
