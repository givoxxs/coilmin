import { useEffect } from 'react'

/** Calls `load` every few seconds while `active`, and whenever the user comes back to this window. */
export function usePolling(load: () => void, active: boolean, everyMs = 3000): void {
  useEffect(() => {
    addEventListener('focus', load)
    return () => removeEventListener('focus', load)
  }, [load])
  useEffect(() => {
    if (!active) return undefined
    const timer = setInterval(() => document.hidden || load(), everyMs)
    return () => clearInterval(timer)
  }, [load, active, everyMs])
}
