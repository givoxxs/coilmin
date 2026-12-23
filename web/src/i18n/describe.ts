import { asApiError } from '../api/client'
import type { Issue, Lang, Params, Problem, RunProblem } from '../api/types'
import { formatThickness, formatWeight, formatWidth } from '../lib/format'
import type { Units } from '../lib/units'
import { hasText, translate } from './index'

/** `_mm` and `_kg` parameters in the user's units, everything else as it is. */
export function localized(params: Params, units: Units, lang: Lang): Record<string, string> {
  return Object.fromEntries(
    Object.entries(params).map(([name, value]) => {
      if (typeof value === 'string') return [name, value]
      if (name === 'nearest_mm') return [name, formatThickness(value, units, lang)]
      if (name.endsWith('_mm')) return [name, formatWidth(value, units, lang)]
      if (name.endsWith('_kg')) return [name, formatWeight(value, units, lang)]
      return [name, String(value)]
    }),
  )
}

/** What is wrong with a coil or an order, in the user's language and units. */
export function issueText(issue: Issue, units: Units, lang: Lang): string {
  const key = `issue.${issue.code}`
  return hasText(key) ? translate(lang, key, localized(issue.params, units, lang)) : issue.message
}

/** A typed-in run that names an unknown coil or order (`Check.run_problems`). */
export function runProblemText(problem: RunProblem, units: Units, lang: Lang): string {
  const key = `problem.${problem.code}`
  return hasText(key) ? translate(lang, key, localized(problem.params, units, lang)) : problem.message
}

/** A broken rule R1 to R9 of a plan (`View.problems`), with the place it happens. */
export function problemText(problem: Problem, lang: Lang): string {
  const key = `rule.${problem.code}`
  const what = hasText(key) ? translate(lang, key) : problem.message
  return `${whereText(problem.where, lang)}: ${what}`
}

/** "run 3, coil C-17" as the planner reports places, in the user's language. */
export function whereText(where: string, lang: Lang): string {
  const run = /^run (\d+)(?:, coil (.+))?$/.exec(where)
  if (run?.[2]) return translate(lang, 'where.runCoil', { run: run[1], coil: run[2] })
  if (run) return translate(lang, 'where.run', { run: run[1] })
  const row = /^(coil|order) (.+)$/.exec(where)
  if (row?.[1] === 'coil') return translate(lang, 'where.coil', { coil: row[2] })
  if (row) return translate(lang, 'where.order', { order: row[2] })
  return where
}

type Coded = { code: string; message: string; params?: Record<string, unknown> }

const isCoded = (e: unknown): e is Coded => typeof e === 'object' && e !== null && 'code' in e && 'message' in e

/**
 * Why something failed, in the user's language: for what a call throws, an `error` event of a job and `Job.error`.
 * Falls back to the server's English text for codes we do not know.
 */
export function errorText(error: unknown, lang: Lang): string {
  const e: Coded = isCoded(error) ? error : asApiError(error)
  const key = `error.${e.code}`
  return hasText(key) ? translate(lang, key, e.params as Record<string, string | number> | undefined) : e.message
}
