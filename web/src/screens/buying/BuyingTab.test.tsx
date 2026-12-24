import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Advice, Batch } from '../../api/types'
import { INCH, show } from '../../testing/render'
import { type Call, fakeServer, refuse } from '../../testing/server'
import { demoBatch, demoOrders } from '../plan/testData'
import { BuyingTab } from './BuyingTab'

const advice = (grade: string, stock: number, loss: number, change: Partial<Advice> = {}): Advice => {
  const widths = [1000, 1010, 1020, 1030, stock].toSorted((a, b) => a - b).map((width_mm) => ({
    width_mm, in_stock: width_mm === stock, loss_pct: width_mm === stock ? loss : width_mm === 1010 ? 0.7 : 5,
  }))
  return {
    grade, thickness_mm: 1.5, orders: 4, weight_kg: 10_000, unserved_orders: 0, unserved_kg: 0, left_out_orders: 0, left_out_kg: 0,
    stock_widths_mm: [800, stock], widths, skipped: 0, best: [], ...change,
  }
}

/** The same material with no coil of it in stock. */
const notInStock = (grade: string, change: Partial<Advice> = {}): Advice => {
  const some = advice(grade, 1250, 0.8)
  return { ...some, stock_widths_mm: [], widths: some.widths.map((w) => ({ ...w, in_stock: false })), unserved_orders: 4, unserved_kg: 10_000, ...change }
}

let count = 0
function open(answer: (call: Call) => unknown, change: Partial<Batch> = {}, units = {}) {
  const id = `y${++count}`
  const calls = fakeServer({ [`POST /batches/${id}/advice`]: answer })
  const batch = demoBatch({ id, ...change })
  const tab = <BuyingTab batch={batch} save={() => Promise.reject(new Error('not used'))} saving={false} reload={async () => {}} query={{}} />
  return { ...show(tab, units), tab, calls, user: userEvent.setup() }
}

