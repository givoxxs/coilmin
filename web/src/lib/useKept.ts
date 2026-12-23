import { useCallback, useEffect, useSyncExternalStore } from 'react'

const kept = new Map<string, unknown>()
const listeners = new Set<() => void>()

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/**
 * Like useState, but the value outlives the component and is shared by all that use the same key: half-typed work is still
 * there when the user comes back to a tab. It is gone when the page is closed; `useLeaveWarning` warns about that.
 */
export function useKept<T>(key: string, first: T): [T, (change: (old: T) => T) => void] {
  if (!kept.has(key)) kept.set(key, first)
  const value = useSyncExternalStore(subscribe, () => kept.get(key) as T)
  const change = useCallback(
    (next: (old: T) => T) => {
      kept.set(key, next(kept.get(key) as T))
      for (const listener of listeners) listener()
    },
    [key],
  )
  return [value, change]
}

/** While `active`, the browser asks before the page is closed or loaded again. */
export function useLeaveWarning(active: boolean): void {
  useEffect(() => {
    if (!active) return undefined
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    addEventListener('beforeunload', warn)
    return () => removeEventListener('beforeunload', warn)
  }, [active])
}
