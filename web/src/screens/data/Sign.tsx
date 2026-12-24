import { useEffect, useId, useRef, useState } from 'react'
import { Icon, type IconName } from '../../components/Icon'
import { ProblemTip } from '../../components/NumberField'
import css from './Data.module.css'

export type RowSign = { icon: IconName; tone: 'problem' | 'warning' | 'quiet'; text: string }

/** Marks a row that has a problem, beside its id. Pointing at it or reaching it by keyboard shows the whole sentence, a click or a touch keeps it there. */
export function Sign({ icon, tone, text, label }: RowSign & { label: string }) {
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState<'passing' | 'kept' | null>(null)

  useEffect(() => {
    if (!open) return undefined
    const elsewhere = (e: PointerEvent) => !button.current?.contains(e.target as Node) && setOpen(null)
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(null)
    document.addEventListener('pointerdown', elsewhere)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', elsewhere)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return (
    <>
      <button
        ref={button}
        type="button"
        className={`${css.sign} ${css[tone]}`}
        aria-label={label}
        aria-describedby={open ? id : undefined}
        onPointerEnter={() => setOpen((old) => old ?? 'passing')}
        onPointerLeave={() => setOpen((old) => (old === 'passing' ? null : old))}
        onFocus={() => setOpen((old) => old ?? 'passing')}
        onBlur={() => setOpen(null)}
        onClick={() => setOpen((old) => (old === 'kept' ? null : 'kept'))}
      >
        <Icon name={icon} />
      </button>
      {open && <ProblemTip id={id} text={text} anchor={button} />}
    </>
  )
}
