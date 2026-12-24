import type { AdviceWidth } from '../../api/types'
import { useI18n } from '../../i18n'
import { scaleFor } from '../../lib/gaugeLayout'
import { STRIP_FONT, textWidth } from '../../lib/measure'
import { toMm } from '../../lib/units'
import { useFormat } from '../../lib/useFormat'
import { ChartFrame, type Scales } from '../plan/ChartFrame'
import css from './WidthChart.module.css'
import { splitAtTop, topLoss, widthTicks } from './widths'

const ROOM_BELOW = 20 // from the point to the foot of a text under it

/** Lowest possible loss for every width as a line, the widths in stock and the best one as points on it. */
export function WidthChart({ widths, label }: { widths: readonly AdviceWidth[]; label: string }) {
  const { t } = useI18n()
  const f = useFormat()
  const [from, to] = [widths[0]?.width_mm ?? 0, widths.at(-1)?.width_mm ?? 1]
  const { end, ticks } = scaleFor(topLoss(widths), 4)
  const digits = (ticks[1] ?? 1) < 1 ? 1 : 0
  const best = widths.reduce((a, b) => (b.loss_pct < a.loss_pct ? b : a))
  const stock = widths.filter((w) => w.in_stock)
  const { inside, above } = splitAtTop(widths.map((w) => [w.width_mm, w.loss_pct]), end)

  return (
    <div>
      <div className={css.keys} aria-hidden="true">
        {stock.length > 0 && (
          <span className={css.key}>
            <i className={css.inStock} />
            {t('buying.inStock')}
          </span>
        )}
        <span className={css.key}>
          <i className={css.lowest} />
          {t('buying.lowest')}
        </span>
        {above.length > 0 && (
          <span className={css.key}>
            <i className={css.beyond} />
            {t('buying.clipped', { top: f.percent(end, digits) })}
          </span>
        )}
      </div>
      <ChartFrame
        label={label}
        height={220}
        x={{
          from,
          to,
          ticks: widthTicks(from, to, toMm(1, f.units.width), 7),
          format: (mm) => f.width(mm, { unit: false }),
          title: `${t('buying.width')}, ${f.units.width}`,
        }}
        y={{ to: end, ticks, format: (value) => f.percent(value, digits) }}
        stops={widths.map((w) => w.width_mm)}
        readout={(i) => {
          const w = widths[i]
          return (
            w && (
              <>
                <div>
                  {f.width(w.width_mm)}
                  {w.in_stock && `, ${t('buying.inStock')}`}
                </div>
                <div>
                  <strong>{f.percent(w.loss_pct)}</strong> {t('buying.lossShort')}
                </div>
              </>
            )
          )
        }}
      >
        {(scales) => (
          <>
            <path
              className={css.above}
              d={above.map(({ from: a, to: b }) => `M${scales.x(a)} ${scales.top}H${scales.x(b)}`).join('')}
            />
            <path
              className={css.line}
              d={inside.map((part) => part.map(([mm, pct], i) => `${i ? 'L' : 'M'}${scales.x(mm)} ${scales.y(pct)}`).join('')).join('')}
            />
            {!best.in_stock && <Dot scales={scales} width={best} className={css.lowest} />}
            {labelled(stock, widths, scales, (w) => f.width(w.width_mm, { unit: false })).map(({ width, text, y }) => (
              <g key={width.width_mm}>
                <Dot scales={scales} width={width} className={css.inStock} />
                {text && (
                  <text className={css.name} x={scales.x(width.width_mm)} y={y}>
                    {text}
                  </text>
                )}
              </g>
            ))}
          </>
        )}
      </ChartFrame>
    </div>
  )
}

function Dot({ scales, width, className }: { scales: Scales; width: AdviceWidth; className?: string }) {
  return <circle cx={scales.x(width.width_mm)} cy={scales.y(width.loss_pct)} r={5} className={`${css.dot} ${className}`} />
}

/** Writes the width of a point where the line leaves room for it; of points too close together only the first gets a text. */
function labelled(stock: readonly AdviceWidth[], all: readonly AdviceWidth[], scales: Scales, write: (w: AdviceWidth) => string) {
  let free = Number.NEGATIVE_INFINITY
  return stock.map((width) => {
    const text = write(width)
    const [x, y, half] = [scales.x(width.width_mm), scales.y(width.loss_pct), textWidth(text, STRIP_FONT) / 2 + 3]
    const fits = x - half >= free
    if (fits) free = x + half
    // the line beside the point: how much of it would run through the text above, and through the one below
    const beside = all.filter((w) => Math.abs(scales.x(w.width_mm) - x) <= half + 4).map((w) => scales.y(w.loss_pct) - y)
    const [above, below] = [beside.filter((d) => d < -4).length, beside.filter((d) => d > 4).length]
    const down = below < above && y + ROOM_BELOW < scales.bottom
    return { width, text: fits ? text : null, y: down ? y + ROOM_BELOW : Math.max(scales.top + 4, y - 11) }
  })
}
