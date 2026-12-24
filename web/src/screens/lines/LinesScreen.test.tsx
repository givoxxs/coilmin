import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Batch, Settings } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { type Call, fakeServer, refuse as no, someBatch, someSummary } from '../../testing/server'
import { show } from '../../testing/render'
import { LinesScreen } from './LinesScreen'

function open({ refuse, batch }: { refuse?: boolean; batch?: Batch } = {}) {
  const kept = { settings: { ...demo.settings, name: 'Line 1' }, batch }
  fakeServer({
    'GET /lines': () => [{ id: 'l1', settings: kept.settings }],
    'PUT /lines/l1': ({ body }: Call) => {
      if (refuse) return no(422, 'validation_failed', { fields: [{ path: 'settings', message: 'The server does not like this.' }] })
      kept.settings = (body as { settings: Settings }).settings
      return { id: 'l1', settings: kept.settings }
    },
    'GET /batches': () => (kept.batch ? [someSummary()] : []),
    'GET /batches/b1': () => kept.batch,
    'PATCH /batches/b1': ({ body }: Call) => {
      const { rev, settings } = body as { rev: number; settings: Settings }
      if (!kept.batch || rev !== kept.batch.rev) return no(409, 'stale_rev', { rev: kept.batch?.rev })
      kept.batch = { ...kept.batch, settings, rev: rev + 1 }
      return kept.batch
    },
  })
  show(<LinesScreen chosen={undefined} />)
  return { kept, user: userEvent.setup() }
}

const knives = () => screen.findByRole<HTMLInputElement>('textbox', { name: 'Changing the knives' })
const dialog = () => within(screen.getByRole('dialog'))

describe('LinesScreen', () => {
  it('saves a rule as soon as it is changed', async () => {
    const { kept, user } = open()
    await user.clear(await knives())
    await user.type(await knives(), '30{Enter}')
    await waitFor(() => expect(kept.settings.setup_minutes).toBe(30))
    expect(await screen.findByText('All changes saved')).toBeTruthy()
  })

  it('changes the currency of a line together with its two prices', async () => {
    const { kept, user } = open()
    const currency = await screen.findByRole('combobox', { name: 'Currency' })
    await user.clear(currency)
    await user.type(currency, 'VND{Enter}')
    const [price, hour] = dialog().getAllByRole<HTMLInputElement>('textbox')
    if (!price || !hour) throw new Error('two prices are asked for')
    await user.type(price, '17500')
    await user.type(hour, '1500000')
    await user.click(dialog().getByRole('button', { name: 'Change to VND' }))
    await waitFor(() => expect(kept.settings).toMatchObject({ currency: 'VND', price_per_kg: 17_500, line_cost_per_hour: 1_500_000 }))
  })

  it('keeps what somebody else has saved in the meantime', async () => {
    const { kept, user } = open()
    await knives()
    kept.settings = { ...kept.settings, price_per_kg: 9.99 }
    await user.clear(await knives())
    await user.type(await knives(), '30{Enter}')
    await waitFor(() => expect(kept.settings.setup_minutes).toBe(30))
    expect(kept.settings.price_per_kg).toBe(9.99)
  })

  it('shows what somebody else has saved when the window is used again', async () => {
    const { kept } = open()
    await knives()
    kept.settings = { ...kept.settings, setup_minutes: 20 }
    act(() => void dispatchEvent(new Event('focus')))
    await waitFor(async () => expect((await knives()).value).toBe('20'))
  })

  it('does not ask about another line when the one in question is gone', async () => {
    let lines = ['l1', 'l2', 'l3'].map((id) => ({ id, settings: { ...demo.settings, name: `Line ${id}` } }))
    const calls = fakeServer({ 'GET /lines': () => lines, 'DELETE /lines/l2': () => no(404, 'not_found') })
    show(<LinesScreen chosen="l2" />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Delete this line' }))
    await screen.findByText('Delete “Line l2”?')
    lines = lines.filter((l) => l.id !== 'l2')
    act(() => void dispatchEvent(new Event('focus')))
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Line l2', hidden: true })).toBeNull())
    await user.click(within(screen.getByRole('dialog', { name: 'Delete “Line l2”?' })).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.path)).toEqual(['/lines/l2']))
  })

  it('copies the rules as they are after a save that was still on its way', async () => {
    const { kept, user } = open({ batch: someBatch() })
    await knives()
    kept.settings = { ...kept.settings, price_per_kg: 9.99 } // by somebody else
    await user.clear(await knives())
    await user.type(await knives(), '30')
    await user.click(screen.getByRole('button', { name: 'Copy rules to a batch' }))
    await waitFor(() => expect(kept.settings.setup_minutes).toBe(30))
    await dialog().findByText(/9\.99/)
    await user.click(dialog().getAllByRole('button').at(-1) as HTMLElement)
    await waitFor(() => expect(kept.batch?.settings).toEqual(kept.settings))
  })

  it('shows a refusal at the rule that was changed and goes back to the old value', async () => {
    const { user } = open({ refuse: true })
    await user.clear(await knives())
    await user.type(await knives(), '30{Enter}')
    await waitFor(async () => expect((await knives()).getAttribute('aria-invalid')).toBe('true'))
    expect((await knives()).value).toBe('45')
  })

  it('copies the rules to a batch, and shows again what changes when somebody was faster', async () => {
    const { kept, user } = open({ batch: someBatch({ settings: { ...demo.settings, name: 'Line 9', setup_minutes: 20 } }) })
    await user.click(await screen.findByRole('button', { name: 'Copy rules to a batch' }))
    expect((await dialog().findByRole('row', { name: /Changing the knives/ })).textContent).toBe('Changing the knives20 min45 min')
    if (kept.batch) kept.batch = { ...kept.batch, rev: 5, settings: { ...kept.batch.settings, setup_minutes: 25 } }
    await user.click(dialog().getByRole('button', { name: 'Replace the rules of the batch' }))
    expect((await dialog().findByRole('row', { name: /25 min/ })).textContent).toBe('Changing the knives25 min45 min')
    await user.click(dialog().getByRole('button', { name: 'Replace the rules of the batch' }))
    expect(await screen.findByText('Batch “Week 52” now has the rules of “Line 1”.')).toBeTruthy()
    expect(kept.batch?.settings).toEqual(kept.settings)
  })

  it('says why nothing can be copied when there is no batch', async () => {
    const { user } = open()
    await user.click(await screen.findByRole('button', { name: 'Copy rules to a batch' }))
    expect(await dialog().findByText(/There is no batch yet/)).toBeTruthy()
    expect(dialog().getByRole<HTMLButtonElement>('button', { name: 'Replace the rules of the batch' }).disabled).toBe(true)
  })
})
