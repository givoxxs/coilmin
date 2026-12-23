import { type ComponentProps, type FocusEvent, type KeyboardEvent, type ReactNode, useId, useRef, useState } from 'react'
import { Select, TextInput } from '../../components/Field'
import fieldCss from '../../components/Field.module.css'
import { NumberInput, ProblemTip } from '../../components/NumberField'
import { useI18n } from '../../i18n'
import { parseDate } from '../../lib/parseDate'
import { useFormat } from '../../lib/useFormat'
import css from './Data.module.css'
import type { SheetField, Value } from './fields'

type CellProps = {
  field: SheetField
  value: Value
  /** Read out as the name of the cell. */
  label: string
  /** What counts while the cell is empty. */
  standard?: string
  /** It has to be filled in before the row can be saved. */
  missing?: boolean
  problem?: string
  onCommit: (value: Value) => void
}

/** One cell of the coil or order table: an input that looks like plain text until it is used. */
export function Cell({ field, value, label, standard, missing, problem, onCommit }: CellProps) {
  const { t } = useI18n()
  const id = useId()
  const frame = useRef<HTMLSpanElement>(null)
  const [explaining, setExplaining] = useState(false)
  const { kind, required, above, min, max } = field
  const common = {
    placeholder: missing ? t('data.needed') : standard,
    className: missing ? css.missing : standard ? css.standard : undefined,
    'aria-label': label,
    'aria-invalid': problem ? true : undefined,
    'aria-describedby': problem && explaining ? id : undefined,
  } as const
  let input: ReactNode
  if (kind === 'choice') {
    const options = (field.choices ?? []).map((c) => ({ value: c.value, label: t(c.label) }))
    input = <Select bare aria-label={label} value={String(value)} options={options} onChange={onCommit} />
  } else if (kind === 'date') {
    input = <DateInput {...common} value={value as string | null} onCommit={onCommit} />
  } else if (kind === 'id' || kind === 'text') {
    input = (
      <TextInput {...common} bare value={String(value ?? '')} maxLength={field.length} onFocus={selectAll} onCommit={onCommit} />
    )
  } else {
    input = <NumberInput {...common} {...{ kind, required, above, min, max }} bare value={value as number | null} onCommit={onCommit} />
  }
  return (
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- only shows the explanation of the input inside
    <span
      ref={frame}
      className={css.cell}
      onFocus={() => setExplaining(true)}
      onBlur={() => setExplaining(false)}
      onInput={() => setExplaining(false)} // a new text may bring an explanation of its own
    >
      {input}
      {problem && explaining && <ProblemTip id={id} text={problem} anchor={frame} />}
    </span>
  )
}

const selectAll = (e: FocusEvent<HTMLInputElement>) => e.target.select()

/** A day, typed in any usual way and shown the way the language writes it. */
function DateInput({ value, onCommit, className = '', ...rest }: Omit<ComponentProps<'input'>, 'value'> & {
  value: string | null
  onCommit: (value: string | null) => void
}) {
  const { t, lang } = useI18n()
  const f = useFormat()
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const [draft, setDraft] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const shown = value === null ? '' : f.date(value)

  /** false when the text is no date */
  const commit = (): boolean => {
    const text = draft?.trim()
    if (text === undefined || text === shown) {
      setDraft(null)
      return true
    }
    const day = text ? parseDate(text, lang) : null
    if (text && day === null) {
      setProblem(t('data.badDate', { text, example: f.date('2026-12-31') }))
      return false
    }
    setDraft(null)
    if (day !== value) onCommit(day)
    return true
  }
  const keys = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && !commit()) {
      // stay here, as a number that cannot be read does
      e.preventDefault()
      e.stopPropagation()
    }
    if (e.key === 'Escape' && draft !== null) {
      e.preventDefault()
      setDraft(null)
      setProblem(null)
    }
  }
  return (
    <>
      <input
        type="text"
        autoComplete="off"
        {...rest}
        ref={input}
        className={`${fieldCss.input} ${fieldCss.bare} ${className}`}
        value={draft ?? shown}
        aria-invalid={problem ? true : rest['aria-invalid']}
        aria-describedby={problem ? id : rest['aria-describedby']}
        onChange={(e) => {
          setDraft(e.target.value)
          setProblem(null)
        }}
        onFocus={selectAll}
        onBlur={commit}
        onKeyDown={keys}
      />
      {problem && <ProblemTip id={id} text={problem} anchor={input} />}
    </>
  )
}
