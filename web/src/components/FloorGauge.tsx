import { useId, useRef } from 'react'
import { useI18n } from '../i18n'
import { type Flag, type Placed, placeFlags, scaleFor } from '../lib/gaugeLayout'
import { textWidth, useFontsReady } from '../lib/measure'
import { useFormat } from '../lib/useFormat'
import { useWidth } from '../lib/useWidth'
import css from './FloorGauge.module.css'

const NAME_FONT = "400 13px 'IBM Plex Sans', sans-serif"
const VALUE_FONT = "600 17px 'IBM Plex Sans Condensed', sans-serif"
const ROW = 42 // name and value
const TRACK = 18
const TICKS = 20
const TICK_EVERY = 140 // pixels

type Mark = { value: number; label?: string }

export type FloorGaugeProps = {
  /** Loss of the plan and the proven floor in the same measure, normally `metal_cost` and `metal_floor` in money. */
  plan: Mark
  floor: number | null
  /** A second plan to compare with, e.g. the one that was run. */
  other?: Required<Mark> | null
  /**
   * How to write a value; money by default. Do not feed `metal_pct` of two different plans: each is a percentage of
   * its own metal, so the two would not share one floor. Write the percentage behind the money instead.
   */
  format?: (value: number) => string
  /** Where ResultFigures with the same marks stand above it: the texts they say already are left out, all or those of the plans. */
  bare?: 'all' | 'plans'
  /** Other words behind the name of the floor, and in the place of a floor that is missing. */
  floorNote?: string
  noFloor?: string
}

const rowCount = (places: Placed[]) => Math.max(0, ...places.map((p) => p.row + 1))

/** On narrow screens a text may have to stand across its own line; then the line stops before it. */
const through = (flag: Flag, place: Placed) => flag.x > place.left && flag.x < place.left + flag.width

type Text = Flag & { key: 'floor' | 'gap' | 'plan' | 'other'; name: string; value: string }

/**
 * One scale from zero. Grey up to the floor: money nobody can avoid losing. Amber from there to the plan: what is still
 * on the table. Hatched on to the second plan.
 */
