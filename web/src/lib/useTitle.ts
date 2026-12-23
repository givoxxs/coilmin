import { useEffect } from 'react'

/** The name of the browser tab, e.g. "Week 12, plan - Coilmin". */
export function useTitle(title: string): void {
  useEffect(() => {
    document.title = title ? `${title} - Coilmin` : 'Coilmin'
  }, [title])
}
