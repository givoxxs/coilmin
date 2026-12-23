import type { ReactNode } from 'react'
import css from './EmptyState.module.css'

/** For a place that has nothing to show yet: what belongs here and how to get it. */
export function EmptyState({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className={css.empty}>
      <h2>{title}</h2>
      {children && <div className="muted">{children}</div>}
      {actions && <div className={css.actions}>{actions}</div>}
    </div>
  )
}
