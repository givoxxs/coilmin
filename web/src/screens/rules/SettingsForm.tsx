import { type ReactNode, useRef, useState } from 'react'
import type { CoilRow, Settings, WeightUnit, WidthUnit } from '../../api/types'
import { Button } from '../../components/Button'
import { Checkbox, SelectField, TextField } from '../../components/Field'
import { Icon } from '../../components/Icon'
import { NumberField } from '../../components/NumberField'
import { type PlainKey, useI18n } from '../../i18n'
import { lineName } from '../../i18n/lineName'
import { CURRENCIES } from '../../lib/money'
import { useFormat } from '../../lib/useFormat'
import { widestTrim } from './bands'
import { BandsTable } from './BandsTable'
import { CurrencyDialog } from './CurrencyDialog'
import { example } from './examples'
import { MoneyWarning } from './MoneyWarning'
import { type RuleName, RULES, ruleText, ruleUnit, isUnusual } from './rules'
import css from './SettingsForm.module.css'
import { SubstitutionsTable } from './SubstitutionsTable'

export type SettingsFormProps = {
  settings: Settings
  /** Gets the complete settings after every single change; only possible values come through. */
  onChange: (settings: Settings) => void
  /** What the server has refused, by name of the setting. */
  problems?: Readonly<Record<string, string>>
  /** Grades to choose from while typing. */
  grades?: readonly string[]
  /** What is priced by these rules, to compare the amounts; a saved line has none. */
  coils?: readonly CoilRow[]
  /** false leaves out the name of the line. */
  named?: boolean
}

const METALS = [
  { label: 'rules.metal.steel', density: 7.85 },
  { label: 'rules.metal.stainless', density: 7.93 },
  { label: 'rules.metal.aluminium', density: 2.7 },
] as const
const USUAL_EDGE_MM = 65
const NO_COILS: readonly CoilRow[] = []

/**
 * All rules and prices of a slitting line. Used twice: by the Rules tab for the copy that belongs to a batch, and by the
 * slitting lines screen for the saved line.
 */
export function SettingsForm({ settings, onChange, problems = {}, grades = [], coils = NO_COILS, named = true }: SettingsFormProps) {
  const { t } = useI18n()
  const set = (change: Partial<Settings>) => onChange({ ...settings, ...change })
  const rule = (name: RuleName, more?: { min?: number }) => (
    <RuleField name={name} settings={settings} problem={problems[name]} onCommit={(value) => set({ [name]: value })} {...more} />
  )
  const form = useRef<HTMLDivElement>(null)
  const sections = ['line', 'metal', 'partial', 'time', 'orders', 'match', named ? 'namedUnits' : 'units'] as const
  const jump = (key: string) => {
    const section = form.current?.querySelector<HTMLElement>(`[data-rule="rules.section.${key}"]`)
    section?.focus({ preventScroll: true })
    section?.scrollIntoView({ block: 'start' })
  }
  const limited = settings.max_edge_mm !== null
  const [currency, setCurrency] = useState<string | null>(null) // chosen, but its prices are still to be filled in

  return (
    <div className={css.layout}>
      <nav aria-label={t('tab.rules')} className={css.index}>
        <select value="" aria-label={t('rules.jump')} onChange={(e) => jump(e.target.value)}>
          <option value="" disabled>{t('rules.jump')}</option>
          {sections.map((key) => <option key={key} value={key}>{t(`rules.section.${key}`)}</option>)}
        </select>
        {sections.map((key) => (
          <button type="button" key={key} onClick={() => jump(key)}>{t(`rules.section.${key}`)}</button>
        ))}
      </nav>
      <div ref={form} className={css.form}>
        <MoneyWarning settings={settings} coils={coils} />
        <Section title="rules.section.line" intro="rules.section.lineIntro">
          <BandsTable settings={settings} problem={problems.bands} onChange={(bands) => set({ bands })} />
          {rule('max_coil_width_mm')}
          <Checkbox
            label={t('rules.edgeLimited')}
            hint={limited ? undefined : t('rules.edgeUnlimited')}
            checked={limited}
            onChange={(on) => set({ max_edge_mm: on ? Math.max(USUAL_EDGE_MM, widestTrim(settings)) : null })}
          />
          {limited && rule('max_edge_mm', { min: widestTrim(settings) })}
          {rule('max_runs_per_coil')}
        </Section>

        <Section title="rules.section.metal">
          {rule('price_per_kg')}
          {rule('scrap_value_pct')}
          <Checkbox
            label={t('rules.keep_remnants')}
            hint={t('rules.effect.keep_remnants')}
            checked={settings.keep_remnants}
            onChange={(keep_remnants) => set({ keep_remnants })}
          />
          {settings.keep_remnants && (
            <>
              {rule('remnant_min_mm')}
              {rule('remnant_min_kg')}
              {rule('remnant_value_pct')}
            </>
          )}
        </Section>

        <Section title="rules.section.partial">
          <Checkbox
            label={t('rules.allow_partial')}
            hint={t('rules.effect.allow_partial')}
            checked={settings.allow_partial}
            onChange={(allow_partial) => set({ allow_partial })}
          />
          {settings.allow_partial && (
            <>
              {rule('partial_min_run_kg')}
              {rule('partial_min_return_kg')}
              {rule('return_cost_pct')}
            </>
          )}
        </Section>

        <Section title="rules.section.time">
          {rule('line_cost_per_hour')}
          {rule('setup_minutes')}
          {rule('handling_minutes')}
          {rule('head_tail_m')}
        </Section>

        <Section title="rules.section.orders" intro="rules.section.ordersIntro">
          {rule('under_pct')}
          {rule('over_pct')}
          {rule('small_order_kg')}
          {settings.small_order_kg > 0 && (
            <>
              {rule('small_under_pct')}
              {rule('small_over_pct')}
            </>
          )}
          {rule('shortage_factor')}
          {rule('stock_strip_cost_pct')}
        </Section>

        <Section title="rules.section.match">
          {rule('thickness_tolerance_mm')}
          {rule('density_g_cm3')}
          <div className={css.presets}>
            {METALS.map(({ label, density }) => (
              <Button key={label} small disabled={settings.density_g_cm3 === density} onClick={() => set({ density_g_cm3: density })}>
                {t(label, { density })}
              </Button>
            ))}
          </div>
          <SubstitutionsTable
            substitutions={settings.substitutions}
            problem={problems.substitutions}
            grades={grades}
            onChange={(substitutions) => set({ substitutions })}
          />
        </Section>

        <Section title={named ? 'rules.section.namedUnits' : 'rules.section.units'}>
          {named && (
            <TextField
              className={css.rule}
              label={t('rules.name')}
              hint={t('rules.effect.name')}
              error={problems.name}
              maxLength={200}
              value={lineName(settings.name, t)}
              onCommit={(name) => name && set({ name })}
            />
          )}
          <SelectField<WidthUnit>
            className={css.rule}
            label={t('rules.width_unit')}
            hint={t('rules.effect.width_unit')}
            value={settings.width_unit}
            options={[
              { value: 'mm', label: t('import.width_unit.mm') },
              { value: 'in', label: t('import.width_unit.in') },
            ]}
            onChange={(width_unit) => set({ width_unit })}
          />
          <SelectField<WeightUnit>
            className={css.rule}
            label={t('rules.weight_unit')}
            hint={t('rules.effect.weight_unit')}
            value={settings.weight_unit}
            options={[
              { value: 'kg', label: t('import.weight_unit.kg') },
              { value: 't', label: t('import.weight_unit.t') },
              { value: 'lb', label: t('import.weight_unit.lb') },
            ]}
            onChange={(weight_unit) => set({ weight_unit })}
          />
          <CurrencyField value={settings.currency} problem={problems.currency} onChange={setCurrency} />
        </Section>
      </div>
      {currency && (
        <CurrencyDialog
          {...{ settings, coils, currency }}
          onClose={() => setCurrency(null)}
          onChange={(change) => {
            setCurrency(null)
            set(change)
          }}
        />
      )}
    </div>
  )
}

