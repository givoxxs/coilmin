import { type KeyboardEvent, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ViewOrder, ViewRun } from '../api/types'
import { useI18n } from '../i18n'
import { type CoilGroup, groupPieces, usedShare } from '../lib/coilGroups'
import { STRIP_FONT, textWidth, useFontsReady } from '../lib/measure'
import { stripColor, type StripColors } from '../lib/stripColors'
import { type Format, useFormat } from '../lib/useFormat'
import { useWidth } from '../lib/useWidth'
import css from './CoilBar.module.css'
import { placeNear } from './popover'

const GAUGE = 10 // the narrow bar at the right that shows the used length
const GAUGE_GAP = 8
const CAPTION = 22 // height of the bracket and the text under the strips
const PAD = 5 // free pixels a label needs around it

export type CoilBarProps = {
  run: Pick<ViewRun, 'coil' | 'width_mm' | 'pieces' | 'consumed_kg' | 'coil_kg' | 'rest_kg' | 'whole' | 'segments'>
  colors: StripColors // from assignStripColors(view.runs), the same for the whole plan
  /** The widest coil of a list: all bars then share one scale and coil widths can be compared by eye. */
  scaleMm?: number
  /** Adds the customer to the details. */
  orders?: ReadonlyMap<string, Pick<ViewOrder, 'customer'>>
  /** The strips of this order get a frame. */
  selected?: string | null
  onSelect?: (order: string) => void
  /** Lower and without the line of order names, for long lists. */
  dense?: boolean
  /** On paper nobody can point at a strip: the orders whose name did not fit are written below. */
  spelled?: boolean
}

/**
 * A coil seen from the front, drawn to scale across its width: edge trim and scrap hatched, strips in the colour of
 * their order with their width, a kept leftover dotted. The narrow bar at the right is the length of the coil: filled as
 * far as this run uses it, one block for each length the run is cut into, dotted where the rest goes back to stock.
 */
export function CoilBar({ run, colors, scaleMm, orders, selected = null, onSelect, dense, spelled }: CoilBarProps) {
  const { t } = useI18n()
  const f = useFormat()
  const box = useRef<HTMLDivElement>(null)
  const total = useWidth(box, 640)
  useFontsReady()
  const patterns = useId()
  const [focused, setFocused] = useState(0)
  const [shown, setShown] = useState<{ group: number; anchor: SVGGElement } | null>(null)

  useEffect(() => {
    if (!shown) return undefined
    // moving to a strip with the keyboard can scroll the page itself; then the details go along
    const hide = () => !shown.anchor.matches(':focus-visible') && setShown(null)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
    }
  }, [shown])

  const groups = useMemo(() => groupPieces(run.pieces), [run.pieces])
  const height = dense ? 24 : 34
  // strips that together are wider than their coil begin before it and end behind it; they too stay inside the drawing
  const ends = run.pieces.flatMap((p) => [p.from_mm, p.to_mm])
  const start = Math.min(0, ...ends)
  const reach = Math.max(run.width_mm, ...ends) - start
  const scale = Math.max(0, total - GAUGE - GAUGE_GAP) / Math.max(scaleMm ?? run.width_mm, reach)
  const at = (mm: number) => (mm - start) * scale
  const unnamed = spelled ? groups.filter((g) => g.order !== null && !captionOf(g, at(g.to_mm) - at(g.from_mm), t, f)?.includes(g.order)) : []

  const summary = t('coil.summary', {
    coil: run.coil,
    width: f.width(run.width_mm),
    pieces: [...groups.filter((g) => g.kind !== 'edge').map((g) => title(g, t, f)), lengthText(run, t, f)].join(', '),
  })

  const keys = (e: KeyboardEvent<SVGGElement>, group: number) => {
    const next = { ArrowRight: group + 1, ArrowLeft: group - 1, Home: 0, End: groups.length - 1 }[e.key]
    const order = groups[group]?.order
    if (next !== undefined) {
      e.stopPropagation()
      const target = Math.max(0, Math.min(groups.length - 1, next))
      setFocused(target)
      box.current?.querySelectorAll<SVGGElement>('[data-group]')[target]?.focus()
    } else if ((e.key === 'Enter' || e.key === ' ') && order && onSelect) onSelect(order)
    else if (e.key === 'Escape' && shown) setShown(null)
    else return
    e.preventDefault()
  }

  return (
    <div ref={box} className={css.bar} role="group" aria-label={summary}>
      {/* the box lets paper, which is narrower than the window, shrink the drawing */}
      <svg width={total} height={height + (dense ? 0 : CAPTION)} viewBox={`0 0 ${total} ${height + (dense ? 0 : CAPTION)}`}>
        <defs>
          <pattern id={`${patterns}h`} width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="5" height="5" className={css.trimGround} />
            <rect width="1.6" height="5" className={css.trimLine} />
          </pattern>
          <pattern id={`${patterns}d`} width="5" height="5" patternUnits="userSpaceOnUse">
            <rect width="5" height="5" className={css.keptGround} />
            <circle cx="2.5" cy="2.5" r="0.9" className={css.keptDot} />
          </pattern>
        </defs>
        {groups.map((g, i) => {
          const chosen = selected !== null && g.order === selected
          const pickable = onSelect !== undefined && g.order !== null
          return (
            <g
              key={g.from_mm}
              data-group={i}
              role={pickable ? 'button' : 'img'}
              tabIndex={i === Math.min(focused, groups.length - 1) ? 0 : -1}
              aria-label={title(g, t, f)}
              aria-pressed={pickable ? chosen : undefined}
              className={[css.group, pickable && css.pick, chosen && css.chosen, selected !== null && !chosen && g.order !== null && css.dim].filter(Boolean).join(' ')}
              onClick={(e) => {
                if (!pickable || !g.order) return
                e.stopPropagation()
                onSelect(g.order)
              }}
              onKeyDown={(e) => keys(e, i)}
              onPointerMove={(e) => {
                // Scrolling can bring another strip under a stationary pointer.
                if (e.pointerType !== 'touch' && shown?.anchor !== e.currentTarget) setShown({ group: i, anchor: e.currentTarget })
              }}
              onPointerLeave={() => setShown(null)}
              onFocus={(e) => {
                setFocused(i)
                if (e.currentTarget.matches(':focus-visible')) setShown({ group: i, anchor: e.currentTarget })
              }}
              onBlur={() => setShown(null)}
            >
              <GroupShape group={g} at={at} height={height} colors={colors} patterns={patterns} f={f} />
              {!dense && <Caption group={g} x0={at(g.from_mm)} x1={at(g.to_mm)} top={height} t={t} f={f} />}
            </g>
          )
        })}
        <Length run={run} x={total - GAUGE} height={height} patterns={patterns} label={lengthText(run, t, f)} />
      </svg>
      {unnamed.length > 0 && (
        <div className={css.spelled}>
          {unnamed.map((g) => `${g.count} × ${f.width(g.width_mm, { unit: false })} ${g.order}`).join(', ')}
        </div>
      )}
      {shown && groups[shown.group] && (
        <Details group={groups[shown.group] as CoilGroup} run={run} anchor={shown.anchor} colors={colors} orders={orders} />
      )}
    </div>
  )
}