describe('BuyingTab', () => {
  it('lists material recommendations in the same order as the charts', async () => {
    const { user } = open(() => [advice('DC01', 1250, 0.8), advice('S355MC', 1500, 14)])
    await user.click(await screen.findByText('Recommended widths (2)'))
    const rows = within(screen.getByRole('table', { name: 'Recommended widths' })).getAllByRole('row')
    expect(rows[1]?.textContent).toMatch(/S355MC.*1,010.*0.70%/)
    expect(rows[2]?.textContent).toContain('DC01')
  })

  it('puts the material with the most to gain first and compares with the stock', async () => {
    open(() => [advice('DC01', 1250, 0.8), advice('S355MC', 1500, 14)])
    const [first, second] = await screen.findAllByRole('heading', { level: 3 })
    expect(first?.textContent).toContain('S355MC 1.50')
    expect(second?.textContent).toContain('DC01')
    screen.getByText(/Coils of 1,010.mm could lose as little as 0.70%. The best width in stock, 1,500.mm, gets down to 14.00%./)
    screen.getByText(/The widths in stock are good already/)
    expect(screen.getAllByText('too narrow for the widest order')).toHaveLength(2)
    screen.getByText(/It assumes enough metal of that one width, ignores setups/)
  })

  it('says how many orders have no fitting coil', async () => {
    open(() => [advice('DC01', 1250, 0.8, { orders: 12, unserved_orders: 3, unserved_kg: 2500 })])
    const heading = await screen.findByRole('heading', { level: 3 })
    expect(heading.nextSibling?.textContent).toMatch(/^12 orders, 10,000.kg. 3 of them \(2,500.kg\) have no fitting coil in stock$/)
    expect(document.body.textContent).not.toContain('The widths in stock are good already')
  })

  it('compares with nothing when the material is not in stock, and puts it first', async () => {
    open(() => [advice('S355MC', 1500, 14), notInStock('S700MC', { weight_kg: 100 })])
    const [first] = await screen.findAllByRole('heading', { level: 3 })
    const panel = first?.closest('section') as HTMLElement
    within(panel).getByRole('heading', { name: /S700MC/ })
    within(panel).getByText(/^Nothing of this grade and thickness is in stock. Coils of 1,010.mm could lose as little as 0.70%.$/)
    expect(panel.textContent).not.toMatch(/No width in stock is wide enough|of them|in stockl/)
    expect(within(panel).getByText('Widths in stock').nextSibling?.textContent).toBe('none')
  })

  it('points out orders the line cannot make at any width, even when there are no others', async () => {
    open(() => [
      advice('DC01', 1250, 0.8, { left_out_orders: 2, left_out_kg: 900 }),
      notInStock('DC04', { orders: 0, weight_kg: 0, unserved_orders: 0, unserved_kg: 0, widths: [], left_out_orders: 1, left_out_kg: 300 }),
    ])
    await screen.findByText(/^2 more orders of this material \(900.kg\) are not in these figures/)
    const panel = screen.getByRole('heading', { name: /DC04/ }).closest('section') as HTMLElement
    within(panel).getByText(/^1 more order of this material \(300.kg\) is not in these figures/)
    expect(panel.textContent).not.toMatch(/0 orders|%/)
  })

  it('says which widths are missing and does not call them too narrow', async () => {
    open(() => [advice('DC01', 1250, 0.8, { skipped: 3, stock_widths_mm: [800, 1250, 1400] })])
    await screen.findByText(/^3 widths between these were left out because time was short/)
    expect(screen.getAllByText('too narrow for the widest order')).toHaveLength(1)
  })

  it('reads out the curve with the keyboard and offers a table', async () => {
    const { user } = open(() => [advice('DC01', 1250, 0.8)])
    const chart = await screen.findByRole('img', { name: /^DC01/ })
    chart.focus()
    await user.keyboard('{Home}{ArrowRight}')
    expect(chart.parentElement?.textContent).toContain('1,010\u00A0mm0.70% lowest metal loss')
    await user.click(screen.getByText('All widths as a table'))
    within(screen.getByRole('table', { name: 'All widths as a table' })).getByText('1,250')
  })

  it('asks again only when step or data change', async () => {
    const { user, calls, tab, unmount } = open(() => [advice('DC01', 1250, 0.8)])
    await screen.findByRole('heading', { level: 3 })
    unmount()
    show(tab)
    await screen.findByRole('heading', { level: 3 })
    expect(calls).toHaveLength(1)
    await user.selectOptions(screen.getByRole('combobox', { name: 'Try a width every' }), '20')
    await waitFor(() => expect(calls.map((c) => c.body)).toEqual([{ step_mm: 10 }, { step_mm: 20 }]))
  })

  it('starts with whole inches for people who work in inches', async () => {
    const { calls } = open(() => [advice('DC01', 1250, 0.8)], {}, { units: INCH })
    await screen.findByRole('heading', { level: 3 })
    expect(calls[0]?.body).toEqual({ step_mm: 25.4 })
  })

  it('starts with a coarser step when there are many orders', async () => {
    const [first] = demoOrders
    if (!first) throw new Error('the demo has orders')
    const orders = Array.from({ length: 200 }, (_, i) => ({ ...first, id: `O${i}` }))
    const { calls } = open(() => [advice('DC01', 1250, 0.8)], { orders })
    await screen.findByRole('heading', { level: 3 })
    expect(calls[0]?.body).toEqual({ step_mm: 20 })
  })

  it('also advises somebody who has orders but no coils', async () => {
    const { calls } = open(() => [notInStock('DC01')], { coils: [] })
    await screen.findByRole('heading', { name: /DC01/ })
    expect(calls).toHaveLength(1)
  })

  it('explains an empty answer, missing data and a failure', async () => {
    const one = open(() => [])
    await screen.findByText('There is no width to compare')
    one.unmount()
    const two = open(() => [], { orders: [] })
    await screen.findByText('There are no orders yet')
    expect(two.calls).toHaveLength(0)
    two.unmount()
    open(() => refuse(503, 'advice_too_slow'))
    await screen.findByRole('button', { name: 'Try again' })
  })
})
