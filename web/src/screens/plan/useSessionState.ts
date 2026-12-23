import { useCallback, useState } from 'react'

type Stored = { key: string; value: unknown }

const read = (key: string): unknown => {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? 'null') ?? undefined
  } catch {
    return undefined // storage switched off, or something else wrote there
  }
}

const write = (key: string, value: unknown) => {
  try {
    if (value === undefined) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, JSON.stringify(value))
  } catch {
    // full or switched off: it still lives until the page is left
  }
}

/**
 * State that outlives a look at another tab and a reload, but not the browser window: unsaved changes, locks, choices.
 * Setting `undefined` forgets it, then `first` counts again.
 */
export function useSessionState<T>(name: string, first: T): [T, (next: (old: T) => T | undefined) => void] {
  const key = `coilmin.${name}`
  const [state, setState] = useState<Stored>(() => ({ key, value: read(key) }))
  const now = state.key === key ? state : { key, value: read(key) }
  if (now !== state) setState(now)
  const value = (now.value as T | undefined) ?? first

  const set = useCallback(
    (next: (old: T) => T | undefined) =>
      setState((old) => {
        const changed = next(((old.key === key ? old.value : read(key)) as T | undefined) ?? first)
        write(key, changed)
        return { key, value: changed }
      }),
    [key, first],
  )
  return [value, set]
}
