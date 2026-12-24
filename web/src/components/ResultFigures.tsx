import type { CSSProperties } from 'react'
import css from './ResultFigures.module.css'

export type ResultFigure = {
  label: string
  value: string
  detail?: string
  /** The sign of this figure in the scale that stands below (FloorGauge). */
  mark?: 'plan' | 'floor' | 'gap' | 'other'
  gain?: boolean
}

/** The two or three figures a page is about, side by side: read the numbers first, the explanation after. */
export function ResultFigures({ figures }: { figures: readonly ResultFigure[] }) {
  // amounts in dong are long: all figures get smaller together before one of them would break in the middle
  const room = { '--figures': figures.length, '--longest': Math.max(...figures.map(({ value }) => value.length)) } as CSSProperties
  return (
    <div className={css.box}>
      <dl className={css.figures} style={room}>
        {figures.map(({ label, value, detail, mark, gain }) => (
          <div key={label}>
            <dt>
              {mark && <span className={`${css.mark} ${css[mark]}`} />}
              {label}
            </dt>
            <dd className={`${css.value} ${gain ? css.gain : ''}`}>{value}</dd>
            <dd className={css.detail}>{detail}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
