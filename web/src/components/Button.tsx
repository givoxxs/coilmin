import type { ComponentProps, ReactNode } from 'react'
import css from './Button.module.css'
import { Icon, type IconName } from './Icon'
import { Tooltip } from './Tooltip'

type Look = {
  /** One primary button per view; `danger` for steps that destroy something; `quiet` for actions beside a text. */
  look?: 'primary' | 'plain' | 'quiet' | 'danger'
  small?: boolean
  icon?: IconName
}

function classes(look: Look['look'], small: boolean | undefined, more = ''): string {
  return [css.button, look && look !== 'plain' && css[look], small && css.small, more].filter(Boolean).join(' ')
}

/** `busy` keeps the button in place but refuses further clicks while the work is going on. */
export function Button({ look, small, icon, busy, children, onClick, className, ...rest }: Look &
  ComponentProps<'button'> & { busy?: boolean }) {
  return (
    <button
      type="button"
      {...rest}
      className={classes(look, small, className)}
      aria-disabled={busy || undefined}
      onClick={busy ? (e) => e.preventDefault() : onClick}
    >
      {icon && <Icon name={icon} />}
      {children}
    </button>
  )
}

/** A link that looks like a button: for other pages and for downloads. */
export function LinkButton({ look, small, icon, children, className, ...rest }: Look &
  ComponentProps<'a'> & { href: string; children: ReactNode }) {
  return (
    <a {...rest} className={classes(look, small, className)}>
      {icon && <Icon name={icon} />}
      {children}
    </a>
  )
}

/** Only an icon to see; `label` is its name for everybody else and shows as a tooltip. */
export function IconButton({ icon, label, look = 'quiet', small, className = '', ...rest }: Look &
  Omit<ComponentProps<'button'>, 'children' | 'aria-label'> & { icon: IconName; label: string }) {
  return (
    <Tooltip text={label} names>
      <button type="button" {...rest} aria-label={label} className={classes(look, small, `${css.icon} ${className}`)}>
        <Icon name={icon} />
      </button>
    </Tooltip>
  )
}
