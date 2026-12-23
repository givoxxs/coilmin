import { type RefObject, useLayoutEffect, useState } from 'react'

/** Width of an element in pixels, kept up to date. */
export function useWidth(ref: RefObject<HTMLElement | null>, before: number): number {
  const [width, setWidth] = useState(before)
  useLayoutEffect(() => {
    const element = ref.current
    if (!element) return undefined
    const read = () => setWidth((old) => element.clientWidth || old)
    read()
    const observer = new ResizeObserver(read)
    observer.observe(element)
    return () => observer.disconnect()
  }, [ref])
  return width
}
