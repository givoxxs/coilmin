import type { FieldError } from '../../api/client'
import type { Settings } from '../../api/types'
import { type NumberKind, unitOf } from '../../components/NumberField'
import type { PlainKey } from '../../i18n'
import type { Format } from '../../lib/useFormat'

type NumbersOf<T> = { [K in keyof T]: T[K] extends number | null ? K : never }[keyof T]
export type RuleName = NumbersOf<Settings>

export type Rule = {
  label: PlainKey
  effect: PlainKey // one sentence: what the planner does with it
  kind: NumberKind | 'length' // 'length' is metres of strip, or feet
  unit?: 'min' | 'g/cm³' | '×'
  per?: 'h'
  // what engine/coilmin/domain.py accepts
  min?: number
  above?: number
  max?: number
  /** Where nearly every line lies. Anything else is possible, but gets a remark. */
  usual?: readonly [number, number]
}

const PERCENT = { kind: 'percent', min: 0, max: 100 } as const
const WEIGHT = { kind: 'weight', min: 0, max: 1_000_000 } as const

export const RULES: Record<RuleName, Rule> = {
  max_coil_width_mm: { label: 'rules.max_coil_width_mm', effect: 'rules.effect.max_coil_width_mm', kind: 'width', above: 0, max: 5000, usual: [300, 2200] },
  max_edge_mm: { label: 'rules.max_edge_mm', effect: 'rules.effect.max_edge_mm', kind: 'width', above: 0, max: 1000, usual: [10, 150] },
  max_runs_per_coil: { label: 'rules.max_runs_per_coil', effect: 'rules.effect.max_runs_per_coil', kind: 'integer', min: 1, max: 4, usual: [1, 2] },
  price_per_kg: { label: 'rules.price_per_kg', effect: 'rules.effect.price_per_kg', kind: 'price', above: 0, max: 1e9 },
  scrap_value_pct: { label: 'rules.scrap_value_pct', effect: 'rules.effect.scrap_value_pct', ...PERCENT, usual: [5, 70] },
  remnant_value_pct: { label: 'rules.remnant_value_pct', effect: 'rules.effect.remnant_value_pct', ...PERCENT, usual: [30, 95] },
  remnant_min_mm: { label: 'rules.remnant_min_mm', effect: 'rules.effect.remnant_min_mm', kind: 'width', above: 0, max: 5000, usual: [30, 800] },
  remnant_min_kg: { label: 'rules.remnant_min_kg', effect: 'rules.effect.remnant_min_kg', ...WEIGHT, usual: [0, 5000] },
  partial_min_run_kg: { label: 'rules.partial_min_run_kg', effect: 'rules.effect.partial_min_run_kg', ...WEIGHT, usual: [0, 10_000] },
  partial_min_return_kg: { label: 'rules.partial_min_return_kg', effect: 'rules.effect.partial_min_return_kg', ...WEIGHT, usual: [0, 15_000] },
  return_cost_pct: { label: 'rules.return_cost_pct', effect: 'rules.effect.return_cost_pct', ...PERCENT, usual: [0, 10] },
  setup_minutes: { label: 'rules.setup_minutes', effect: 'rules.effect.setup_minutes', kind: 'number', unit: 'min', min: 0, max: 1440, usual: [5, 180] },
  handling_minutes: { label: 'rules.handling_minutes', effect: 'rules.effect.handling_minutes', kind: 'number', unit: 'min', min: 0, max: 1440, usual: [2, 90] },
  line_cost_per_hour: { label: 'rules.line_cost_per_hour', effect: 'rules.effect.line_cost_per_hour', kind: 'money', per: 'h', min: 0, max: 1e12 },
  head_tail_m: { label: 'rules.head_tail_m', effect: 'rules.effect.head_tail_m', kind: 'length', min: 0, max: 200, usual: [2, 50] },
  under_pct: { label: 'rules.under_pct', effect: 'rules.effect.under_pct', ...PERCENT, usual: [0, 20] },
  over_pct: { label: 'rules.over_pct', effect: 'rules.effect.over_pct', ...PERCENT, usual: [0, 20] },
  small_order_kg: { label: 'rules.small_order_kg', effect: 'rules.effect.small_order_kg', ...WEIGHT, usual: [0, 5000] },
  small_under_pct: { label: 'rules.small_under_pct', effect: 'rules.effect.small_under_pct', ...PERCENT, usual: [0, 50] },
  small_over_pct: { label: 'rules.small_over_pct', effect: 'rules.effect.small_over_pct', ...PERCENT, usual: [0, 50] },
  shortage_factor: { label: 'rules.shortage_factor', effect: 'rules.effect.shortage_factor', kind: 'number', unit: '×', min: 0, max: 1000, usual: [2, 50] },
  stock_strip_cost_pct: { label: 'rules.stock_strip_cost_pct', effect: 'rules.effect.stock_strip_cost_pct', ...PERCENT, usual: [0, 30] },
  thickness_tolerance_mm: { label: 'rules.thickness_tolerance_mm', effect: 'rules.effect.thickness_tolerance_mm', kind: 'thickness', min: 0, max: 5, usual: [0, 0.2] },
  density_g_cm3: { label: 'rules.density_g_cm3', effect: 'rules.effect.density_g_cm3', kind: 'number', unit: 'g/cm³', above: 0, max: 25, usual: [2.6, 9] },
}

