import { useState, type SetStateAction, useEffect } from 'react'

/** Device-local display settings only. Never store production rows or unsaved input here. */
export function usePreference<T>(key: string | undefined, fallback: T, validate: (v: unknown) => boolean):
  [T, (next: SetStateAction<T>) => void] {
  const storageKey = key && 'coilmin.ui.v1.' + key
  const [value, set] = useState<T>(() => {
    if (!storageKey) return fallback
    try {
      const raw = localStorage.getItem(storageKey)
      if (raw === null) return fallback
      const saved: unknown = JSON.parse(raw)
      return validate(saved) ? saved as T : fallback
    } catch { return fallback }
  })
  useEffect(() => {
    if (!storageKey) return
    try { localStorage.setItem(storageKey, JSON.stringify(value)) } catch { /* private browsing */ }
  }, [storageKey, value])
  return [value, set]
}

export const isFlag = (v: unknown) => typeof v === 'boolean'
export const isNames = (v: unknown) => Array.isArray(v) && v.every(x => typeof x === 'string')
export const isWidths = (v: unknown) => !!v && typeof v === 'object' && !Array.isArray(v)
  && Object.values(v).every(x => typeof x === 'number' && x >= 78 && x <= 360)
