import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useSyncExternalStore } from 'react'
import { describe, expect, it } from 'vitest'
import type { Batch, BatchPatch, Line, Settings } from '../../api/types'
import { BatchStore } from '../../app/batchStore'
import { demo } from '../../fixtures/demo'
import { type Call, fakeServer, refuse as no, someBatch } from '../../testing/server'
import { show } from '../../testing/render'
import { RulesTab } from './RulesTab'

const line = (id: string, change: Partial<Settings> = {}): Line => ({ id, settings: { ...demo.settings, name: id, ...change } })
let count = 0

async function open(settings: Partial<Settings> = {}, { lines = [line('Line 1'), line('Line 2', { setup_minutes: 20 })], refuse }: {
  lines?: Line[]
  refuse?: string
} = {}) {
  const id = `r${++count}`
  const kept: { batch: Batch; lines: Line[] } = {
    batch: someBatch({ id, settings: { ...demo.settings, name: 'Line 1', ...settings } }),
    lines,
  }
  fakeServer({
    'GET /lines': () => kept.lines,
    'PUT /lines/Line%201': ({ body }: Call) => {
      kept.lines = [{ id: 'Line 1', ...(body as { settings: Settings }) }, ...kept.lines.slice(1)]
      return kept.lines[0]
    },
    'POST /lines': ({ body }: Call) => {
      kept.lines = [...kept.lines, { id: 'new', ...(body as { settings: Settings }) }]
      return kept.lines.at(-1)
    },
    [`GET /batches/${id}`]: () => kept.batch,
    [`PATCH /batches/${id}`]: ({ body }: Call) => {
      const { rev, ...patch } = body as BatchPatch & { rev: number }
      if (refuse) return no(422, 'validation_failed', { fields: [{ path: refuse, message: 'The server does not like this.' }] })
      if (rev !== kept.batch.rev) return no(409, 'stale_rev', { rev: kept.batch.rev })
      kept.batch = { ...kept.batch, ...patch, rev: rev + 1 }
      return kept.batch
    },
  })
  const store = new BatchStore(id)
  await store.load()
  function Tab() {
    const { batch } = useSyncExternalStore(store.subscribe, store.getState)
    return batch && <RulesTab batch={batch} save={store.save} saving={false} reload={store.load} query={{}} />
  }
  show(<Tab />)
  return { kept, store, user: userEvent.setup() }
}

const box = (name: string) => screen.getByRole<HTMLInputElement>('textbox', { name })
const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name })
const dialog = () => within(screen.getByRole('dialog'))
const retype = async (user: ReturnType<typeof userEvent.setup>, name: string, text: string) => {
  await user.clear(box(name))
  await user.type(box(name), `${text}{Enter}`)
}

describe('RulesTab', () => {
  it('saves a changed rule, says how far the batch is from its line, and takes the change back', async () => {
    const { kept, user } = await open()
    expect(await screen.findByText('They are the same as on the saved line “Line 1”.')).toBeTruthy()
    await retype(user, 'Changing the knives', '30')
    await waitFor(() => expect(kept.batch.settings.setup_minutes).toBe(30))
    expect(screen.getByText('One rule differs from the saved line “Line 1”.')).toBeTruthy()
    expect(screen.getByText('Rule changed: Changing the knives')).toBeTruthy()
    await user.click(button('Undo'))
    await waitFor(() => expect(kept.batch.settings).toEqual({ ...demo.settings, name: 'Line 1' }))
  })

  it('takes a change of currency back together with its prices', async () => {
    const { kept, user } = await open()
    const currency = screen.getByRole('combobox', { name: 'Currency' }) // it has a list of the usual ones
    await user.clear(currency)
    await user.type(currency, 'VND{Enter}')
    const [price, hour] = dialog().getAllByRole<HTMLInputElement>('textbox')
    if (!price || !hour) throw new Error('two prices are asked for')
    await user.type(price, '17500')
    await user.type(hour, '1500000')
    await user.click(dialog().getByRole('button', { name: 'Change to VND' }))
    await waitFor(() => expect(kept.batch.settings).toMatchObject({ currency: 'VND', price_per_kg: 17_500, line_cost_per_hour: 1_500_000 }))
    expect(kept.batch.rev).toBe(2)
    expect(screen.getByText('Currency changed to VND')).toBeTruthy()
    await user.click(button('Undo'))
    await waitFor(() => expect(kept.batch.settings).toEqual({ ...demo.settings, name: 'Line 1' }))
  })

  it('keeps both of two quick changes, and a third one made elsewhere that was loaded in between', async () => {
    const { kept, store, user } = await open()
    await retype(user, 'Changing the knives', '30')
    await retype(user, 'Changing the coil', '10')
    await waitFor(() => expect(kept.batch.settings).toMatchObject({ setup_minutes: 30, handling_minutes: 10 }))
    kept.batch = { ...kept.batch, rev: 9, settings: { ...kept.batch.settings, price_per_kg: 9 } }
    await store.load()
    await retype(user, 'Head and tail', '5')
    await waitFor(() => expect(kept.batch.settings).toMatchObject({ setup_minutes: 30, head_tail_m: 5, price_per_kg: 9 }))
  })

  it('shows a refusal at the rule and goes back to the old value', async () => {
    const { user } = await open({}, { refuse: 'settings.setup_minutes' })
    await retype(user, 'Changing the knives', '30')
    expect((await screen.findByText('The server does not like this.')).id).toBe(
      box('Changing the knives').getAttribute('aria-describedby')?.split(' ').at(-1),
    )
    expect(box('Changing the knives').value).toBe('45')
  })

  it('takes over the rules of a line after showing what changes', async () => {
    const { kept, user } = await open()
    await waitFor(() => expect(button('Take rules from a line').disabled).toBe(false))
    await user.click(button('Take rules from a line'))
    expect(dialog().getByText('All rules are the same. Nothing would change.')).toBeTruthy()
    expect(dialog().getByRole<HTMLButtonElement>('button', { name: 'Take these rules' }).disabled).toBe(true)
    await user.selectOptions(dialog().getByRole('combobox'), 'Line 2')
    expect(dialog().getByRole('row', { name: /Changing the knives/ }).textContent).toBe('Changing the knives45 min20 min')
    await user.click(dialog().getByRole('button', { name: 'Take these rules' }))
    await waitFor(() => expect(kept.batch.settings).toMatchObject({ name: 'Line 2', setup_minutes: 20 }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('writes the rules back to their line, which keeps its name', async () => {
    const { kept, user } = await open({ setup_minutes: 30, substitutions: [{ order_grade: 'A', coil_grade: 'B' }] })
    await screen.findByText('2 rules differ from the saved line “Line 1”.')
    await user.click(button('Save rules to a line'))
    expect(dialog().getByRole('row', { name: /A from B/ }).textContent).toBe('A from Bnot allowedallowed')
    await user.click(dialog().getByRole('button', { name: 'Overwrite the line' }))
    expect(await screen.findByText('They are the same as on the saved line “Line 1”.')).toBeTruthy()
    expect(kept.lines[0]?.settings).toEqual(kept.batch.settings)
  })

  it('makes a new line of the rules when theirs is gone', async () => {
    const { kept, user } = await open({ name: 'Old line' })
    await screen.findByText('No saved line is called “Old line”.')
    await user.click(button('Save rules to a line'))
    await user.click(dialog().getByRole('button', { name: 'Save as new line' }))
    await waitFor(() => expect(kept.lines.at(-1)?.settings.name).toBe('Old line'))
    expect(kept.lines).toHaveLength(3)
  })
})
