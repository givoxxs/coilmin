import { type ReactNode, useMemo, useState } from 'react'
import type { ViewOrder, WeightUnit, WidthUnit } from '../api/types'
import { LanguageSwitch } from '../app/LanguageSwitch'
import { Button, IconButton, LinkButton } from '../components/Button'
import { CoilBar, OrderMark } from '../components/CoilBar'
import { ConfirmDialog, Dialog } from '../components/Dialog'
import { EmptyState } from '../components/EmptyState'
import { Checkbox, RadioGroup, SelectField, TextField, TextInput } from '../components/Field'
import { FileDrop } from '../components/FileDrop'
import { FloorGauge } from '../components/FloorGauge'
import { Menu } from '../components/Menu'
import { Notice } from '../components/Notice'
import { NumberField, NumberInput } from '../components/NumberField'
import { Progress } from '../components/Progress'
import { type Column, Table } from '../components/Table'
import { Tabs } from '../components/Tabs'
import { useToast } from '../components/Toast'
import { Tooltip } from '../components/Tooltip'
import { demo } from '../fixtures/demo'
import { assignStripColors } from '../lib/stripColors'
import { UnitsProvider, useFormat } from '../lib/useFormat'
import css from './Gallery.module.css'

const UNITS: Record<'metric' | 'inch', { width_unit: WidthUnit; weight_unit: WeightUnit; currency: string }> = {
  metric: { width_unit: 'mm', weight_unit: 'kg', currency: 'EUR' },
  inch: { width_unit: 'in', weight_unit: 'lb', currency: 'USD' },
}

/** Every shared component with real data: http://127.0.0.1:<port>/gallery.html. Only for development, texts are English. */
export function Gallery() {
  const [units, setUnits] = useState<'metric' | 'inch'>('metric')
  return (
    <UnitsProvider settings={UNITS[units]}>
      <main className={css.page}>
        <div className="row">
          <h1>Coilmin components</h1>
          <LanguageSwitch />
          <Tabs
            label="Units"
            value={units}
            onChange={setUnits}
            tabs={[
              { value: 'metric', label: 'mm, kg, EUR' },
              { value: 'inch', label: 'in, lb, USD' },
            ]}
          >
            {null}
          </Tabs>
        </div>
        <Gauges />
        <Coils />
        <Controls />
        <Messages />
        <Tables />
      </main>
    </UnitsProvider>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={css.section}>
      <h2>{title}</h2>
      <div className="stack">{children}</div>
    </section>
  )
}

function Gauges() {
  const f = useFormat()
  const { plan, hand } = demo
  const floor = plan.totals.metal_floor ?? null
  const write = (value: number) => `${f.money(value)} (${f.percent((value / plan.totals.metal_value) * 100)})`
  return (
    <Section title="FloorGauge">
      <div className="panel" style={{ padding: 16 }}>
        <FloorGauge
          floor={floor}
          plan={{ value: plan.totals.metal_cost }}
          other={{ value: hand.totals.metal_cost, label: 'Plan that was run' }}
          format={write}
        />
      </div>
      <div className="panel" style={{ padding: 16 }}>
        <FloorGauge floor={floor} plan={{ value: plan.totals.metal_cost }} />
      </div>
      <div className="panel" style={{ padding: 16 }}>
        <FloorGauge floor={13100} plan={{ value: 13168 }} other={{ value: 13400, label: 'Plan that was run' }} />
      </div>
      <div className="panel" style={{ padding: 16 }}>
        <FloorGauge floor={9950} plan={{ value: 9950 }} />
      </div>
      <div className="panel" style={{ padding: 16, maxWidth: 340 }}>
        <FloorGauge floor={null} plan={{ value: 380 }} />
      </div>
      <div className="panel" style={{ padding: 16, maxWidth: 340 }}>
        <FloorGauge floor={300} plan={{ value: 380 }} other={{ value: 410, label: 'Plan that was run' }} />
      </div>
    </Section>
  )
}

const CROWDED = [18, 22, 14, 30, 25, 40, 16, 20, 35, 28]