export function FloorGauge({ plan, floor, other = null, format, bare, floorNote, noFloor }: FloorGaugeProps) {
  const { t } = useI18n()
  const f = useFormat()
  const box = useRef<HTMLDivElement>(null)
  const total = useWidth(box, 640)
  const fonts = useFontsReady()
  const hatch = useId()
  const write = format ?? f.money

  const most = Math.max(plan.value, floor ?? 0, other?.value ?? 0)
  const { end, ticks } = scaleFor(most, Math.max(2, Math.floor(total / TICK_EVERY)))
  const x = (value: number) => (value / end) * total

  const gap = floor === null ? null : plan.value - floor
  // half a cent is no money, and a plan that breaks rules can even cost less than the floor
  const open = gap !== null && gap > Math.max(0.005, most * 1e-9)
  const closed = gap !== null && Math.abs(gap) <= Math.max(0.005, most * 1e-9)

  const planName = plan.label ?? t('gauge.plan')
  // while a stand-in font is measured the real one may turn out a little wider
  const spare = fonts ? 1 : 1.1
  const text = (key: Text['key'], name: string, value: string, at: number, prefer: Flag['prefer']): Text => {
    const width = Math.max(textWidth(name, NAME_FONT), textWidth(value, VALUE_FONT)) * spare
    return { key, name, value, x: at, prefer, width }
  }

  const above = [text('plan', planName, write(plan.value), x(plan.value), 'right')]
  if (other) above.push(text('other', other.label, write(other.value), x(other.value), 'right'))

  const below: Text[] = []
  if (floor !== null) {
    const note = total < 480 ? '' : closed ? `. ${t('gauge.noGap')}` : `: ${floorNote ?? t('gauge.floorNote')}`
    const name = t('gauge.floor') + note
    below.push(text('floor', name, write(floor), x(floor), 'left'))
    if (open) below.push(text('gap', t('gauge.gap'), write(gap), x((floor + plan.value) / 2), 'right'))
  }

  const upper = placeFlags(above, total)
  const lower = placeFlags(below, total)
  const top = bare ? 6 : rowCount(upper) * ROW + 4
  const foot = top + TRACK + TICKS
  const height = foot + (bare === 'all' ? 0 : floor === null ? 22 : rowCount(lower) * ROW)

  const spoken = [
    ...below.filter((b) => b.key === 'floor'),
    ...above.slice(0, 1),
    ...below.filter((b) => b.key === 'gap'),
    ...above.slice(1),
  ]

  return (
    <div ref={box} className={css.gauge}>
      <svg
        width={total}
        height={height}
        role="img"
        aria-label={spoken.map((s) => `${s.name} ${s.value}`).join(', ') + (floor === null ? `. ${noFloor ?? t('gauge.noFloor')}` : '')}
      >
        <defs>
          <pattern id={hatch} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" className={css.ground} />
            <rect width="1.5" height="6" className={css.hatch} />
          </pattern>
        </defs>

        <rect x={0} y={top} width={total} height={TRACK} className={css.track} />
        {other && other.value > plan.value && (
          <rect x={x(plan.value)} y={top} width={x(other.value - plan.value)} height={TRACK} fill={`url(#${hatch})`} />
        )}
        {floor !== null && <rect x={0} y={top} width={x(Math.min(floor, plan.value))} height={TRACK} className={css.floor} />}
        {floor === null && <rect x={0} y={top} width={x(plan.value)} height={TRACK} className={css.floor} />}
        {open && floor !== null && <rect x={x(floor)} y={top} width={x(gap)} height={TRACK} className={css.gap} />}

        {ticks.map((tick, i) => {
          // the lines of the lower texts pass here
          const free = bare === 'all' || below.every((b) => Math.abs(b.x - x(tick)) > textWidth(f.number(tick)) / 2 + 6)
          return (
            <g key={tick}>
              <line x1={x(tick)} x2={x(tick)} y1={top + TRACK} y2={top + TRACK + 4} className={css.tickLine} />
              {free && (
                <text
                  className={css.tick}
                  x={x(tick)}
                  y={top + TRACK + 16}
                  style={{ textAnchor: i === 0 ? 'start' : i === ticks.length - 1 ? 'end' : 'middle' }}
                >
                  {f.number(tick)}
                </text>
              )}
            </g>
          )
        })}

        {above.map((item, i) => {
          const place = upper[i]
          if (!place) return null
          const y = top - (place.row + 1) * ROW
          const from = bare ? 0 : through(item, place) ? y + 36 : y + 3
          return (
            <g key={item.key}>
              <line x1={item.x} x2={item.x} y1={from} y2={top + TRACK + (bare ? 4 : 0)} className={item.key === 'plan' ? css.planLine : css.otherLine} />
              {!bare && <TextBlock text={item} left={place.left} y={y} />}
            </g>
          )
        })}
        {below.map((item, i) => {
          const place = lower[i]
          if (!place) return null
          const y = foot + place.row * ROW
          const floorLine = item.key === 'floor'
          const until = bare === 'all' ? top + TRACK + 4 : through(item, place) ? y : y + ROW - 8
          if (bare === 'all' && !floorLine) return null
          return (
            <g key={item.key}>
              <line x1={item.x} x2={item.x} y1={floorLine ? top - 3 : top + TRACK} y2={until} className={floorLine ? css.floorLine : css.gapLine} />
              {bare !== 'all' && <TextBlock text={item} left={place.left} y={y} />}
            </g>
          )
        })}
        {floor === null && bare !== 'all' && (
          <text className={css.name} x={0} y={foot + 15}>
            {noFloor ?? t('gauge.noFloor')}
          </text>
        )}
      </svg>
    </div>
  )
}

function TextBlock({ text, left, y }: { text: Text; left: number; y: number }) {
  const tone = text.key === 'gap' ? css.gapText : ''
  return (
    <>
      <text className={`${css.name} ${tone}`} x={left} y={y + 14}>
        {text.name}
      </text>
      <text className={`${css.value} ${tone}`} x={left} y={y + 33}>
        {text.value}
      </text>
    </>
  )
}
