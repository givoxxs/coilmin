import { type ComponentProps, type KeyboardEvent, useEffect, useId, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import { type Parsed, parseMoney, parseNumber, parsePercent, parsePrice, parseWeight, parseWidth } from '../lib/parse'
import { priceUnit } from '../lib/format'
import { type Format, useFormat } from '../lib/useFormat'
import { Field, type FieldProps } from './Field'
import css from './Field.module.css'
import { placeNear } from './popover'
import tipCss from './Tooltip.module.css'

/** Decides unit, digits and what may be typed. `value`, `min` and `max` are always mm, kg, per kg, plain money or percent. */
export type NumberKind = 'width' | 'thickness' | 'weight' | 'price' | 'money' | 'percent' | 'number' | 'integer'

type Limits = {
  min?: number
  max?: number
  above?: number // like min, but the limit itself is not allowed
  required?: boolean
}

export type NumberInputProps = Limits &
  Omit<ComponentProps<'input'>, 'value' | 'onChange' | 'onBlur' | 'min' | 'max' | 'required' | 'type'> & {
    kind: NumberKind
    value: number | null
    onCommit: (value: number | null) => void
    bare?: boolean // without a box, for table cells
    /** Takes over showing what is wrong with the typed text; otherwise it pops up at the input. */
    onProblem?: (problem: string | null) => void
  }

export function unitOf(kind: NumberKind, { units }: Format): string {
  if (kind === 'width' || kind === 'thickness') return units.width
  if (kind === 'weight') return units.weight
  if (kind === 'price') return priceUnit(units)
  if (kind === 'money') return units.currency
  return kind === 'percent' ? '%' : ''
}

function show(kind: NumberKind, value: number, f: Format): string {
  const bare = { unit: false }
  switch (kind) {
    case 'width':
      return f.width(value, bare)
    case 'thickness':
      return f.thickness(value, bare)
    case 'weight':
      return f.weight(value, bare)
    case 'price':
      return f.price(value, bare)
    case 'money':
      return f.number(value, 2)
    default:
      return f.number(value, 4)
  }
}

function read(kind: NumberKind, text: string, { units, lang }: Format): Parsed {
  switch (kind) {
    case 'width':
    case 'thickness':
      return parseWidth(text, units, lang)
    case 'weight':
      return parseWeight(text, units, lang)
    case 'price':
      return parsePrice(text, units, lang)
    case 'money':
      return parseMoney(text, units, lang)
    case 'percent':
      return parsePercent(text, lang)
    default:
      return parseNumber(text, lang)
  }
}

/**
 * A number the way people write it: 1,234.5 or 1.234,5, 5 1/4, "60 in" in a mm field. It is taken over on Enter or when
 * leaving the box. A text that cannot be read or is out of range stays there with an explanation and changes nothing.
 */
export function NumberInput({
  kind, value, onCommit, min, max, above, required, bare, onProblem, className = '', onKeyDown, onFocus, ...rest
}: NumberInputProps) {
  const { t } = useI18n()
  const format = useFormat()
  const [draft, setDraft] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const shown = value === null ? '' : show(kind, value, format)

  const report = (next: string | null) => {
    setProblem(next)
    onProblem?.(next)
  }

  function judge(text: string): { value: number | null } | { problem: string } {
    const parsed = read(kind, text, format)
    if (!parsed.ok) {
      if (kind !== 'width' && kind !== 'thickness') return { problem: t('input.notNumber', { text }) }
      const examples = `${format.width(74.5, { unit: false })}; ${format.units.width === 'in' ? '5 1/4' : '149'}`
      return { problem: t('input.notWidth', { text, examples }) }
    }
    const v = parsed.value
    if (v === null) return required ? { problem: t('input.required') } : { value: null }
    const limit = (x: number) => `${show(kind, x, format)} ${unitOf(kind, format)}`.trim()
    if (kind === 'integer' && !Number.isInteger(v)) return { problem: t('input.whole') }
    // a hair of tolerance, because a limit shown in inches is rounded
    if (above !== undefined && v <= above) return { problem: t('input.above', { min: limit(above) }) }
    if (min !== undefined && v < min - Math.abs(min) * 1e-5) return { problem: t('input.min', { min: limit(min) }) }
    if (max !== undefined && v > max + Math.abs(max) * 1e-5) return { problem: t('input.max', { max: limit(max) }) }
    return { value: Math.min(max ?? v, Math.max(min ?? v, v)) }
  }

  /** false when the text cannot be taken over */
  const commit = (): boolean => {
    if (draft === null) return true
    const result = draft.trim() === shown ? { value } : judge(draft)
    if ('problem' in result) {
      report(result.problem)
      return false
    }
    setDraft(null)
    report(null)
    if (result.value !== value) onCommit(result.value)
    return true
  }

  const keys = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && !commit()) {
      // stay here: do not send the form or go to the next row with a text nobody can use
      e.preventDefault()
      e.stopPropagation()
    }
    if (e.key === 'Escape' && draft !== null) {
      e.preventDefault() // a dialog around it stays open
      setDraft(null)
      report(null)
    }
    onKeyDown?.(e)
  }

  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const popsUp = problem !== null && !onProblem
  return (
    <>
      <input
        type="text"
        inputMode="decimal"
        autoComplete="off"
        {...rest}
        ref={input}
        className={`${css.input} ${css.number} ${bare ? css.bare : ''} ${className}`}
        value={draft ?? shown}
        aria-invalid={problem !== null || rest['aria-invalid'] ? true : undefined}
        aria-describedby={popsUp ? id : rest['aria-describedby']}
        onChange={(e) => {
          setDraft(e.target.value)
          if (problem) report(null)
        }}
        onFocus={(e) => {
          e.target.select()
          onFocus?.(e)
        }}
        onBlur={commit}
        onKeyDown={keys}
      />
      {popsUp && <ProblemTip id={id} text={problem} anchor={input} />}
    </>
  )
}

/** What is wrong with the text in an input, right below it for as long as it is wrong. */
export function ProblemTip({ id, text, anchor }: { id: string; text: string; anchor: { current: HTMLElement | null } }) {
  const tip = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const popup = tip.current
    if (!popup) return undefined
    const place = () => anchor.current && placeNear(popup, anchor.current.getBoundingClientRect(), { side: 'below' })
    popup.showPopover()
    place()
    addEventListener('scroll', place, true)
    return () => removeEventListener('scroll', place, true)
  }, [anchor])
  return (
    <span ref={tip} id={id} role="alert" popover="manual" className={tipCss.tip}>
      {text}
    </span>
  )
}

/** Label, NumberInput with its unit, hint and error. `unit` names what a plain number counts, e.g. "min". */
export function NumberField({ label, hint, error, optional, className, unit: counted, ...input }: FieldProps &
  NumberInputProps & { unit?: string }) {
  const format = useFormat()
  const [problem, setProblem] = useState<string | null>(null)
  const unit = counted ?? unitOf(input.kind, format)
  const report = (next: string | null) => {
    setProblem(next)
    input.onProblem?.(next)
  }
  return (
    <Field {...{ label, hint, optional, className }} error={problem ?? error}>
      {(control) => (
        <span className={css.withUnit}>
          <NumberInput {...input} {...control} onProblem={report} />
          {unit && <span className={css.unit}>{unit}</span>}
        </span>
      )}
    </Field>
  )
}
