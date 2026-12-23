import { type ComponentProps, type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react'
import { useI18n } from '../i18n'
import css from './Field.module.css'
import { Icon } from './Icon'

/** What a control inside a Field needs to be tied to its label, hint and error. */
export type ControlProps = { id: string; 'aria-describedby'?: string; 'aria-invalid'?: true }

export type FieldProps = {
  label: string
  hint?: ReactNode
  error?: string | null
  optional?: boolean
  className?: string
}

/** Label, control, hint and error message as one unit: `<Field label="...">{(c) => <Input {...c} />}</Field>`. */
export function Field({ label, hint, error, optional, className = '', children }: FieldProps & {
  children: (control: ControlProps) => ReactNode
}) {
  const id = useId()
  const { t } = useI18n()
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ')
  return (
    <div className={`${css.field} ${className}`}>
      <label className={css.label} htmlFor={id}>
        {label} {optional && <span className={css.optional}>({t('state.optional')})</span>}
      </label>
      {children({ id, 'aria-describedby': described || undefined, 'aria-invalid': error ? true : undefined })}
      {error && (
        <span className={css.error} id={`${id}-error`} role="alert">
          <Icon name="problem" />
          {error}
        </span>
      )}
      {hint && (
        <span className={css.hint} id={`${id}-hint`}>
          {hint}
        </span>
      )}
    </div>
  )
}

/** A plain text box that reports every key stroke; for forms with their own button. */
export function Input({ className = '', ...rest }: ComponentProps<'input'>) {
  return <input {...rest} className={`${css.input} ${className}`} />
}

type TextInputProps = Omit<ComponentProps<'input'>, 'value' | 'onChange' | 'onBlur'> & {
  value: string
  onCommit: (text: string) => void
  bare?: boolean // without a box, for table cells
}

/** A text box that keeps what is typed to itself until Enter or leaving it; Escape brings the old text back. */
export function TextInput({ value, onCommit, bare, className = '', onKeyDown, ...rest }: TextInputProps) {
  const [draft, setDraft] = useState<string | null>(null)

  const commit = () => {
    if (draft !== null && draft.trim() !== value) onCommit(draft.trim())
    setDraft(null)
  }
  const keys = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') commit()
    if (e.key === 'Escape' && draft !== null) {
      e.preventDefault() // a dialog around it stays open
      setDraft(null)
    }
    onKeyDown?.(e)
  }
  return (
    <input
      type="text"
      autoComplete="off"
      {...rest}
      className={`${css.input} ${bare ? css.bare : ''} ${className}`}
      value={draft ?? value}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={keys}
    />
  )
}

export function TextField({ label, hint, error, optional, className, ...input }: FieldProps & TextInputProps) {
  return (
    <Field {...{ label, hint, error, optional, className }}>{(control) => <TextInput {...input} {...control} />}</Field>
  )
}

export type Option<T extends string> = { value: T; label: string; disabled?: boolean }

type SelectProps<T extends string> = Omit<ComponentProps<'select'>, 'value' | 'onChange' | 'children'> & {
  value: T
  options: readonly Option<T>[]
  onChange: (value: T) => void
  bare?: boolean
}

export function Select<T extends string>({ value, options, onChange, bare, className = '', ...rest }: SelectProps<T>) {
  return (
    <select
      {...rest}
      className={`${css.input} ${css.select} ${bare ? css.bare : ''} ${className}`}
      value={value}
      onChange={(e) => onChange(e.target.value as T)}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value} disabled={o.disabled}>
          {o.label}
        </option>
      ))}
    </select>
  )
}

export function SelectField<T extends string>({ label, hint, error, optional, className, ...select }: FieldProps &
  SelectProps<T>) {
  return (
    <Field {...{ label, hint, error, optional, className }}>{(control) => <Select {...select} {...control} />}</Field>
  )
}

/** `mixed` is the state of a "select all" box when only some rows are selected. */
export function Checkbox({ label, hint, checked, mixed = false, hideLabel, onChange, ...rest }: Omit<
  ComponentProps<'input'>,
  'onChange' | 'type'
> & {
  label: string
  hint?: string
  checked: boolean
  mixed?: boolean
  hideLabel?: boolean // in table cells; the label is still read out
  onChange: (checked: boolean) => void
}) {
  const id = useId()
  const box = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (box.current) box.current.indeterminate = mixed
  }, [mixed])
  const input = (
    <input
      {...rest}
      ref={box}
      id={id}
      type="checkbox"
      checked={checked}
      aria-describedby={hint && `${id}-hint`}
      onChange={(e) => onChange(e.target.checked)}
    />
  )
  return (
    <div className={css.check}>
      {input}
      <label htmlFor={id} className={hideLabel ? 'sr-only' : undefined}>
        {label}
      </label>
      {hint && (
        <span id={`${id}-hint`} className={css.hint}>
          {hint}
        </span>
      )}
    </div>
  )
}

/** One choice out of a few, all visible at once. */
export function RadioGroup<T extends string>({ label, value, options, onChange }: {
  label: string
  value: T
  options: readonly (Option<T> & { hint?: string })[]
  onChange: (value: T) => void
}) {
  const id = useId()
  return (
    <fieldset className={css.group}>
      <legend className={css.label}>{label}</legend>
      {options.map((o) => (
        <div key={o.value} className={css.check}>
          <input
            type="radio"
            id={`${id}-${o.value}`}
            name={id}
            value={o.value}
            checked={o.value === value}
            disabled={o.disabled}
            aria-describedby={o.hint && `${id}-${o.value}-hint`}
            onChange={() => onChange(o.value)}
          />
          <label htmlFor={`${id}-${o.value}`}>{o.label}</label>
          {o.hint && (
            <span id={`${id}-${o.value}-hint`} className={css.hint}>
              {o.hint}
            </span>
          )}
        </div>
      ))}
    </fieldset>
  )
}