function Coils() {
  const [selected, setSelected] = useState<string | null>(null)
  const { runs, orders } = demo.plan
  const colors = useMemo(() => assignStripColors(runs), [runs])
  const byId = useMemo(() => new Map<string, ViewOrder>(orders.map((o) => [o.id, o])), [orders])
  const widest = Math.max(...runs.map((r) => r.width_mm))
  const pick = (order: string) => setSelected((old) => (old === order ? null : order))
  const crowded = useMemo(() => crowdedRun(), [])
  const crowdedColors = useMemo(() => assignStripColors([crowded]), [crowded])
  return (
    <Section title="CoilBar">
      <div className={css.coils}>
        {runs.slice(0, 6).map((run) => (
          <CoilBar key={run.n} run={run} colors={colors} scaleMm={widest} orders={byId} selected={selected} onSelect={pick} />
        ))}
        <CoilBar run={crowded} colors={crowdedColors} />
      </div>
      <div className={css.coils}>
        {runs.slice(6, 22).map((run) => (
          <CoilBar
            key={run.n}
            dense
            run={run}
            colors={colors}
            scaleMm={widest}
            orders={byId}
            selected={selected}
            onSelect={pick}
          />
        ))}
      </div>
      <div className="row">
        {[...colors.keys()].slice(0, 14).map((order) => (
          <OrderMark key={order} order={order} colors={colors} />
        ))}
      </div>
    </Section>
  )
}

/** 44 narrow strips for ten orders, a leftover and a scrap strip. */
function crowdedRun() {
  let at = 6.5
  const pieces = CROWDED.flatMap((width, i) =>
    Array.from({ length: 8 - (i % 5) }, () => {
      const piece = { kind: 'strip' as const, order: `N-${i + 1}`, width_mm: width, from_mm: at, to_mm: at + width, kg: 300, coil_kg: 100 }
      at += width
      return piece
    }),
  )
  const tail = [
    { kind: 'remnant' as const, width_mm: 120, from_mm: at, to_mm: at + 120, kg: 900 },
    { kind: 'scrap' as const, width_mm: 70, from_mm: at + 120, to_mm: at + 190, kg: 500 },
    { kind: 'edge' as const, width_mm: 6.5, from_mm: at + 190, to_mm: at + 196.5, kg: 40 },
  ]
  return {
    coil: 'C-NARROW',
    width_mm: at + 196.5,
    pieces: [{ kind: 'edge' as const, width_mm: 6.5, from_mm: 0, to_mm: 6.5, kg: 40 }, ...pieces, ...tail],
    strips: CROWDED.map((_, i) => ({ order: `N-${i + 1}`, count: 8 - (i % 5) })),
    consumed_kg: 6000,
    coil_kg: 10000,
    rest_kg: 4000,
    whole: false,
    segments: 3,
  }
}

function Controls() {
  const toast = useToast()
  const [width, setWidth] = useState<number | null>(133.35)
  const [weight, setWeight] = useState<number | null>(18500)
  const [price, setPrice] = useState<number | null>(1.1)
  const [share, setShare] = useState<number | null>(21)
  const [name, setName] = useState('Slitting line 2')
  const [kind, setKind] = useState<'order' | 'stock'>('order')
  const [paper, setPaper] = useState<'a4' | 'letter'>('a4')
  const [checked, setChecked] = useState(true)
  const [dialog, setDialog] = useState<'form' | 'delete' | null>(null)
  return (
    <Section title="Controls">
      <div className="row">
        <Button look="primary">Start planning</Button>
        <Button icon="upload">Import</Button>
        <Button look="quiet">Show all</Button>
        <Button look="danger" icon="trash" onClick={() => setDialog('delete')}>
          Delete
        </Button>
        <Button disabled>Not now</Button>
        <Button busy look="primary">
          Working
        </Button>
        <Button small>Small</Button>
        <LinkButton href="#/batches" icon="download">
          Tickets
        </LinkButton>
        <IconButton icon="lock" label="Lock this run" />
        <Menu
          label="Export"
          text="Export"
          items={[
            { label: 'Slit tickets (PDF)', href: '#x', icon: 'download' },
            { label: 'Rename', icon: 'pencil', onSelect: () => toast({ text: 'Rename chosen' }) },
            { label: 'Delete', icon: 'trash', danger: true, disabled: 'The only plan', onSelect: () => {} },
          ]}
        />
        <Tooltip text="A short explanation for the curious">
          <Button onClick={() => setDialog('form')}>Open a dialog</Button>
        </Tooltip>
      </div>
      <div className={css.fields}>
        <NumberField label="Strip width" kind="width" value={width} onCommit={setWidth} above={0} max={5000} required />
        <NumberField label="Weight" kind="weight" value={weight} onCommit={setWeight} min={0} hint="Without head and tail" />
        <NumberField label="Price" kind="price" value={price} onCommit={setPrice} above={0} optional />
        <NumberField label="Scrap value" kind="percent" value={share} onCommit={setShare} min={0} max={100} />
        <TextField label="Name" value={name} onCommit={setName} />
        <SelectField
          label="Kind"
          value={kind}
          onChange={setKind}
          options={[
            { value: 'order', label: 'Customer order' },
            { value: 'stock', label: 'Stock strip' },
          ]}
        />
        <RadioGroup
          label="Paper"
          value={paper}
          onChange={setPaper}
          options={[
            { value: 'a4', label: 'A4' },
            { value: 'letter', label: 'Letter', hint: '8.5 × 11 in' },
          ]}
        />
        <Checkbox label="Keep leftovers" hint="A wide enough side strip goes back to stock" checked={checked} onChange={setChecked} />
      </div>
      <FileDrop types={['.xlsx', '.csv']} maxMb={10} onFile={(file) => toast({ text: file.name })} />
      <Dialog
        open={dialog === 'form'}
        title="Rename plan"
        onClose={() => setDialog(null)}
        footer={
          <Button look="primary" onClick={() => setDialog(null)}>
            Save
          </Button>
        }
      >
        <TextField label="Name" value={name} onCommit={setName} />
      </Dialog>
      <ConfirmDialog
        open={dialog === 'delete'}
        danger
        title="Delete plan 3?"
        confirm="Delete"
        onClose={() => setDialog(null)}
        onConfirm={() => setDialog(null)}
      >
        <p>The plan and its certificate are deleted. Files you have downloaded are not affected.</p>
      </ConfirmDialog>
    </Section>
  )
}

