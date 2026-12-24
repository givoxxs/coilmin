import { renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../api/client'
import type { Issue } from '../api/types'
import { demo } from '../fixtures/demo'
import { commonEn } from './common.en'
import { commonVi } from './common.vi'
import { dataEn } from './data.en'
import { dataVi } from './data.vi'
import { errorText, issueText, problemText, runProblemText } from './describe'
import { hasText, I18nProvider, translate, useI18n } from './index'
import { planEn } from './plan.en'
import { planVi } from './plan.vi'

type Entry = string | { one?: string; other: string }

const areas: [string, Record<string, Entry>, Record<string, Entry>][] = [
  ['common', commonEn, commonVi],
  ['data', dataEn, dataVi],
  ['plan', planEn, planVi],
]
const forms = (entry: Entry | undefined) => (entry === undefined ? [] : typeof entry === 'string' ? [entry] : Object.values(entry))
const holes = (text: string) => [...new Set(text.match(/\{\w+\}/g))].toSorted()
const plain = (text: string) => text.replaceAll('\u00a0', ' ')

const metric = { width: 'mm', weight: 'kg', currency: 'EUR' } as const
const inch = { width: 'in', weight: 'lb', currency: 'USD' } as const

describe.each(areas)('the %s texts', (_, en, vi) => {
  it('have the same placeholders in both languages', () => {
    for (const [key, entry] of Object.entries(en)) {
      const wanted = holes(forms(entry).at(-1) ?? '')
      for (const text of forms(vi[key])) expect(holes(text), key).toEqual(wanted)
    }
  })

  it('are never empty and never shout', () => {
    for (const [key, entry] of [...Object.entries(en), ...Object.entries(vi)]) {
      for (const text of forms(entry)) {
        expect(text.trim(), key).toBe(text)
        expect(text, key).not.toBe('')
        expect(text, key).not.toMatch(/!/)
      }
    }
  })
})

it('no text calls a plan the best one, because nobody has proven that', () => {
  for (const [, en, vi] of areas) {
    for (const [key, entry] of [...Object.entries(en), ...Object.entries(vi)]) {
      for (const text of forms(entry)) expect(text, key).not.toMatch(/best plan(?! so far)|kế hoạch tốt nhất(?! đến lúc này)/i)
    }
  }
})

it('the texts beside the label Cận dưới use the same name for it', () => {
  for (const text of [commonVi['gauge.noFloor'], planVi['plan.money.floor'], planVi['compare.limits.setups']]) {
    expect(text).toMatch(/cận dưới/i)
    expect(text).not.toMatch(/mức tối thiểu/i)
  }
})

it('a loss says what it contains and what it is a share of', () => {
  for (const key of ['batches.lostHint', 'batches.floorHint'] as const) {
    expect(commonVi[key]).toMatch(/Gồm cả tiền phạt giao thiếu giả định$/)
    expect(commonEn[key]).toMatch(/The assumed charge for short orders is included$/)
  }
  expect(commonVi['batches.lostHint']).toContain('mới nhất trong số các kế hoạch không vi phạm quy tắc')
  expect(planVi['compare.sameBase']).toContain('chưa kể tiền phạt giao thiếu giả định')
  expect(planVi['plan.scrap']).toContain('(tính tiền riêng)')
})

it('the bilingual mode adds the English word to a setup and to a run', () => {
  localStorage.setItem('coilmin.lang', 'dual')
  const { t } = renderHook(() => useI18n(), { wrapper: I18nProvider }).result.current
  localStorage.removeItem('coilmin.lang')
  expect([t('plan.runs.setup'), t('data.col.run')]).toEqual(['Bộ dao · Setup', 'Lần xả · Run'])
})

it('no key belongs to two areas, because one would hide the other', () => {
  const keys = areas.flatMap(([, en]) => Object.keys(en))
  expect(keys.length).toBe(new Set(keys).size)
})

describe('codes', () => {
  // docs/API.md section 1
  const issues = [
    'coil_too_thick', 'coil_too_wide', 'coil_all_edge', 'coil_all_head', 'coil_no_order', 'order_no_grade', 'order_no_gauge',
    'order_no_finish', 'order_too_narrow', 'order_too_wide', 'order_strip_too_heavy', 'order_all_forbidden', 'order_coils_aside',
    'order_short_metal',
  ]
  // docs/CERTIFICATE.md
  const rules = ['R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'DATA', 'COST', 'FLOOR']

  it('all have a text', () => {
    for (const code of issues) expect(hasText(`issue.${code}`), code).toBe(true)
    for (const code of rules) expect(hasText(`rule.${code}`), code).toBe(true)
  })

  it('of real issues are filled in completely in both languages and units', () => {
    expect(demo.issues.length).toBeGreaterThan(0)
    for (const issue of demo.issues) {
      for (const units of [metric, inch]) {
        for (const lang of ['en', 'vi'] as const) expect(issueText(issue, units, lang)).not.toMatch(/[{}]|undefined|NaN/)
      }
    }
  })

  it('are explained in the units of the user', () => {
    const issue = {
      level: 'error', scope: 'order', id: 'SO-1', code: 'order_no_gauge', message: 'x', params: { nearest_mm: 3 },
    } as const
    expect(plain(issueText(issue, metric, 'en'))).toContain('3.00 mm')
    expect(plain(issueText(issue, inch, 'en'))).toContain('0.1181 in')
    expect(plain(issueText(issue, metric, 'vi'))).toContain('3,00 mm')
  })

  it('that are new fall back to the English text of the server', () => {
    const issue = { level: 'error', scope: 'coil', id: 'C', code: 'brand_new', message: 'New thing', params: {} } as unknown as Issue
    expect(issueText(issue, metric, 'vi')).toBe('New thing')
    expect(errorText(new ApiError('brand_new', 400, 'New thing'), 'vi')).toBe('New thing')
  })

  it('of broken rules say where', () => {
    expect(problemText({ code: 'R3', where: 'run 3, coil C-17', message: 'x' }, 'en')).toMatch(/run 3.*C-17.*wider/i)
    expect(problemText({ code: 'R3', where: 'somewhere', message: 'x' }, 'en')).toMatch(/^somewhere: /)
  })

  it('of typed-in runs name the coil', () => {
    const problem = { run: 1, code: 'run_unknown_coil', message: 'x', params: { coil: 'C-9' } }
    expect(runProblemText(problem, metric, 'en')).toContain('C-9')
  })
})

describe('errorText', () => {
  it('fills in the parameters', () => {
    expect(errorText(new ApiError('too_many_attempts', 429, 'x', { seconds: 42 }), 'en')).toContain('42 seconds')
  })
  it('explains the error of a planning job too', () => {
    expect(errorText({ type: 'error', code: 'server_restarted', message: 'x' }, 'en')).toMatch(/restarted/)
  })
  it('says something about any thrown thing', () => {
    expect(errorText(new Error('boom'), 'en')).not.toBe('')
  })
})

describe('plural forms', () => {
  it('follow the language', () => {
    expect(translate('en', 'count.coils', { count: 1 })).toBe('1 coil')
    expect(translate('en', 'count.coils', { count: 0 })).toBe('0 coils')
    expect(translate('en', 'count.coils', { count: 1200 })).toBe('1,200 coils')
    expect(translate('vi', 'count.coils', { count: 1200 })).toBe('1.200 cuộn')
  })
})