type T = ReturnType<typeof useI18n>['t']

/** "5 × 149 mm for order SO-7781", "Edge trim 7 mm" */
function title(g: CoilGroup, t: T, f: Format): string {
  if (g.kind === 'strip') return t('coil.groupLabel', { count: g.count, width: f.width(g.width_mm), order: g.order ?? '' })
  return `${t(`piece.${g.kind}`)} ${f.width(g.width_mm)}`
}

function lengthText(run: CoilBarProps['run'], t: T, f: Format): string {
  if (run.whole) return t('coil.whole')
  return t('coil.part', { percent: f.percent(usedShare(run) * 100, 0), rest: f.weight(run.rest_kg) })
}

function GroupShape({ group, at, height, colors, patterns, f }: {
  group: CoilGroup
  at: (mm: number) => number
  height: number
  colors: StripColors
  patterns: string
  f: Format
}) {
  const [x0, x1] = [at(group.from_mm), at(group.to_mm)]
  const ring = <rect className={css.ring} x={x0} y={0} width={Math.max(1, x1 - x0)} height={height} rx={1} />
  if (group.kind !== 'strip') {
    const fill = `url(#${patterns}${group.kind === 'remnant' ? 'd' : 'h'})`
    return (
      <>
        <rect x={x0} y={0} width={Math.max(1, x1 - x0)} height={height} fill={fill} />
        {/* the scrap strip and the leftover are cut off too, so they get an outline; the edge falls away */}
        {group.kind !== 'edge' && (
          <rect x={x0 + 0.5} y={0.5} width={Math.max(0, x1 - x0 - 1)} height={height - 1} className={css.outline} />
        )}
        {ring}
      </>
    )
  }
  const { fill, ink } = stripColor(colors, group.order ?? '')
  const label = f.width(group.width_mm, { unit: false })
  const long = textWidth(label, STRIP_FONT)
  return (
    <>
      {group.pieces.map((p) => {
        const [x, w] = [at(p.from_mm), at(p.to_mm) - at(p.from_mm)]
        const cut = w > 4 ? 1 : 0.3 // the knife line between two strips
        const middle = x + w / 2
        const upright = long + PAD <= w ? false : w >= 14 && long + PAD <= height ? true : null
        return (
          <g key={p.from_mm}>
            <rect x={x + cut / 2} y={0} width={Math.max(0.5, w - cut)} height={height} fill={fill} />
            {upright !== null && (
              <text
                className={css.width}
                fill={ink}
                x={middle}
                y={height / 2}
                dy="0.35em"
                transform={upright ? `rotate(-90 ${middle} ${height / 2})` : undefined}
              >
                {label}
              </text>
            )}
          </g>
        )
      })}
      {ring}
    </>
  )
}

