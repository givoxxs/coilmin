import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import type { Settings } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { UnitsProvider } from '../../lib/useFormat'
import { show } from '../../testing/render'
import { SettingsForm } from './SettingsForm'

function open(change: Partial<Settings> = {}, problems?: Record<string, string>) {
  const kept = { settings: { ...demo.settings, ...change } }
  function Form() {
    const [settings, setSettings] = useState(kept.settings)
    return (
      <UnitsProvider settings={settings}>
        <SettingsForm
          settings={settings}
          problems={problems}
          onChange={(next) => {
            kept.settings = next
            setSettings(next)
          }}
        />
      </UnitsProvider>
    )
  }
  show(<Form />)
  return { kept, user: userEvent.setup() }
}

const box = (name: string) => screen.getByLabelText<HTMLInputElement>(name)
const table = (name: string) => within(screen.getByRole('table', { name }))
const retype = async (user: ReturnType<typeof userEvent.setup>, name: string, text: string) => {
  await user.clear(box(name))
  await user.type(box(name), `${text}{Enter}`)
}

describe('SettingsForm', () => {
  it('works out what a rule comes to while it is changed', async () => {
    const { user, kept } = open()
    expect(screen.getByText('One change of knives costs €315.00.')).toBeTruthy() // 45 min at 420 an hour
    await retype(user, 'Changing the knives', '30')
    expect(screen.getByText('One change of knives costs €210.00.')).toBeTruthy()
    await retype(user, 'One hour of the line', '600')
    expect(screen.getByText('One change of knives costs €300.00.')).toBeTruthy()
    expect(kept.settings).toEqual({ ...demo.settings, setup_minutes: 30, line_cost_per_hour: 600 })
  })

  it('takes an unusual value but says so, and refuses an impossible one', async () => {
    const { user, kept } = open()
    await retype(user, 'Changing the knives', '600')
    expect(kept.settings.setup_minutes).toBe(600)
    expect(screen.getByText('Unusual. Most lines have 5 min to 180 min.')).toBeTruthy()
    await retype(user, 'Changing the knives', '2000')
    expect(kept.settings.setup_minutes).toBe(600)
    expect(screen.getByRole('alert').textContent).toContain('1,440')
    expect(box('Changing the knives').value).toBe('2000') // still there to be corrected
  })

  it('shows a length in feet to people who use inches, and keeps metres', async () => {
    const { user, kept } = open({ width_unit: 'in', weight_unit: 'lb', head_tail_m: 12.192 })
    expect(box('Head and tail').value).toBe('40')
    await retype(user, 'Head and tail', '50')
    expect(kept.settings.head_tail_m).toBeCloseTo(15.24)
  })

  it('hides rules that have no effect', async () => {
    const { user, kept } = open()
    await user.click(screen.getByRole('checkbox', { name: 'A coil may be run in part' }))
    expect(kept.settings.allow_partial).toBe(false)
    expect(screen.queryByRole('textbox', { name: 'Return at least' })).toBeNull()
    await user.click(screen.getByRole('checkbox', { name: 'Keep wide leftovers as stock' }))
    expect(screen.queryByRole('textbox', { name: 'A leftover is worth' })).toBeNull()
    expect(kept.settings.remnant_value_pct).toBe(75) // comes back when it is switched on again
  })

  it('never lets the scrap edge be narrower than the widest trim', async () => {
    const { user, kept } = open()
    await retype(user, 'Widest scrap edge per side', '10') // the thickest coils lose 16 mm per side
    expect(kept.settings.max_edge_mm).toBe(demo.settings.max_edge_mm)
    expect(screen.getByRole('alert').textContent).toContain('16 mm')
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('checkbox', { name: /scrap winder/ }))
    expect(kept.settings.max_edge_mm).toBeNull()
    expect(screen.queryByRole('textbox', { name: 'Widest scrap edge per side' })).toBeNull()
  })

  it('adds a thickness row with the limits that counted for it before, in the right place', async () => {
    const { user, kept } = open()
    await user.type(box('New row up to thickness'), '2,5')
    await user.click(screen.getByRole('button', { name: 'Add row' }))
    const three = demo.settings.bands.find((b) => b.max_thickness_mm === 3)
    expect(kept.settings.bands.map((b) => b.max_thickness_mm)).toEqual([0.8, 1.5, 2, 2.5, 3, 4, 6, null])
    expect(kept.settings.bands[3]).toEqual({ ...three, max_thickness_mm: 2.5 })
    expect(table('Limits by thickness').getAllByRole('row')).toHaveLength(9)
    await user.click(screen.getByRole('button', { name: 'Delete row 4' }))
    expect(kept.settings.bands).toEqual(demo.settings.bands)
  })

  it('refuses a second row for the same thickness and an empty one', async () => {
    const { user, kept } = open()
    await user.click(screen.getByRole('button', { name: 'Add row' }))
    expect(screen.getByRole('alert').textContent).toContain('Fill this in.')
    await user.type(box('New row up to thickness'), '2{Enter}')
    expect(screen.getByRole('alert').textContent).toMatch(/already a row for 2\.00\smm/)
    await retype(user, 'Up to thickness, row 1', '1.5')
    expect(screen.getByRole('alert').textContent).toMatch(/already a row for 1\.50\smm/)
    expect(kept.settings.bands).toEqual(demo.settings.bands)
  })

  it('counts strips from cuts and marks a row with unusual limits', async () => {
    const { user, kept } = open()
    await retype(user, 'Most cuts, row 1', '90')
    expect(kept.settings.bands[0]?.max_cuts).toBe(90)
    const row = within(table('Limits by thickness').getAllByRole('row')[1] as HTMLElement)
    expect(row.getByText('89')).toBeTruthy()
    expect(row.getByText('Unusual: Most cuts')).toBeTruthy()
  })

  it('adds grades that may replace each other, in one or both directions', async () => {
    const { user, kept } = open({ substitutions: [{ order_grade: 'DC01', coil_grade: 'DC03' }] })
    const add = async (order: string, coil: string) => {
      await user.clear(box('Ordered grade'))
      await user.clear(box('May be cut from coils of grade'))
      if (order) await user.type(box('Ordered grade'), order)
      await user.type(box('May be cut from coils of grade'), coil)
      await user.click(screen.getByRole('button', { name: 'Add' }))
    }
    await add('', 'DC03')
    expect(screen.getByRole('alert').textContent).toContain('Fill in both grades.')
    await add('DC01', 'dc 01')
    expect(screen.getByRole('alert').textContent).toContain('the same grade')
    await add('dc01', 'DC03')
    expect(screen.getByRole('alert').textContent).toContain('already in the list')
    expect(kept.settings.substitutions).toHaveLength(1)
    await user.click(screen.getByRole('checkbox', { name: 'Also the other way round' }))
    await add('DC01', 'DC03') // one direction is there already
    expect(kept.settings.substitutions.slice(1)).toEqual([{ order_grade: 'DC03', coil_grade: 'DC01' }])
    await user.click(screen.getByRole('button', { name: 'Delete: DC01 from DC03' }))
    expect(kept.settings.substitutions).toEqual([{ order_grade: 'DC03', coil_grade: 'DC01' }])
  })

  it('takes a currency in small letters and refuses a sign', async () => {
    const { user, kept } = open()
    await retype(user, 'Currency', 'vnd')
    expect(kept.settings.currency).toBe('VND')
    await retype(user, 'Currency', '$')
    expect(kept.settings.currency).toBe('VND')
    expect(screen.getByRole('alert').textContent).toContain('“$” is not a currency code')
  })

  it('shows what the server has refused at the rule', () => {
    open({}, { density_g_cm3: 'The server does not like this.', bands: 'Rows are not in order.' })
    const field = box('Density of the metal')
    expect(field.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getAllByRole('alert').map((e) => e.textContent)).toEqual(['Rows are not in order.', 'The server does not like this.'])
  })
})
