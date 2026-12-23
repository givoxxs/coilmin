import { useSyncExternalStore } from 'react'

export const TABS = ['data', 'plan', 'compare', 'buying', 'rules'] as const
export type Tab = (typeof TABS)[number]

export type Route =
  | { screen: 'batches' }
  | { screen: 'batch'; id: string; tab: Tab; query: Record<string, string> }
  | { screen: 'lines'; query: Record<string, string> }

/** #/batches/42/plan?plan=7 and so on; anything unknown leads to the list of batches. */
export function parseRoute(hash: string): Route {
  const [path = '', search = ''] = hash.replace(/^#/, '').split('?')
  const query = Object.fromEntries(new URLSearchParams(search))
  const [first, id, tab] = path.split('/').filter(Boolean)
  if (first === 'lines') return { screen: 'lines', query }
  if (first === 'batches' && id) {
    return { screen: 'batch', id: decode(id), tab: TABS.find((t) => t === tab) ?? 'data', query }
  }
  return { screen: 'batches' }
}

function decode(part: string): string {
  try {
    return decodeURIComponent(part)
  } catch {
    return part
  }
}

function withQuery(path: string, query: Record<string, string>): string {
  const search = new URLSearchParams(query).toString()
  return search ? `${path}?${search}` : path
}

/** Addresses for `<a href>` and `navigate`. */
export const to = {
  batches: () => '#/batches',
  batch: (id: string, tab: Tab = 'data', query: Record<string, string> = {}) =>
    withQuery(`#/batches/${encodeURIComponent(id)}/${tab}`, query),
  lines: (line?: string) => withQuery('#/lines', line ? { line } : {}),
}

/** `replace` keeps the step out of the browser's history, e.g. when only a selection changes. */
export function navigate(href: string, { replace = false } = {}): void {
  if (replace) location.replace(href)
  else location.hash = href
}

function subscribe(changed: () => void): () => void {
  addEventListener('hashchange', changed)
  return () => removeEventListener('hashchange', changed)
}

let last: { hash: string; route: Route } | null = null

/** The same object until the address changes, as useSyncExternalStore needs it. */
function snapshot(): Route {
  if (last?.hash !== location.hash) last = { hash: location.hash, route: parseRoute(location.hash) }
  return last.route
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, snapshot)
}
