import type { Settings } from '../../api/types'
import type { Translate } from '../../i18n'
import type { Format } from '../../lib/useFormat'
import type { RuleName } from './rules'

const LB = 0.45359237
const INCH = 25.4

/** Weights of the priority in engine/coilmin/compile.py. */
const PRIORITY = { must: 10, normal: 1, low: 0.2 }

/**
 * What a rule comes to in money and metal, with round numbers in the user's own units. Only for rules whose effect cannot
 * be seen from the value itself.
 */
export function example(name: RuleName, s: Settings, t: Translate, f: Format): string | undefined {
  const inches = f.units.width === 'in'
  const some = f.units.weight === 'lb' ? 10_000 * LB : 5000
  const minute = s.line_cost_per_hour / 60
  const share = (pct: number) => (some * s.price_per_kg * pct) / 100
  const range = (kg: number, under: number, over: number) =>
    t('rules.example.tolerance', { weight: f.weight(kg), least: f.weight(kg * (1 - under / 100)), most: f.weight(kg * (1 + over / 100)) })

  switch (name) {
    case 'scrap_value_pct':
      return t('rules.example.scrap', {
        weight: f.weight(some), value: f.money(share(s.scrap_value_pct)), loss: f.money(share(100 - s.scrap_value_pct)),
      })
    case 'remnant_value_pct':
      return s.remnant_value_pct <= s.scrap_value_pct
        ? t('rules.example.worthless')
        : t('rules.example.leftover', {
            weight: f.weight(some), value: f.money(share(s.remnant_value_pct)), loss: f.money(share(100 - s.remnant_value_pct)),
          })
    case 'return_cost_pct':
      return t('rules.example.return', { weight: f.weight(some), cost: f.money(share(s.return_cost_pct)) })
    case 'setup_minutes':
      return t('rules.example.setup', { cost: f.money(s.setup_minutes * minute) })
    case 'handling_minutes':
      return t('rules.example.handling', { cost: f.money(s.handling_minutes * minute) })
    case 'line_cost_per_hour':
      return s.line_cost_per_hour === 0 ? t('rules.example.freeTime') : undefined
    case 'head_tail_m': {
      const [width, thickness] = inches ? [48 * INCH, 0.08 * INCH] : [1250, 2]
      return t('rules.example.headTail', {
        width: f.width(width),
        thickness: f.thickness(thickness),
        weight: f.weight((s.head_tail_m * width * thickness * s.density_g_cm3) / 1000),
      })
    }
    case 'over_pct':
      return range(Math.max(some, 2 * s.small_order_kg), s.under_pct, s.over_pct)
    case 'small_order_kg':
      return s.small_order_kg === 0 ? t('rules.example.noSmall') : undefined
    case 'small_over_pct':
      return s.small_order_kg === 0 ? undefined : range(s.small_order_kg / 2, s.small_under_pct, s.small_over_pct)
    case 'shortage_factor': {
      const under = some < s.small_order_kg ? s.small_under_pct : s.under_pct
      const cost = s.shortage_factor * share(100 - under)
      return t('rules.example.shortage', {
        weight: f.weight(some),
        normal: f.money(cost * PRIORITY.normal),
        must: f.money(cost * PRIORITY.must),
        low: f.money(cost * PRIORITY.low),
      })
    }
    case 'stock_strip_cost_pct':
      return t('rules.example.stockStrip', { weight: f.weight(some), cost: f.money(share(s.stock_strip_cost_pct)) })
    case 'thickness_tolerance_mm': {
      const thickness = inches ? 0.06 * INCH : 1.5
      return t('rules.example.thickness', {
        thickness: f.thickness(thickness),
        least: f.thickness(Math.max(0, thickness - s.thickness_tolerance_mm)),
        most: f.thickness(thickness + s.thickness_tolerance_mm),
      })
    }
    default:
      return undefined
  }
}
