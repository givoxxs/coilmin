import { useMemo } from 'react'
import type { Advice, AdviceWidth } from '../../api/types'
import { Notice } from '../../components/Notice'
import { type Column, Table } from '../../components/Table'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import { WidthChart } from './WidthChart'
import css from './WidthPanel.module.css'
import { bestInStock, bestRanges, type Range, SAME_PCT } from './widths'

const RANGES_LISTED = 3
const GOOD_ENOUGH = 2 * SAME_PCT

/** Loss by coil width for the orders of one grade and thickness. */
export function WidthPanel({ advice }: { advice: Advice }) {
  const { t } = useI18n()
  const f = useFormat()
  const { grade, thickness_mm, orders, weight_kg, widths, stock_widths_mm, unserved_orders, left_out_orders } = advice
  const ranges = useMemo(() => bestRanges(widths), [widths])
  const [best] = ranges
  const stock = bestInStock(widths)
  const tooNarrow = stock_widths_mm.filter((mm) => mm < (widths[0]?.width_mm ?? 0))

  const written = ({ from_mm, to_mm }: Range) =>
    from_mm === to_mm ? f.width(from_mm) : t('buying.range', { from: f.width(from_mm, { unit: false }), to: f.width(to_mm) })

  const columns: Column<AdviceWidth>[] = [
    { key: 'width', header: t('buying.width'), unit: f.units.width, align: 'right', width: 130, sort: (w) => w.width_mm, cell: (w) => f.width(w.width_mm, { unit: false }) },
    { key: 'loss', header: t('buying.loss'), align: 'right', width: 150, sort: (w) => w.loss_pct, cell: (w) => f.percent(w.loss_pct) },
    ...(stock
      ? [{ key: 'stock', header: t('buying.inStock'), sort: (w: AdviceWidth) => Number(!w.in_stock), cell: (w: AdviceWidth) => (w.in_stock ? t('buying.inStock') : '') }]
      : []),
  ]
  const nothing = stock_widths_mm.length === 0

  const verdict = !best
    ? null
    : !stock
      ? t(nothing ? 'buying.verdict.notInStock' : 'buying.verdict.none', { range: written(best), best: f.percent(best.loss_pct) })
      : stock.loss_pct - best.loss_pct <= GOOD_ENOUGH && unserved_orders === 0
        ? t('buying.verdict.fine', { stock: f.width(stock.width_mm), loss: f.percent(stock.loss_pct), best: f.percent(best.loss_pct) })
        : t('buying.verdict.gain', { range: written(best), best: f.percent(best.loss_pct), stock: f.width(stock.width_mm), loss: f.percent(stock.loss_pct) })

  return (
    <section className={`panel ${css.panel}`}>
      <div className={css.head}>
        <h3>
          {grade} {f.thickness(thickness_mm)}
        </h3>
        {orders > 0 && (
          <span className="muted">
            {t('count.orders', { count: orders })}, {f.weight(weight_kg)}
            {!nothing && unserved_orders > 0 && (
              <span className={css.unserved}>
                . {t('buying.unserved', { count: unserved_orders, weight: f.weight(advice.unserved_kg) })}
              </span>
            )}
          </span>
        )}
      </div>
      {verdict && (
        <>
          <p className={css.verdict}>{verdict}</p>
          <dl className={css.facts}>
            <div>
              <dt>{t('buying.best')}</dt>
              {ranges.slice(0, RANGES_LISTED).map((range, i) => (
                <dd key={range.from_mm} className={i === 0 ? css.best : undefined}>
                  {written(range)} <span className="muted">{f.percent(range.loss_pct)}</span>
                </dd>
              ))}
            </div>
            <div>
              <dt>{t('buying.stock')}</dt>
              {nothing && <dd>{t('buying.noStock')}</dd>}
              {widths
                .filter((w) => w.in_stock)
                .map((w) => (
                  <dd key={w.width_mm}>
                    {f.width(w.width_mm)} <span className="muted">{f.percent(w.loss_pct)}</span>
                  </dd>
                ))}
              {tooNarrow.map((mm) => (
                <dd key={mm}>
                  {f.width(mm)} <span className="muted">{t('buying.tooNarrow')}</span>
                </dd>
              ))}
            </div>
          </dl>
          <WidthChart widths={widths} label={`${grade} ${f.thickness(thickness_mm)}. ${verdict}`} />
          <details>
            <summary>{t('buying.asTable')}</summary>
            <Table label={t('buying.asTable')} columns={columns} rows={widths} rowKey={(w) => String(w.width_mm)} height={280} />
          </details>
        </>
      )}
      {advice.skipped > 0 && <p className="muted small">{t('buying.skipped', { count: advice.skipped })}</p>}
      {left_out_orders > 0 && (
        <Notice tone="warning">{t('buying.leftOut', { count: left_out_orders, weight: f.weight(advice.left_out_kg) })}</Notice>
      )}
    </section>
  )
}
