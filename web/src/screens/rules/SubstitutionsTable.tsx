import { type FormEvent, useId, useState } from 'react'
import type { Substitution } from '../../api/types'
import { Button, IconButton } from '../../components/Button'
import { Checkbox, Field, Input } from '../../components/Field'
import { Notice } from '../../components/Notice'
import { Table } from '../../components/Table'
import { type PlainKey, useI18n } from '../../i18n'
import { gradeKey } from '../data/coverage'
import { sameSubstitution } from './bands'
import css from './SettingsForm.module.css'

const MOST = 500

/** Which grades may be used for which ordered ones. Each line counts in one direction only. */
export function SubstitutionsTable({ substitutions, problem, grades, onChange }: {
  substitutions: readonly Substitution[]
  problem?: string
  grades: readonly string[]
  onChange: (substitutions: Substitution[]) => void
}) {
  const { t } = useI18n()
  return (
    <div className={css.block}>
      <h3>{t('rules.substitutions')}</h3>
      <p className="muted small">{t('rules.effect.substitutions')}</p>
      {substitutions.length > 0 && (
        <Table
          label={t('rules.substitutions')}
          rows={substitutions}
          rowKey={(s) => JSON.stringify([s.order_grade, s.coil_grade])}
          columns={[
            { key: 'order', header: t('rules.orderedGrade'), sort: (s) => s.order_grade, cell: (s) => s.order_grade },
            { key: 'coil', header: t('rules.coilGrade'), sort: (s) => s.coil_grade, cell: (s) => s.coil_grade },
            {
              key: 'delete', header: '', width: 44,
              cell: (s) => (
                <IconButton
                  small
                  icon="trash"
                  label={t('rules.deleteGrade', { order: s.order_grade, coil: s.coil_grade })}
                  onClick={() => onChange(substitutions.filter((x) => x !== s))}
                />
              ),
            },
          ]}
        />
      )}
      {problem && <Notice tone="problem">{problem}</Notice>}
      <AddGrades substitutions={substitutions} grades={grades} onAdd={(more) => onChange([...substitutions, ...more])} />
    </div>
  )
}

function AddGrades({ substitutions, grades, onAdd }: {
  substitutions: readonly Substitution[]
  grades: readonly string[]
  onAdd: (more: Substitution[]) => void
}) {
  const { t } = useI18n()
  const list = useId()
  const [typed, setTyped] = useState<Substitution>({ order_grade: '', coil_grade: '' })
  const [both, setBoth] = useState(false)
  const [wrong, setWrong] = useState<PlainKey | null>(null)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const wanted = { order_grade: typed.order_grade.trim(), coil_grade: typed.coil_grade.trim() }
    const pairs = both ? [wanted, { order_grade: wanted.coil_grade, coil_grade: wanted.order_grade }] : [wanted]
    const fresh = pairs.filter((p) => !substitutions.some((s) => sameSubstitution(s, p)))
    const found: PlainKey | null =
      !wanted.order_grade || !wanted.coil_grade
        ? 'rules.gradesNeeded'
        : gradeKey(wanted.order_grade) === gradeKey(wanted.coil_grade)
          ? 'rules.gradesSame'
          : fresh.length === 0
            ? 'rules.gradesTwice'
            : substitutions.length + fresh.length > MOST
              ? 'rules.gradesFull'
              : null
    setWrong(found)
    if (found) return
    onAdd(fresh)
    setTyped({ order_grade: '', coil_grade: '' })
  }
  const box = (name: keyof Substitution, label: PlainKey) => (
    <Field label={t(label)}>
      {(control) => (
        <Input
          {...control}
          list={list}
          autoComplete="off"
          maxLength={80}
          value={typed[name]}
          onChange={(e) => {
            setTyped({ ...typed, [name]: e.target.value })
            setWrong(null)
          }}
        />
      )}
    </Field>
  )
  return (
    <form onSubmit={submit} noValidate className={css.block}>
      <div className={css.add}>
        {box('order_grade', 'rules.orderedGrade')}
        {box('coil_grade', 'rules.coilGrade')}
        <Button type="submit" icon="plus">
          {t('data.pairs.add')}
        </Button>
      </div>
      <Checkbox label={t('rules.bothWays')} checked={both} onChange={setBoth} />
      {wrong && <Notice tone="problem">{t(wrong)}</Notice>}
      <datalist id={list}>
        {grades.map((grade) => (
          <option key={grade} value={grade} />
        ))}
      </datalist>
    </form>
  )
}
