import { useEffect, useState } from 'react'
import { flushSync } from 'react-dom'

/**
 * True while the page is laid out for paper. The drawings measure their place on screen, so they have to be drawn once
 * more at the width of the paper before the browser takes its picture.
 */
export function usePrinting(): boolean {
  const [printing, setPrinting] = useState(false)
  useEffect(() => {
    const before = () => flushSync(() => setPrinting(true))
    const after = () => setPrinting(false)
    addEventListener('beforeprint', before)
    addEventListener('afterprint', after)
    return () => {
      removeEventListener('beforeprint', before)
      removeEventListener('afterprint', after)
    }
  }, [])
  return printing
}
