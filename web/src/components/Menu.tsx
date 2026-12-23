import { type KeyboardEvent, useId, useLayoutEffect, useRef, useState } from 'react'
import { Button, IconButton } from './Button'
import { Icon, type IconName } from './Icon'
import css from './Menu.module.css'
import { placeNear } from './popover'

export type MenuItem = {
  label: string
  icon?: IconName
  danger?: boolean
  /** Why it cannot be chosen now; shown under the item. */
  disabled?: string
} & ({ onSelect: () => void } | { href: string; download?: boolean })

/** A button that opens a list of actions. Without `text` it is a "more" icon button named by `label`. */
export function Menu({ label, text, items, small }: { label: string; text?: string; items: MenuItem[]; small?: boolean }) {
  const id = useId()
  const button = useRef<HTMLSpanElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const wasOpen = useRef(false)
  const [open, setOpen] = useState(false)

  const entries = () => [...(list.current?.querySelectorAll<HTMLElement>('[role=menuitem]') ?? [])]

  useLayoutEffect(() => {
    const [popup, anchor] = [list.current, button.current?.querySelector('button')]
    if (!open || !popup || !anchor) return
    popup.showPopover()
    placeNear(popup, anchor.getBoundingClientRect(), { align: 'end' })
    popup.querySelector<HTMLElement>('[role=menuitem]')?.focus()
  }, [open])

  const hide = () => {
    list.current?.hidePopover()
    setOpen(false)
    button.current?.querySelector('button')?.focus()
  }

  const keys = (e: KeyboardEvent) => {
    const all = entries()
    const at = all.indexOf(document.activeElement as HTMLElement)
    const next = { ArrowDown: at + 1, ArrowUp: at - 1 + all.length, Home: 0, End: all.length - 1 }[e.key]
    if (next !== undefined) {
      e.preventDefault()
      all[next % all.length]?.focus()
    } else if (e.key === 'Escape' || e.key === 'Tab') {
      e.preventDefault()
      e.stopPropagation()
      hide()
    }
  }

  const trigger = {
    'aria-haspopup': 'menu',
    'aria-expanded': open,
    'aria-controls': id,
    // pressing the button already closes an open menu, as any click beside it does; the click must not open it again
    onPointerDown: () => (wasOpen.current = open),
    onClick: () => {
      if (!wasOpen.current) setOpen(true)
      wasOpen.current = false
    },
    small,
  } as const
  return (
    <>
      <span ref={button}>
        {text ? (
          <Button {...trigger} aria-label={label}>
            {text}
            <Icon name="down" />
          </Button>
        ) : (
          <IconButton icon="more" label={label} {...trigger} />
        )}
      </span>
      <div
        ref={list}
        id={id}
        role="menu"
        tabIndex={-1}
        aria-label={label}
        popover="auto"
        className={css.menu}
        onToggle={(e) => e.newState === 'closed' && setOpen(false)}
        onKeyDown={keys}
      >
        {open &&
          items.map((item) => (
            <MenuEntry key={item.label} item={item} hide={hide} />
          ))}
      </div>
    </>
  )
}

function MenuEntry({ item, hide }: { item: MenuItem; hide: () => void }) {
  const className = `${css.item} ${item.danger ? css.danger : ''}`
  const content = (
    <>
      {item.icon && <Icon name={item.icon} />}
      {item.label}
    </>
  )
  if ('href' in item && !item.disabled) {
    return (
      <a role="menuitem" tabIndex={-1} className={className} href={item.href} download={item.download} onClick={hide}>
        {content}
      </a>
    )
  }
  return (
    <>
      <button
        type="button"
        role="menuitem"
        tabIndex={-1}
        className={className}
        aria-disabled={item.disabled ? true : undefined}
        onClick={() => {
          if (item.disabled || !('onSelect' in item)) return
          hide()
          item.onSelect()
        }}
      >
        {content}
      </button>
      {item.disabled && <div className={css.note}>{item.disabled}</div>}
    </>
  )
}
