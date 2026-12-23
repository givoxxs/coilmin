import { useCallback, useEffect, useRef, useState } from 'react'
import { type ApiError, asApiError } from '../api/client'

export type Remote<T> = {
  data: T | null // stays while it is loaded again
  error: ApiError | null
  loading: boolean
  reload: () => void
}

/** Loads something when the component appears and whenever `load` changes; wrap `load` in useCallback. */
export function useRemote<T>(load: (signal: AbortSignal) => Promise<T>): Remote<T> {
  const [state, setState] = useState<{ data: T | null; error: ApiError | null; loading: boolean }>({
    data: null, error: null, loading: true,
  })
  const running = useRef<AbortController>(undefined)

  const fetchNow = useCallback(() => {
    running.current?.abort()
    const controller = new AbortController()
    running.current = controller
    load(controller.signal).then(
      (data) => controller.signal.aborted || setState({ data, error: null, loading: false }),
      (e: unknown) => controller.signal.aborted || setState((old) => ({ ...old, error: asApiError(e), loading: false })),
    )
  }, [load])

  useEffect(() => {
    fetchNow()
    return () => running.current?.abort()
  }, [fetchNow])

  const reload = useCallback(() => {
    setState((old) => ({ ...old, loading: true }))
    fetchNow()
  }, [fetchNow])

  return { ...state, reload }
}
