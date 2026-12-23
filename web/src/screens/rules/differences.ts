import type { Band, Settings, Substitution } from '../../api/types'
import type { Translate } from '../../i18n'
import type { Format } from '../../lib/useFormat'
import { sameSubstitution } from './bands'
import { type RuleName, RULES, ruleText } from './rules'

/** One line of a comparison of two sets of rules, in words. */
export type Difference = { label: string; before: string; after: string }

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

export function sameRules(a: Settings, b: Settings): boolean {
  return changedFields(a, b).length === 0
}

/** Everything but the name, which says whose rules they are and is no rule. */
export function changedFields(before: Settings, after: Settings): (keyof Settings)[] {
  const fields = Object.keys(before) as (keyof Settings)[]
  return fields.filter((field) => field !== 'name' && !sameValue(before[field], after[field]))
}

const sameValue = (a: unknown, b: unknown) =>
  typeof a === 'number' && typeof b === 'number' ? Math.abs(a - b) <= 1e-9 * Math.max(Math.abs(a), Math.abs(b)) : same(a, b)

export function differences(before: Settings, after: Settings, t: Translate, f: Format): Difference[] {
  return changedFields(before, after).flatMap((field): Difference[] => {
    if (field === 'bands') return bandDifferences(before.bands, after.bands, t, f)
    if (field === 'substitutions') return gradeDifferences(before.substitutions, after.substitutions, t)
    const label = fieldLabel(field, t)
    return [{ label, before: valueText(field, before[field], t, f), after: valueText(field, after[field], t, f) }]
  })
}

const OTHERS = {
  currency: 'rules.currency',
  width_unit: 'rules.width_unit',
  weight_unit: 'rules.weight_unit',
  keep_remnants: 'rules.keep_remnants',
  allow_partial: 'rules.allow_partial',
  bands: 'rules.bands',
  substitutions: 'rules.substitutions',
  name: 'rules.name',
} as const

const isOther = (field: keyof Settings): field is keyof typeof OTHERS => Object.hasOwn(OTHERS, field)

export function fieldLabel(field: keyof Settings, t: Translate): string {
  return isOther(field) ? t(OTHERS[field]) : t(RULES[field as RuleName].label)
}

function valueText(field: keyof Settings, value: Settings[keyof Settings], t: Translate, f: Format): string {
  if (typeof value === 'boolean') return t(value ? 'data.yes' : 'data.no')
  if (value === null) return t('rules.noLimit')
  return typeof value === 'number' ? ruleText(field as RuleName, value, f) : String(value)
}

function bandDifferences(before: readonly Band[], after: readonly Band[], t: Translate, f: Format): Difference[] {
  const tops = new Set([...before, ...after].map((b) => b.max_thickness_mm))
  const text = (bands: readonly Band[], top: number | null) => {
    const band = bands.find((b) => b.max_thickness_mm === top)
    return band
      ? t('rules.bandText', { trim: f.width(band.edge_trim_mm), cuts: band.max_cuts, strip: f.width(band.min_strip_mm) })
      : t('rules.noRow')
  }
  return [...tops]
    .toSorted((a, b) => (a ?? Infinity) - (b ?? Infinity))
    .map((top) => ({
      label: top === null ? t('rules.bandThicker') : t('rules.bandUpTo', { thickness: f.thickness(top) }),
      before: text(before, top),
      after: text(after, top),
    }))
    .filter((d) => d.before !== d.after)
}

const has = (list: readonly Substitution[], s: Substitution) => list.some((x) => sameSubstitution(x, s))

function gradeDifferences(before: readonly Substitution[], after: readonly Substitution[], t: Translate): Difference[] {
  const line = (s: Substitution, was: boolean): Difference => ({
    label: t('rules.gradeFrom', { order: s.order_grade, coil: s.coil_grade }),
    before: t(was ? 'rules.allowed' : 'rules.notAllowed'),
    after: t(was ? 'rules.notAllowed' : 'rules.allowed'),
  })
  return [
    ...before.filter((s) => !has(after, s)).map((s) => line(s, true)),
    ...after.filter((s) => !has(before, s)).map((s) => line(s, false)),
  ]
}
