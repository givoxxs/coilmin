import { type ReactNode, useEffect, useId, useRef, useState } from 'react'
import { placeNear } from './popover'
import css from './Tooltip.module.css'

const DELAY_MS = 350

/**
 * A short explanation on hover and keyboard focus. Wrap exactly one focusable element (button, link, input).
 * Never put anything there that people must read to do their work: touch screens do not show it.
 */
export function Tooltip({ text, children, names = false }: {
  text: string
  children: ReactNode
  names?: boolean // the text only repeats the name of the element, so it is not announced twice
}) {
  const id = useId()
  const anchor = useRef<HTMLSpanElement>(null)
  const tip = useRef<HTMLSpanElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const target = anchor.current?.firstElementChild
    if (names || !target) return undefined
    target.setAttribute('aria-describedby', id)
    return () => target.removeAttribute('aria-describedby')
  }, [id, names])

  useEffect(() => {
    const popup = tip.current
    const target = anchor.current?.firstElementChild
    if (!open || !popup || !target) return undefined
    popup.showPopover()
    placeNear(popup, target.getBoundingClientRect(), { side: 'above', align: 'center', distance: 6 })
    const close = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('keydown', close)
      popup.hidePopover()
    }
  }, [open])

  useEffect(() => () => clearTimeout(timer.current), [])

  const show = (delay: number) => {
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setOpen(true), delay)
  }
  const hide = () => {
    clearTimeout(timer.current)
    setOpen(false)
  }

  return (
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- only listens for its child, is no control itself
    <span
      ref={anchor}
      className={css.anchor}
      onMouseOver={() => show(DELAY_MS)}
      onMouseOut={hide}
      onMouseDown={hide}
      onFocus={(e) => e.target.matches(':focus-visible') && show(0)}
      onBlur={hide}
    >
      {children}
      <span ref={tip} id={id} role="tooltip" popover="manual" className={css.tip}>
        {text}
      </span>
    </span>
  )
}