function Messages() {
  const toast = useToast()
  return (
    <Section title="Messages">
      <Notice title="Two orders cannot be planned">There is no coil of grade AISI 304 in stock.</Notice>
      <Notice tone="warning" title="The data has changed since this plan was made">
        Plan again to get a floor that fits.
      </Notice>
      <Notice tone="problem">The file is damaged or incomplete.</Notice>
      <Notice tone="done">64 orders were imported.</Notice>
      <Progress label="Improving the plan" value={0.4} detail="24 s of 60 s" />
      <Progress label="Reading the data" value={null} />
      <div className="row">
        <Button onClick={() => toast({ text: 'Row deleted', action: { label: 'Undo', run: () => {} } })}>Toast with undo</Button>
        <Button onClick={() => toast({ tone: 'problem', text: 'Your change was not saved' })}>Problem toast</Button>
      </div>
      <div className="panel">
        <EmptyState title="No orders yet" actions={<Button look="primary">Import orders</Button>}>
          Import a list from Excel or type the orders in.
        </EmptyState>
      </div>
    </Section>
  )
}

type Row = { key: string; id: string; customer: string; width: number | null; weight: number }

function Tables() {
  const f = useFormat()
  const [rows, setRows] = useState<Row[]>(() =>
    Array.from({ length: 2000 }, (_, i) => ({
      key: String(i),
      id: `SO-${7300 + i}`,
      customer: ['Shelving Co', 'Furniture Plant', 'Drywall Systems', 'Tube Mill'][i % 4] ?? '',
      width: 40 + ((i * 37) % 460),
      weight: 1000 + ((i * 7919) % 14000),
    })),
  )
  const columns = useMemo((): Column<Row>[] => {
    const set = (key: string, change: Partial<Row>) =>
      setRows((old) => old.map((r) => (r.key === key ? { ...r, ...change } : r)))
    return [
      {
        key: 'id',
        header: 'Order',
        width: 140,
        sort: (r) => r.id,
        control: true,
        cell: (r) => <TextInput bare aria-label={`Order ${r.id}`} value={r.id} onCommit={(id) => set(r.key, { id })} />,
      },
      { key: 'customer', header: 'Customer', sort: (r) => r.customer, cell: (r) => r.customer },
      {
        key: 'width',
        header: 'Width',
        unit: f.units.width,
        hint: 'Width of one strip',
        width: 110,
        align: 'right',
        sort: (r) => r.width,
        control: true,
        cell: (r) => (
          <NumberInput
            bare
            kind="width"
            required
            above={0}
            max={5000}
            aria-label={`Width of ${r.id}`}
            value={r.width}
            onCommit={(width) => set(r.key, { width })}
          />
        ),
      },
      {
        key: 'weight',
        header: 'Weight',
        unit: f.units.weight,
        width: 130,
        align: 'right',
        sort: (r) => r.weight,
        cell: (r) => f.weight(r.weight, { unit: false }),
        foot: f.weight(rows.reduce((sum, r) => sum + r.weight, 0), { unit: false }),
      },
    ]
  }, [f, rows])
  return (
    <Section title="Table with 2,000 rows, two columns to type in">
      <Table
        label="Orders"
        columns={columns}
        rows={rows}
        rowKey={(r) => r.key}
        height={420}
        tone={(r) => (r.width !== null && r.width > 480 ? 'problem' : r.weight < 1200 ? 'warning' : undefined)}
      />
    </Section>
  )
}
