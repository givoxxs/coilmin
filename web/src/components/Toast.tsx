import {
  createContext, type ReactNode, type RefObject, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react'
import { Button } from './Button'
import { Notice, type Tone } from './Notice'
import css from './Toast.module.css'

export type ToastMessage = {
  text: string
  tone?: Tone
  /** e.g. "Undo" after a row was removed */
  action?: { label: string; run: () => void }
}

const SHOWN_MS = 7000
const MOST = 3

type Shown = ToastMessage & { id: number }
type ShowToast = (message: ToastMessage) => void

const ToastContext = createContext<ShowToast>(() => {})

/** A short message about something that just happened. Problems stay until they are dismissed, the rest goes by itself. */
export function useToast(): ShowToast {
  return useContext(ToastContext)
}

const LiftContext = createContext<(barHeight: number) => void>(() => {})

/** For a bar at the lower edge of the window: messages stand above it, and it does not hide what the keyboard has moved to. */
export function useBottomBar(bar: RefObject<HTMLElement | null>) {
  const lift = useContext(LiftContext)
  useLayoutEffect(() => {
    const element = bar.current
    if (!element) return undefined
    const page = document.documentElement.style
    const read = () => {
      lift(element.offsetHeight)
      page.scrollPaddingBottom = `${element.offsetHeight + 8}px`
    }
    read()
    const observer = new ResizeObserver(read)
    observer.observe(element)
    return () => {
      observer.disconnect()
      lift(0)
      page.scrollPaddingBottom = ''
    }
  }, [bar, lift])
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState<Shown[]>([])
  const [barHeight, setBarHeight] = useState(0)
  const nextId = useRef(1)
  const show = useCallback<ShowToast>((message) => {
    const id = nextId.current++
    // the same message again replaces the old one instead of piling up
    setShown((old) => [...old.filter((m) => m.text !== message.text), { ...message, id }].slice(-MOST))
  }, [])
  const drop = useCallback((id: number) => setShown((old) => old.filter((m) => m.id !== id)), [])
  const area = useMemo(
    () => (
      <div className={css.area} style={barHeight > 0 ? { bottom: barHeight + 16 } : undefined}>
        {shown.map((m) => (
          <ToastItem key={m.id} message={m} drop={drop} />
        ))}
      </div>
    ),
    [shown, drop, barHeight],
  )
  return (
    <ToastContext value={show}>
      <LiftContext value={setBarHeight}>{children}</LiftContext>
      {area}
    </ToastContext>
  )
}

function ToastItem({ message, drop }: { message: Shown; drop: (id: number) => void }) {
  const { id, text, tone = 'info', action } = message
  const [held, setHeld] = useState(false) // pointer or focus on it: somebody is reading or about to click

  useEffect(() => {
    if (held || tone === 'problem') return undefined
    const timer = setTimeout(() => drop(id), SHOWN_MS)
    return () => clearTimeout(timer)
  }, [held, tone, id, drop])

  return (
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- pauses the timer only
    <div
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
    >
      <Notice
        tone={tone}
        onDismiss={() => drop(id)}
        actions={
          action && (
            <Button
              small
              onClick={() => {
                action.run()
                drop(id)
              }}
            >
              {action.label}
            </Button>
          )
        }
      >
        {text}
      </Notice>
    </div>
  )
}
