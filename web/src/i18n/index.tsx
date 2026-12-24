import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { Lang } from '../api/types'
import { formatNumber } from '../lib/format'
import { LOCALE } from '../lib/units'
import { commonEn } from './common.en'
import { commonVi } from './common.vi'
import { dataEn } from './data.en'
import { dataVi } from './data.vi'
import { planEn } from './plan.en'
import { planVi } from './plan.vi'

const english = { ...commonEn, ...dataEn, ...planEn }
const vietnamese = { ...commonVi, ...dataVi, ...planVi }

type English = typeof english
export type Key = keyof English

type Placeholders<Text> = Text extends `${string}{${infer Name}}${infer Rest}` ? Name | Placeholders<Rest> : never
type NamesOf<K extends Key> = English[K] extends { other: infer Other }
  ? Placeholders<Other> | 'count'
  : Placeholders<English[K]>
type Values<K extends Key> = Record<NamesOf<K>, string | number>
/** A text without placeholders, for lists of labels: any of these can be given to `t` alone. */
export type PlainKey = { [K in Key]: [NamesOf<K>] extends [never] ? K : never }[Key]

/** `t('key')`, or `t('key', {name: ...})` when the text has placeholders; both checked by the compiler. */
export type Translate = <K extends Key>(key: K, ...values: NamesOf<K> extends never ? [] : [Values<K>]) => string

const plurals = new Intl.PluralRules('en-US')

/** Numbers among the values are written in the language's own way; pass years and ids as strings. */
export function translate<K extends Key>(lang: Lang, key: K, values?: Partial<Record<string, string | number>>): string {
  const entry: string | { one?: string; other: string } = (lang === 'vi' ? vietnamese : english)[key]
  const count = Number(values?.count)
  const text =
    typeof entry === 'string'
      ? entry
      : lang === 'en' && entry.one !== undefined && plurals.select(count) === 'one'
        ? entry.one
        : entry.other
  return text.replace(/\{(\w+)\}/g, (hole, name: string) => {
    const value = values?.[name]
    return value === undefined ? hole : typeof value === 'number' ? formatNumber(value, lang) : value
  })
}

/** For codes that come from the server: true when we have a text for it. */
export function hasText(key: string): key is Key {
  return Object.hasOwn(english, key)
}

const STORED = 'coilmin.lang'

function firstLanguage(): Lang {
  const stored = readStored()
  if (stored === 'en' || stored === 'vi') return stored
  return navigator.language.toLowerCase().startsWith('vi') ? 'vi' : 'en'
}

function readStored(): string | null {
  try {
    return localStorage.getItem(STORED)
  } catch {
    return null // storage switched off by the browser's settings
  }
}

const terms: Partial<Record<Key, string>> = {
  'plan.runs.title': 'Runs', 'plan.runs.setup': 'Setup', 'plan.orders.title': 'Orders',
  'plan.money.metal': 'Metal loss', 'plan.money.total': 'Total cost', 'gauge.floor': 'Lower bound',
  'gauge.gap': 'Gap', 'tab.buying': 'Purchasing', 'tab.rules': 'Constraints',
  'tab.plan': 'Cut plan', 'tab.compare': 'Actual vs plan', 'tab.data': 'Inputs',
  'nav.lines': 'Slitting lines', 'nav.batches': 'Batches', 'data.col.coil': 'Coil', 'data.col.run': 'Run',
  'data.col.order': 'Order', 'data.col.strip_mm': 'Strip width', 'cost.setup': 'Setup',
   'rules.section.line': 'Line limits', 'rules.section.metal': 'Material costs', 'rules.section.time': 'Machine costs',
  'rules.section.orders': 'Order tolerances', 'plan.run.strips': 'Strips', 'plan.files.tickets': 'Cut tickets',
  'data.view.coils': 'Coils', 'data.view.orders': 'Orders', 'data.view.actual': 'Actual',
}
type Mode = Lang | 'dual'
type I18n = { lang: Lang; mode: Mode; setLang: (lang: Mode) => void; t: Translate }

const I18nContext = createContext<I18n | null>(null)

export function I18nProvider({ children, lang: fixed }: { children: ReactNode; lang?: Lang }) {
  const [mode, setLangState] = useState<Mode>(() => fixed ?? (readStored() === 'dual' ? 'dual' : firstLanguage()))
  const lang = mode === 'dual' ? 'vi' : mode

  useEffect(() => {
    document.documentElement.lang = LOCALE[lang]
  }, [lang])

  const setLang = useCallback((next: Mode) => {
    setLangState(next)
    try {
      localStorage.setItem(STORED, next)
    } catch {
      // storage switched off: the choice lasts until the page is closed
    }
  }, [])

  const value = useMemo<I18n>(
    () => ({ lang, mode, setLang, t: (key, ...values) => translate(lang, key, values[0]) + (mode === 'dual' && terms[key] ? ' · ' + terms[key] : '') }),
    [lang, mode, setLang],
  )
  return <I18nContext value={value}>{children}</I18nContext>
}

export function useI18n(): I18n {
  const value = useContext(I18nContext)
  if (!value) throw new Error('useI18n outside I18nProvider')
  return value
}
