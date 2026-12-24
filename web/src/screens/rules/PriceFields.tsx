import { type ReactNode, type RefObject, useRef, useState } from 'react'
import type { Settings } from '../../api/types'
import { NumberField } from '../../components/NumberField'
import { useI18n } from '../../i18n'
import { UnitsProvider, useFormat } from '../../lib/useFormat'
import css from './PriceFields.module.css'
import { RULES, type RuleName, ruleUnit } from './rules'

const NAMES = ['price_per_kg', 'line_cost_per_hour'] as const satisfies readonly RuleName[]
type Name = (typeof NAMES)[number]
export type NewPrices = Pick<Settings, Name>

type State = { currency: string; typed: Partial<Record<Name, number>>; asked: boolean }

/**
 * The two amounts of the rules that mean nothing any more once they are in another currency. `take` gives them when both
 * are there; otherwise it marks what is missing, puts the cursor there and gives null. `suggested` is a price of steel
 * to start from.
 */
export function usePriceFields(
  units: Pick<Settings, 'currency' | 'width_unit' | 'weight_unit'>,
  suggested: number | null = null,
): { fields: ReactNode; take: () => NewPrices | null } {
  const { currency } = units
  const box = useRef<HTMLDivElement>(null)
  const [state, setState] = useState<State>({ currency, typed: {}, asked: false })
  // what was typed for one currency is no amount in the next
  const now: State = state.currency === currency ? state : { currency, typed: {}, asked: false }
  const change = (next: (old: State) => Partial<State>) =>
    setState((old) => {
      const base = old.currency === currency ? old : now
      return { ...base, ...next(base) }
    })
  const values: Partial<NewPrices> = { ...(suggested !== null && { price_per_kg: suggested }), ...now.typed }

  const take = () => {
    const { price_per_kg, line_cost_per_hour } = values
    const inputs = [...(box.current?.querySelectorAll('input') ?? [])]
    // only the box itself knows of a text it has refused, and forgets it when another choice takes the boxes away
    const gap = NAMES.findIndex((name, i) => values[name] === undefined || inputs[i]?.getAttribute('aria-invalid') === 'true')
    if (gap < 0 && price_per_kg !== undefined && line_cost_per_hour !== undefined) return { price_per_kg, line_cost_per_hour }
    change(() => ({ asked: true }))
    inputs[gap]?.focus()
    box.current?.scrollIntoView({ block: 'nearest' }) // with the messages below the boxes
    return null
  }
  const fields = (
    <UnitsProvider settings={units}>
      <PriceFields
        key={currency}
        box={box}
        values={values}
        asked={now.asked}
        guessed={suggested !== null && now.typed.price_per_kg === undefined}
        onValue={(name, value) => change((old) => ({ typed: { ...old.typed, [name]: value } }))}
      />
    </UnitsProvider>
  )
  return { fields, take }
}

function PriceFields({ box, values, asked, guessed, onValue }: {
  box: RefObject<HTMLDivElement | null>
  values: Partial<NewPrices>
  asked: boolean
  guessed: boolean
  onValue: (name: Name, value: number) => void
}) {
  const { t } = useI18n()
  const f = useFormat()
  return (
    <div ref={box} className={css.prices}>
      {NAMES.map((name) => {
        const { label, min, above, max } = RULES[name]
        const { kind, unit } = ruleUnit(RULES[name], f)
        return (
          <NumberField
            key={name}
            {...{ kind, unit, min, above, max }}
            label={t(label)}
            hint={name === 'line_cost_per_hour' ? t('rules.newPrices.hour') : guessed ? t('rules.newPrices.guessed') : undefined}
            required
            data-autofocus={name === NAMES[0] || undefined} // in a dialog that asks for nothing else
            value={values[name] ?? null}
            error={asked && values[name] === undefined ? t('input.required') : null}
            onCommit={(value) => value !== null && onValue(name, value)}
          />
        )
      })}
    </div>
  )
}
