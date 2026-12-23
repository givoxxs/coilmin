import { createContext, type ReactNode, useContext, useMemo } from 'react'
import type { Issue, Lang, Problem, RunProblem, Settings } from '../api/types'
import { issueText, problemText, runProblemText } from '../i18n/describe'
import { useI18n } from '../i18n'
import {
  formatDate, formatDateTime, formatDuration, formatMoney, formatNumber, formatPercent, formatPrice, formatThickness,
  formatWeight, formatWidth,
} from './format'
import { type Units, unitsOf } from './units'

const UnitsContext = createContext<Units>({ width: 'mm', weight: 'kg', currency: 'USD' })

/** Everything inside shows widths, weights and money the way these settings say. The batch screen sets it for its tabs. */
export function UnitsProvider({ settings, children }: {
  settings: Pick<Settings, 'width_unit' | 'weight_unit' | 'currency'>
  children: ReactNode
}) {
  const { width_unit, weight_unit, currency } = settings
  const units = useMemo(() => unitsOf({ width_unit, weight_unit, currency }), [width_unit, weight_unit, currency])
  return <UnitsContext value={units}>{children}</UnitsContext>
}

export type Format = {
  units: Units
  lang: Lang
  /** Pass `{unit: false}` in table cells whose heading already names the unit. */
  width: (mm: number, show?: { unit?: boolean }) => string
  thickness: (mm: number, show?: { unit?: boolean }) => string
  weight: (kg: number, show?: { unit?: boolean }) => string
  price: (perKg: number, show?: { unit?: boolean }) => string
  money: (value: number, digits?: number) => string
  percent: (value: number | null, digits?: number) => string
  number: (value: number, digits?: number) => string
  date: (iso: string) => string
  dateTime: (iso: string) => string
  duration: (seconds: number) => string
  issue: (issue: Issue) => string
  problem: (problem: Problem) => string
  runProblem: (problem: RunProblem) => string
}

/** All formatters, bound to the user's language and the units of the surrounding UnitsProvider. */
export function useFormat(): Format {
  const units = useContext(UnitsContext)
  const { lang } = useI18n()
  return useMemo<Format>(
    () => ({
      units,
      lang,
      width: (mm, show) => formatWidth(mm, units, lang, show),
      thickness: (mm, show) => formatThickness(mm, units, lang, show),
      weight: (kg, show) => formatWeight(kg, units, lang, show),
      price: (perKg, show) => formatPrice(perKg, units, lang, show),
      money: (value, digits) => formatMoney(value, units, lang, digits),
      percent: (value, digits) => formatPercent(value, lang, digits),
      number: (value, digits) => formatNumber(value, lang, digits),
      date: (iso) => formatDate(iso, lang),
      dateTime: (iso) => formatDateTime(iso, lang),
      duration: (seconds) => formatDuration(seconds, lang),
      issue: (issue) => issueText(issue, units, lang),
      problem: (problem) => problemText(problem, lang),
      runProblem: (problem) => runProblemText(problem, units, lang),
    }),
    [units, lang],
  )
}
