import { type KeyboardEvent, type PointerEvent, type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react'
import { textWidth, useFontsReady } from '../../lib/measure'
import { useWidth } from '../../lib/useWidth'
import css from './ChartFrame.module.css'

const TOP = 10
const FOOT = 40 // numbers and title of the lower axis
const TICK_FONT = "500 11px 'IBM Plex Sans Condensed', 'Arial Narrow', sans-serif"

export type Axis = { from?: number; to: number; ticks: readonly number[]; format: (value: number) => string; title?: string }
export type Scales = { x: (value: number) => number; y: (value: number) => number; left: number; right: number; top: number; bottom: number }

/**
 * Axes, grid and readout of a line chart. The readout jumps to the nearest of `stops` (positions on the x axis, ascending)
 * under the pointer and moves with the arrow keys; `readout` says what is there. The lines come from `children`.
 */
export function ChartFrame({ label, height, x, y, stops, readout, children }: {
  label: string // what the chart shows, with its main result
  height: number
  x: Axis
  y: Axis
  stops: readonly number[]
  readout: (index: number) => ReactNode
  children: (scales: Scales) => ReactNode
}) {
  const box = useRef<HTMLDivElement>(null)
  const width = useWidth(box, 640)
  useFontsReady()
  const hint = useId()
  const [at, setAt] = useState<number | null>(null)
  const shown = at === null || stops.length === 0 ? null : Math.min(at, stops.length - 1)

  const left = Math.ceil(Math.max(0, ...y.ticks.map((tick) => textWidth(y.format(tick), TICK_FONT)))) + 10
  const right = width - 14
  const bottom = height - FOOT
  const start = x.from ?? 0
  const scales: Scales = {
    left, right, top: TOP, bottom,
    x: (value) => left + ((value - start) / (x.to - start || 1)) * (right - left),
    y: (value) => bottom - ((value - (y.from ?? 0)) / (y.to - (y.from ?? 0) || 1)) * (bottom - TOP),
  }

  const point = (e: PointerEvent<SVGSVGElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left
    setAt(nearest(stops, start + ((px - left) / (right - left)) * (x.to - start)))
  }
  const keys = (e: KeyboardEvent) => {
    const now = shown ?? -1
    const last = stops.length - 1
    const next = { ArrowRight: now + 1, ArrowLeft: now < 0 ? last : now - 1, PageDown: now + 10, PageUp: now - 10, Home: 0, End: last }[e.key]
    if (e.key === 'Escape') setAt(null)
    if (next === undefined || last < 0) return
    e.preventDefault()
    setAt(Math.max(0, Math.min(last, next)))
  }

  const marker = shown === null ? null : scales.x(stops[shown] ?? 0)
  return (
    <div ref={box} className={css.frame}>
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the arrow keys read out the values */}
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={label}
        aria-describedby={hint}
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- see above
        tabIndex={0}
        onPointerMove={point}
        onPointerDown={point}
        onPointerLeave={() => setAt(null)}
        onKeyDown={keys}
        onBlur={() => setAt(null)}
      >
        {y.ticks.map((tick) => (
          <g key={tick}>
            <line x1={left} x2={right} y1={scales.y(tick)} y2={scales.y(tick)} className={tick === (y.from ?? 0) ? css.base : css.grid} />
            <text x={left - 6} y={scales.y(tick)} dy="0.35em" className={css.yTick}>
              {y.format(tick)}
            </text>
          </g>
        ))}
        {x.ticks.map((tick) => (
          <g key={tick}>
            <line x1={scales.x(tick)} x2={scales.x(tick)} y1={bottom} y2={bottom + 4} className={css.base} />
            <text x={scales.x(tick)} y={bottom + 16} className={css.xTick}>
              {x.format(tick)}
            </text>
          </g>
        ))}
        {x.title && (
          <text x={right} y={height - 4} className={css.title}>
            {x.title}
          </text>
        )}
        {children(scales)}
        {marker !== null && <line x1={marker} x2={marker} y1={TOP} y2={bottom} className={css.cross} />}
      </svg>
      <div id={hint} className="sr-only" aria-live="polite">
        {shown !== null && readout(shown)}
      </div>
      {shown !== null && marker !== null && (
        <Readout at={marker} width={width}>
          {readout(shown)}
        </Readout>
      )}
    </div>
  )
}

function Readout({ at, width, children }: { at: number; width: number; children: ReactNode }) {
  const tip = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const own = tip.current?.offsetWidth ?? 0
    const beside = at + 10 + own <= width ? at + 10 : at - 10 - own
    if (tip.current) tip.current.style.left = `${Math.max(0, beside)}px`
  })
  return (
    <div ref={tip} className={css.readout} aria-hidden="true">
      {children}
    </div>
  )
}

/** Index of the stop closest to `value`; the stops ascend. */
export function nearest(stops: readonly number[], value: number): number | null {
  if (stops.length === 0) return null
  const after = stops.findIndex((s) => s >= value)
  if (after < 0) return stops.length - 1
  if (after === 0) return 0
  return value - (stops[after - 1] ?? 0) < (stops[after] ?? 0) - value ? after - 1 : after
}
