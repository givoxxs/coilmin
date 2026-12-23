import type { ReactNode } from 'react'
import css from './Progress.module.css'

/** `value` from 0 to 1, or null while nobody knows how long it takes. `detail` stands at the right end, e.g. the time left. */
export function Progress({ label, value, detail }: { label: string; value: number | null; detail?: ReactNode }) {
  const percent = value === null ? undefined : Math.round(Math.min(1, Math.max(0, value)) * 100)
  return (
    <div className={css.progress}>
      <div className={css.text}>
        <span>{label}</span>
        {detail && <span className="muted">{detail}</span>}
      </div>
      <div className={css.track} role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
        <div className={`${css.bar} ${value === null ? css.open : ''}`} style={{ width: value === null ? undefined : `${percent}%` }} />
      </div>
    </div>
  )
}