/** The longest of the possible texts that fits under a group: "5 × SO-7781", "SO-7781", "× 5". */
function captionOf(group: CoilGroup, width: number, t: T, f: Format): string | undefined {
  const texts =
    group.kind === 'strip'
      ? [group.count > 1 ? `${group.count} × ${group.order}` : `${group.order}`, `${group.order}`, `×${group.count}`]
      : group.kind === 'edge'
        ? []
        : [title(group, t, f), f.width(group.width_mm, { unit: false })]
  return texts.find((candidate) => textWidth(candidate) <= width - 2)
}

function Caption({ group, x0, x1, top, t, f }: { group: CoilGroup; x0: number; x1: number; top: number; t: T; f: Format }) {
  const text = captionOf(group, x1 - x0, t, f)
  if (group.kind === 'edge') return null
  return (
    <>
      <path className={css.bracket} d={`M${x0 + 1.5} ${top + 3}v3H${Math.max(x0 + 2, x1 - 1.5)}v-3`} />
      {text && (
        <text className={css.caption} x={(x0 + x1) / 2} y={top + 18}>
          {text}
        </text>
      )}
    </>
  )
}

function Length({ run, x, height, patterns, label }: {
  run: CoilBarProps['run']
  x: number
  height: number
  patterns: string
  label: string
}) {
  const used = Math.max(1, usedShare(run) * height)
  const blocks = Math.min(run.segments, Math.floor(used / 3)) || 1
  return (
    <g>
      <title>{label}</title>
      {!run.whole && <rect x={x} y={0} width={GAUGE} height={height} fill={`url(#${patterns}d)`} />}
      {Array.from({ length: blocks }, (_, i) => (
        <rect key={i} x={x} y={(i * used) / blocks} width={GAUGE} height={used / blocks - (i < blocks - 1 ? 1 : 0)} className={css.used} />
      ))}
      <rect x={x + 0.5} y={0.5} width={GAUGE - 1} height={height - 1} className={css.outline} />
    </g>
  )
}

function Details({ group, run, anchor, colors, orders }: {
  group: CoilGroup
  run: CoilBarProps['run']
  anchor: SVGGElement
  colors: StripColors
  orders: CoilBarProps['orders']
}) {
  const { t } = useI18n()
  const f = useFormat()
  const tip = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (!tip.current) return undefined
    const popup = tip.current
    const place = () => {
      const box = anchor.getBoundingClientRect()
      popup.style.visibility = box.bottom < 0 || box.top > innerHeight ? 'hidden' : ''
      placeNear(popup, box, { side: 'below', align: 'center', distance: 6 })
    }
    popup.showPopover()
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [anchor])
  const customer = group.order === null ? '' : (orders?.get(group.order)?.customer ?? '')
  const weight = group.coil_kg === null ? null : f.weight(group.coil_kg)
  return (
    <div ref={tip} popover="manual" role="presentation" className={css.tip}>
      <strong>
        {group.order !== null && <span className={css.swatch} style={{ background: stripColor(colors, group.order).fill }} />}
        {title(group, t, f)}
      </strong>
      {customer && <div>{customer}</div>}
      <div>{t('coil.position', { from: f.width(group.from_mm), to: f.width(group.to_mm) })}</div>
      {weight && (
        <div>{run.segments > 1 ? t('coil.eachCut', { weight, count: run.segments }) : t('coil.each', { weight })}</div>
      )}
      {group.kind === 'scrap' && <div>{t('piece.scrapHint')}</div>}
      <div className="muted">{lengthText(run, t, f)}</div>
    </div>
  )
}

/** An order id with its colour, for tables and lists beside the coils. */
export function OrderMark({ order, colors }: { order: string; colors: StripColors }) {
  return (
    <span className={css.mark}>
      <span className={css.swatch} style={{ background: stripColor(colors, order).fill }} />
      {order}
    </span>
  )
}