function Section({ title, intro, children }: { title: PlainKey; intro?: PlainKey; children: ReactNode }) {
  const { t } = useI18n()
  return (
    <section className={css.section} data-rule={title} tabIndex={-1}>
      <h2>{t(title)}</h2>
      {intro && <p className="muted">{t(intro)}</p>}
      {children}
    </section>
  )
}

/** One number: its name, the value, what it does, what it comes to, and a remark when it is out of the ordinary. */
function RuleField({ name, settings, problem, min, onCommit }: {
  name: RuleName
  settings: Settings
  problem?: string
  min?: number // stricter than the rule itself, because of another one
  onCommit: (value: number) => void
}) {
  const { t } = useI18n()
  const f = useFormat()
  const rule = RULES[name]
  const { kind, unit, scale } = ruleUnit(rule, f)
  const value = settings[name] as number
  const seen = (limit: number | undefined) => limit && limit * scale
  const comesTo = example(name, settings, t, f)
  return (
    <NumberField
      className={css.rule}
      label={t(rule.label)}
      kind={kind}
      unit={unit}
      required
      min={seen(min ?? rule.min)}
      above={seen(rule.above)}
      max={seen(rule.max)}
      value={value * scale}
      error={problem}
      onCommit={(typed) => typed !== null && onCommit(typed / scale)}
      hint={
        <>
          {t(rule.effect)}
          {comesTo && <span className={css.example}>{comesTo}</span>}
          {rule.usual && isUnusual(name, value) && (
            <span className={css.unusual}>
              <Icon name="warning" size={14} />
              {t('rules.unusual', { low: ruleText(name, rule.usual[0], f), high: ruleText(name, rule.usual[1], f) })}
            </span>
          )}
        </>
      }
    />
  )
}

function CurrencyField({ value, problem, onChange }: { value: string; problem?: string; onChange: (code: string) => void }) {
  const { t } = useI18n()
  const [wrong, setWrong] = useState<string | null>(null)
  return (
    <>
      <TextField
        className={css.rule}
        label={t('rules.currency')}
        hint={t('rules.effect.currency')}
        error={wrong ?? problem}
        value={value}
        list="currencies"
        onFocus={(e) => e.target.select()}
        onCommit={(text) => {
          const code = text.toUpperCase()
          const good = /^[A-Z]{3}$/.test(code)
          setWrong(good ? null : t('rules.badCurrency', { text }))
          if (good && code !== value) onChange(code)
        }}
      />
      <datalist id="currencies">
        {CURRENCIES.map((code) => (
          <option key={code} value={code} />
        ))}
      </datalist>
    </>
  )
}
