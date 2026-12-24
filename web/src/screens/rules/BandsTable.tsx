import { type FormEvent, useState } from 'react'
import type { Band, Settings } from '../../api/types'
import { Button, IconButton } from '../../components/Button'
import { NumberField, NumberInput, type NumberInputProps } from '../../components/NumberField'
import { Notice } from '../../components/Notice'
import { type Column, Table } from '../../components/Table'
import { useI18n } from '../../i18n'
import { useFormat } from '../../lib/useFormat'
import { addBand, hasTop, mostStrips, sortBands } from './bands'
import css from './SettingsForm.module.css'

const MOST_BANDS = 30
const THICKNESS = { kind: 'thickness', above: 0, max: 100 } as const
// like `usual` in rules.ts
const USUAL = { edge_trim_mm: [1.5, 30], max_cuts: [2, 60], min_strip_mm: [5, 300] } as const

type Row = { n: number; band: Band }
type Field = keyof typeof USUAL

/** Per thickness: how much comes off the edges, how many cuts the line can make and how narrow a strip may be. */
export function BandsTable({ settings, problem, onChange }: {
  settings: Settings
  problem?: string
  onChange: (bands: Band[]) => void
}) {
  const { t } = useI18n()
  const f = useFormat()
  const { bands, max_edge_mm } = settings
  const [refused, setRefused] = useState<number | null>(null)

  const put = (n: number, change: Partial<Band>) => {
    const top = change.max_thickness_mm
    if (top && hasTop(bands, top)) {
      setRefused(top)
      return
    }
    setRefused(null)
    onChange(sortBands(bands.map((b, i) => (i === n ? { ...b, ...change } : b))))
  }
  const cell = (row: Row, name: keyof Band, label: string, input: Omit<NumberInputProps, 'value' | 'onCommit'>) => (
    <NumberInput
      {...input}
      bare
      aria-label={t('rules.bandCell', { field: label, row: row.n + 1 })}
      value={row.band[name]}
      onCommit={(value) => put(row.n, { [name]: value })}
    />
  )
  const labels = {
    edge_trim_mm: t('data.col.edge_trim_mm'),
    max_cuts: t('rules.maxCuts'),
    min_strip_mm: t('rules.minStrip'),
  }
  const unusual = ({ band }: Row) =>
    (Object.keys(USUAL) as Field[]).filter((name) => band[name] < USUAL[name][0] || band[name] > USUAL[name][1]).map((name) => labels[name])

  const right = { align: 'right', control: true, width: 122 } as const
  const columns: Column<Row>[] = [
    {
      key: 'top', header: t('rules.upTo'), unit: f.units.width, ...right, width: 130,
      cell: (r) =>
        cell(r, 'max_thickness_mm', t('rules.upTo'), {
          ...THICKNESS, required: r.n < bands.length - 1, placeholder: t('rules.anyThicker'),
        }),
    },
    {
      key: 'trim', header: labels.edge_trim_mm, unit: f.units.width, hint: t('rules.hint.trim'), ...right,
      cell: (r) => cell(r, 'edge_trim_mm', labels.edge_trim_mm, { kind: 'width', min: 0, max: Math.min(200, max_edge_mm ?? 200), required: true }),
    },
    {
      key: 'cuts', header: labels.max_cuts, hint: t('rules.hint.cuts'), ...right,
      cell: (r) => cell(r, 'max_cuts', labels.max_cuts, { kind: 'integer', min: 2, max: 200, required: true }),
    },
    { key: 'strips', header: t('rules.maxStrips'), align: 'right', width: 105, cell: (r) => f.number(mostStrips(r.band)) },
    {
      key: 'strip', header: labels.min_strip_mm, unit: f.units.width, hint: t('rules.hint.strip'), ...right, width: 130,
      cell: (r) => cell(r, 'min_strip_mm', labels.min_strip_mm, { kind: 'width', min: 0, max: 2000, required: true }),
    },
    {
      key: 'delete', header: '', width: 48,
      cell: (r) => (
        <IconButton
          small
          icon="trash"
          label={t('rules.deleteBand', { row: r.n + 1 })}
          disabled={bands.length === 1}
          onClick={() => onChange(bands.filter((_, i) => i !== r.n))}
        />
      ),
    },
    {
      // always there, so that no column moves while somebody types
      key: 'notes', header: '',
      cell: (r) => {
        const names = unusual(r)
        return names.length > 0 && <span className={css.odd}>{t('rules.unusualBand', { fields: names.join(', ') })}</span>
      },
    },
  ]
  const rows = bands.map((band, n) => ({ n, band }))
  return (
    <div className={css.block}>
      <h3>{t('rules.bands')}</h3>
      <p className="muted small">{t('rules.effect.bands')}</p>
      <Table
        label={t('rules.bands')}
        columns={columns}
        rows={rows}
        rowKey={(r) => String(r.n)}
        tone={(r) => (unusual(r).length > 0 ? 'warning' : undefined)}
      />
      {(refused !== null || problem) && (
        <Notice tone="problem">{refused === null ? problem : t('rules.bandTwice', { thickness: f.thickness(refused) })}</Notice>
      )}
      <AddBand
        full={bands.length >= MOST_BANDS}
        onAdd={(top) => {
          if (hasTop(bands, top)) {
            setRefused(top)
            return
          }
          setRefused(null)
          onChange(addBand(bands, top))
        }}
      />
    </div>
  )
}

function AddBand({ full, onAdd }: { full: boolean; onAdd: (thickness_mm: number) => void }) {
  const { t } = useI18n()
  const [top, setTop] = useState<number | null>(null)
  const [missing, setMissing] = useState(false)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setMissing(top === null)
    if (top === null) return
    onAdd(top)
    setTop(null)
  }
  return (
    <form className={css.add} onSubmit={submit} noValidate>
      <NumberField
        {...THICKNESS}
        label={t('rules.newBand')}
        className={css.short}
        error={missing && top === null ? t('input.required') : null}
        value={top}
        disabled={full}
        onCommit={setTop}
      />
      <Button type="submit" icon="plus" disabled={full}>
        {t('rules.addBand')}
      </Button>
    </form>
  )
}
