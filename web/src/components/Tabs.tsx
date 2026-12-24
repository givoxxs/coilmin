import { type KeyboardEvent, type ReactNode, useId, useRef } from 'react'
import { Icon, type IconName } from './Icon'
import css from './Tabs.module.css'

type TabItem<T extends string> = { value: T; label: string; count?: number; icon?: IconName }

function TabText({ label, count }: { label: string; count?: number; icon?: IconName }) {
  return (
    <>
      {label}
      {count !== undefined && <span className={css.count}>{count}</span>}
    </>
  )
}

/** Tabs inside a page: `children` is the content of the chosen one. Arrow keys move between tabs. */
export function Tabs<T extends string>({ label, tabs, value, onChange, children }: {
  label: string
  tabs: readonly TabItem<T>[]
  value: T
  onChange: (value: T) => void
  children: ReactNode
}) {
  const id = useId()
  const list = useRef<HTMLDivElement>(null)
  const keys = (e: KeyboardEvent) => {
    const at = tabs.findIndex((tab) => tab.value === value)
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1 + tabs.length, Home: 0, End: tabs.length - 1 }[e.key]
    if (next === undefined) return
    e.preventDefault()
    const index = next % tabs.length
    const tab = tabs[index]
    if (!tab) return
    onChange(tab.value)
    list.current?.querySelectorAll('button')[index]?.focus()
  }
  return (
    <div>
      <div ref={list} role="tablist" tabIndex={-1} aria-label={label} className={`${css.tabs} ${css.inner}`} onKeyDown={keys}>
        {tabs.map((tab) => (
          <button
            key={tab.value}
            type="button"
            role="tab"
            id={`${id}-${tab.value}`}
            className={css.tab}
            aria-selected={tab.value === value}
            aria-controls={`${id}-panel`}
            tabIndex={tab.value === value ? 0 : -1}
            onClick={() => onChange(tab.value)}
          >
            <TabText {...tab} />
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${value}`}>
        {children}
      </div>
    </div>
  )
}

/** The same look for links between pages. */
export function TabLinks<T extends string>({ label, tabs, value }: {
  label: string
  tabs: readonly (TabItem<T> & { href: string })[]
  value: T
}) {
  return (
    <nav aria-label={label} className={css.tabs}>
      {tabs.map((tab) => (
        <a key={tab.value} href={tab.href} title={tab.label} aria-label={tab.label} className={css.tab} aria-current={tab.value === value ? 'page' : undefined}>
          {tab.icon && <Icon name={tab.icon} size={17} />}
          <span>{tab.label.includes(' · ') ? <>{tab.label.split(' · ')[0]}<small>{tab.label.split(' · ')[1]}</small></> : <TabText {...tab} />}</span>
        </a>
      ))}
    </nav>
  )
}