const M_PER_FT = 0.3048

/** How a rule is shown and typed: its unit, and the factor from what is stored to what is seen. */
const VI_TIME: Record<string, string> = { min: 'phút', h: 'giờ' }

/** Minutes and hours are the only units with a name of their own in Vietnamese. */
function timeUnit(unit: string, { lang }: Format): string {
  return lang === 'vi' ? (VI_TIME[unit] ?? unit) : unit
}

export function ruleUnit(rule: Rule, f: Format): { kind: NumberKind; unit: string; scale: number } {
  if (rule.kind !== 'length') {
    const unit = rule.unit ? timeUnit(rule.unit, f) : unitOf(rule.kind, f)
    return { kind: rule.kind, unit: rule.per ? `${unit}/${timeUnit(rule.per, f)}` : unit, scale: 1 }
  }
  return f.units.width === 'in' ? { kind: 'number', unit: 'ft', scale: 1 / M_PER_FT } : { kind: 'number', unit: 'm', scale: 1 }
}

export function ruleText(name: RuleName, value: number, f: Format): string {
  const rule = RULES[name]
  switch (rule.kind) {
    case 'width':
      return f.width(value)
    case 'thickness':
      return f.thickness(value)
    case 'weight':
      return f.weight(value)
    case 'price':
      return f.price(value)
    case 'money':
      return rule.per ? `${f.money(value)}/${timeUnit(rule.per, f)}` : f.money(value)
    case 'percent':
      return f.number(value) + '%'
    default: {
      const { unit, scale } = ruleUnit(rule, f)
      return `${f.number(value * scale, 2)} ${unit}`.trim()
    }
  }
}

/** "420 EUR/h": beside a price per kg, which is written in the same way. */
export const hourText = (value: number, f: Format): string =>
  `${f.number(value, 2)} ${ruleUnit(RULES.line_cost_per_hour, f).unit}`

/** What the server says about "settings.bands.2.max_cuts" belongs to the bands; about the whole, to what was changed. */
export function refusedRules(fields: readonly FieldError[], changed: string): Record<string, string> {
  return Object.fromEntries(fields.map(({ path, message }) => [path.split('.')[1] ?? changed, message]))
}

/** Whether a value lies outside of what nearly every line has. */
export function isUnusual(name: RuleName, value: number): boolean {
  const { usual } = RULES[name]
  return usual !== undefined && (value < usual[0] || value > usual[1])
}
