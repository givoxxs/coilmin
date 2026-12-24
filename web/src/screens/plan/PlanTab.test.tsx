import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useSyncExternalStore } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Batch, BatchPatch, Check, OrderRow, Plan, PlanIssue, RunRow, ViewOrder } from '../../api/types'
import { BatchStore } from '../../app/batchStore'
import { SessionContext } from '../../app/session'
import { demo } from '../../fixtures/demo'
import { parseRoute, useRoute } from '../../lib/router'
import { connection, fakeEvents, FakeSource } from '../../testing/eventSource'
import { show } from '../../testing/render'
import { answer, type Call, fakeServer, refuse, session } from '../../testing/server'
import { PlanTab } from './PlanTab'
import { demoBatch, demoOrders, somePlan, summaryOf } from './testData'

const plan = somePlan()
const run = plan.runs[0]
const strip = run?.strips[0]
if (!run || !strip) throw new Error('the demo has a first run')

let count = 0

/** The tab with a server that keeps the batch and its plans. */
async function open(plans: Plan[], { more = {}, lang, ...change }: Partial<Omit<Batch, 'plans'>> & {
  more?: Record<string, (call: Call) => unknown>
  lang?: 'en' | 'vi'
} = {}) {
  const id = `b${++count}` // locks and changes are kept per batch
  const kept = { batch: demoBatch({ id, ...change }), plans }
  const batch = (): Batch => ({ ...kept.batch, plans: kept.plans.map(summaryOf) })
  const priced = ({ body }: Call): Check => {
    const { runs } = body as { runs: RunRow[] }
    const same = JSON.stringify(runs) === JSON.stringify(plan.runs)
    const problems = same ? [] : [{ code: 'R3' as const, where: `run 1, coil ${run?.coil}`, message: 'strips are too wide for the coil by 12000000 nm' }]
    return { feasible: same, view: { ...demo.plan, problems }, run_problems: [], issues: [] }
  }
  const calls = fakeServer({
    [`GET /batches/${id}`]: batch,
    [`PATCH /batches/${id}`]: ({ body }: Call) => {
      const { rev, ...patch } = body as BatchPatch & { rev: number }
      kept.batch = { ...kept.batch, ...patch, rev: rev + 1 }
      return batch()
    },
    [`POST /batches/${id}/check`]: priced,
    ...Object.fromEntries(
      plans.flatMap((p) => [
        [`GET /plans/${p.id}`, () => p],
        [`GET /plans/${p.id}/certificate.json`, () => ({ coils: [] })],
      ]),
    ),
    ...more,
  })
  const store = new BatchStore(id)
  await store.load()
  location.hash = `#/batches/${id}/plan`
  function Tab() {
    const { batch: now } = useSyncExternalStore(store.subscribe, store.getState)
    const route = useRoute()
    return now && route.screen === 'batch' ? <PlanTab batch={now} save={store.save} saving={false} reload={store.load} query={route.query} /> : null
  }
  const page = () => show(<SessionContext value={session}><Tab /></SessionContext>, { lang })
  let shown = page()
  const leaveAndReturn = () => {
    shown.unmount()
    shown = page()
  }
  return { id, kept, calls, leaveAndReturn, user: userEvent.setup() }
}

const bodyOf = (calls: Call[], path: string) => calls.findLast((c) => c.path === path)?.body

beforeEach(() => {
  sessionStorage.clear()
  fakeEvents()
})

describe('before the first plan', () => {
  it('sends people without data to the data', async () => {
    await open([], { coils: [] })
    screen.getByText('There is nothing to plan yet')
  })

  it('still shows the plans when their coils are used up and gone', async () => {
    await open([{ ...plan, stale: true }], { coils: [] })
    await screen.findByRole('heading', { name: /This plan loses/ })
  })

  it('warns when the prices of the coils cannot be in the currency of the rules', async () => {
    const coils = demoBatch().coils.map((c) => ({ ...c, price_per_kg: 18_900 }))
    const { id } = await open([], { coils })
    const warning = screen.getByText(/The coils have prices around 18,900(\.00)?\sEUR\/kg.*1\.10\sEUR\/kg/)
    expect(warning).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Open the rules' }).getAttribute('href')).toBe(`#/batches/${id}/rules`)
  })

  it('has nothing to say about the money of the sample, before and above a plan', async () => {
    await open([plan])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(screen.queryByText(/Some amounts do not fit together/)).toBeNull()
  })

  it('starts a search with the chosen time', async () => {
    const { id, calls, user } = await open([], { more: { [`POST /batches/b${count + 1}/solve`]: () => answer(202, { job: 'j1' }) } })
    screen.getByText(/64 orders|63 orders/)
    await user.click(screen.getByRole('radio', { name: /15/ }))
    await user.click(screen.getByRole('button', { name: 'Find a plan' }))
    await waitFor(() => expect(connection(0).url).toBe('/api/jobs/j1/events'))
    expect(bodyOf(calls, `/batches/${id}/solve`)).toEqual({ seconds: 15, locked: [], start_plan: null, name: 'Plan' })
  })

  it('does not search with another time than the one in the field', async () => {
    const { id, calls, user } = await open([], { more: { [`POST /batches/b${count + 1}/solve`]: () => answer(202, { job: 'j1' }) } })
    await user.click(screen.getByRole('radio', { name: 'Other' }))
    const field = screen.getByRole('textbox', { name: 'Seconds' })
    await user.clear(field)
    await user.type(field, '9000')
    await user.click(screen.getByRole('button', { name: 'Find a plan' }))
    await screen.findByText('Must be at most 600.')
    expect(bodyOf(calls, `/batches/${id}/solve`)).toBeUndefined()
    await user.clear(field)
    await user.type(field, '300')
    await user.click(screen.getByRole('button', { name: 'Find a plan' }))
    await waitFor(() => expect(bodyOf(calls, `/batches/${id}/solve`)).toMatchObject({ seconds: 300 }))
  })

  it('shows the search again to those who come back from another tab', async () => {
    const path = `POST /batches/b${count + 1}/solve`
    const { kept, user, leaveAndReturn } = await open([], { more: { [path]: () => {
      kept.batch = { ...kept.batch, running_job: 'j1' }
      return answer(202, { job: 'j1' })
    } } })
    await user.click(screen.getByRole('button', { name: 'Find a plan' }))
    await screen.findByRole('region', { name: 'Searching for a plan' })
    leaveAndReturn()
    await screen.findByRole('region', { name: 'Searching for a plan' })
  })

  it('says why a search could not start and stays usable', async () => {
    const { user } = await open([], { more: { [`POST /batches/b${count + 1}/solve`]: () => refuse(503, 'queue_full') } })
    await user.click(screen.getByRole('button', { name: 'Find a plan' }))
    await screen.findByRole('alert')
    expect(screen.getByRole('button', { name: 'Find a plan' }).hasAttribute('disabled')).toBe(false)
  })
})

describe('while it searches', () => {
  const job = { id: 'j1', batch_id: '', state: 'running', seconds: 60, started_at: null, plan_id: null, error: null }

  it('shows plan and floor, ends early on request and opens the result', async () => {
    const { kept, calls, user } = await open([], { running_job: 'j1', more: {
      'GET /jobs/j1': () => job, 'POST /jobs/j1/stop': () => answer(202, {}),
      'GET /plans/p1': () => plan, 'GET /plans/p1/certificate.json': () => ({ coils: [] }),
    } })
    act(() => connection(0).send(
      { type: 'queued', position: 1 }, { type: 'started', seconds: 60 },
      { type: 'progress', seconds: 1, phase: 'floor', cost: null, floor: 0 },
      { type: 'progress', seconds: 3, phase: 'build', cost: 40_000, floor: 17_000 },
    ))
    const live = screen.getByRole('region', { name: 'Searching for a plan' })
    await within(live).findByText('€40,000', { selector: 'dd' })
    within(live).getByText('€17,000', { selector: 'dd' })
    within(live).getByText('€23,000', { selector: 'dd' })

    await user.click(within(live).getByRole('button', { name: 'Finish now, keep the best plan so far' }))
    expect(calls.some((c) => c.path === '/jobs/j1/stop')).toBe(true)

    kept.batch = { ...kept.batch, running_job: null }
    kept.plans = [plan]
    act(() => connection(0).send({ type: 'result', plan_id: 'p1', stopped: 'user' }))
    await screen.findByRole('heading', { name: /This plan loses €13,168/ })
    expect(screen.queryByRole('region', { name: 'Searching for a plan' })).toBeNull()
    expect(parseRoute(location.hash)).toMatchObject({ query: { plan: 'p1' } })
  })

  it('tells why a search failed and lets people try again', async () => {
    const { kept } = await open([], { running_job: 'j1' })
    kept.batch = { ...kept.batch, running_job: null }
    act(() => connection(0).send({ type: 'error', code: 'something_odd', message: 'No strip fits any coil.' }))
    await screen.findByText('No strip fits any coil.')
    expect(screen.getByRole('button', { name: 'Find a plan' }).hasAttribute('disabled')).toBe(false)
    expect(FakeSource.all).toHaveLength(1)
  })
})

describe('a plan', () => {
  it('keeps total cost next to the metal loss and identifies the percentage basis', async () => {
    await open([plan])
    const basis = await screen.findByText('Percentages of planned metal value')
    const panel = basis.closest('section')
    const amount = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(plan.totals.total_cost)
    expect(panel?.textContent).toContain('All costs €' + amount)
    expect(panel?.textContent).toContain('Metal loss')
  })

  it('leads with the loss, the floor and what is still open', async () => {
    await open([plan])
    await screen.findByRole('heading', { name: 'This plan loses €13,168, 2.57% of the metal value' })
    const figures = [...document.querySelectorAll('dl')].find((list) => list.textContent?.includes('Proven floor'))
    expect([...(figures?.children ?? [])].map((figure) => [...figure.children].map((part) => part.textContent))).toEqual([
      ['Metal loss', '€13,168', '2.57%'],
      ['Proven floor', '€9,949', '1.94%, no plan under these rules can lose less'],
      ['At most still on the table', '€3,219', '0.63%'],
    ])
    screen.getByText('Checked by the independent checker')
  })

  /** The four figures at the top: name, amount and what is written below it. */
  const keyFigures = () => [...document.querySelectorAll('.keyFigures > div')].map((figure) => [...figure.childNodes].map((part) => part.textContent?.trim()).filter(Boolean))

  it('says outside the fold what the percentage is a share of, what it weighs and how much is left to save', async () => {
    const totals = { ...plan.totals, breakdown: { ...plan.totals.breakdown, shortage: 0 }, trim_kg: 2420, head_tail_kg: 1968, consumed_kg: 138_032 }
    await open([{ ...plan, totals }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    const [all, metal, rate, floor] = keyFigures()
    expect(all).toEqual(['All costs', `€${Math.round(plan.totals.total_cost).toLocaleString('en-US')}`])
    expect(metal?.join(' ').replace(/\s/g, ' ')).toBe('Metal loss €13,168 Scrap 2,420 kg, head and tail 1,968 kg (costed separately): 3.1% by weight')
    expect(rate).toEqual(['Loss rate', '2.57%', 'of the metal value, without head and tail'])
    expect(floor).toEqual(['Proven floor', '€9,949', 'at most €3,219 left to save'])
    expect(document.querySelector('.keyFigures')?.closest('details')).toBeNull()
  })

  it('names the charge for short orders right under the loss that contains it', async () => {
    await open([plan])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(plan.totals.breakdown.shortage).toBeGreaterThan(0)
    expect(keyFigures()[1]?.slice(0, 3)).toEqual(['Metal loss', '€13,168', `with €${plan.totals.breakdown.shortage.toFixed(2)} of assumed charge for short orders`])
  })

  it.each([
    ['nothing is left to save', { metal_floor: plan.totals.metal_cost }, {}, ['Proven floor', '€13,168', 'nothing left to save']],
    ['no floor is known', { metal_floor: undefined }, {}, ['Proven floor', '–', 'No floor proven yet']],
    ['the plan breaks rules', {}, { feasible: false, verified: null }, ['Proven floor', '€9,949', 'for plans that keep all rules']],
  ])('promises no saving when %s', async (_, change, more, expected) => {
    await open([{ ...plan, ...more, totals: { ...plan.totals, ...change } }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(keyFigures()[3]).toEqual(expected)
  })

  it('gives no share by weight for old plans, which did not weigh head and tail', async () => {
    await open([{ ...plan, totals: { ...plan.totals, trim_kg: 2420, head_tail_kg: undefined } }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(keyFigures()[1]?.at(-1)?.replace(/\s/g, ' ')).toBe('Scrap 2,420 kg, without head and tail')
  })

  it.each([
    ['locked coils', {}, /^2 coils were locked/],
    ['a search the system cut short', { stopped: 'broken' as const }, /^Ended early: the system stopped a part of the search/],
    ['a change by hand', { kind: 'edited' as const }, 'Changed by hand'],
  ])('says outside the fold that the figures come from %s', async (_, change, text) => {
    const totals = { ...plan.totals, breakdown: { ...plan.totals.breakdown, head_tail: 100 } }
    await open([{ ...plan, totals, id: 'p-own', ...change }], {
      more: { 'GET /plans/p-own/certificate.json': () => ({ coils: [{ locked: true }, { locked: true }, {}] }) },
    })
    const fold = (await screen.findByText('Calculation and checks')).closest('details')
    expect(fold?.open).toBe(false)
    expect(fold?.contains(await screen.findByText(text))).toBe(false)
  })

  it('warns loudly when the checker rejects it', async () => {
    await open([{ ...plan, verified: false }])
    await screen.findByText('The independent checker rejects this plan. Do not use it.')
    expect(screen.queryByText('Checked by the independent checker')).toBeNull()
  })

  it('does not claim a check that did not happen', async () => {
    await open([{ ...plan, verified: null }])
    await screen.findByText(/could not run, so this plan is unchecked/)
    expect(screen.queryByText('Checked by the independent checker')).toBeNull()
  })

  it('takes nothing a rejected plan says for granted', async () => {
    const { id, calls, user } = await open([{ ...plan, verified: false, stopped: 'proven' }], {
      more: { [`POST /batches/b${count + 1}/solve`]: () => answer(202, { job: 'j3' }) },
    })
    await screen.findByRole('heading', { name: 'Stated, but not confirmed: a loss of €13,168, 2.57% of the metal value' })
    expect(document.body.textContent).not.toMatch(/No plan under these rules|on the table|Proven best|proven floor/)
    // nobody should cut from it, but whoever looks after the error needs the certificate
    expect(screen.queryByRole('link', { name: /PDF|Excel|CSV/ })).toBeNull()
    screen.getByText('There are no tickets and tables for this plan, because the independent checker rejects it.')
    screen.getByRole('link', { name: 'JSON' })

    await user.click(screen.getByRole('button', { name: 'Plan again' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Find a plan' }))
    await waitFor(() => expect(bodyOf(calls, `/batches/${id}/solve`)).toMatchObject({ start_plan: null }))
  })

  it.each([[true, 1], [false, 0]])('promises a result that is no worse only from a plan that keeps the rules (%s)', async (feasible, lines) => {
    const { id, calls, user } = await open([{ ...plan, feasible, verified: feasible || null }], {
      more: { [`POST /batches/b${count + 1}/solve`]: () => answer(202, { job: 'j4' }) },
    })
    await user.click(await screen.findByRole('button', { name: 'Plan again' }))
    const dialog = within(screen.getByRole('dialog'))
    expect(dialog.queryAllByText(/“Plan 1”/)).toHaveLength(lines)
    await user.click(dialog.getByRole('button', { name: 'Find a plan' }))
    await waitFor(() => expect(bodyOf(calls, `/batches/${id}/solve`)).toMatchObject({ start_plan: 'p1' })) // either way it starts there
  })

  it('opens the newest plan that was not rejected, unless somebody asks for the other', async () => {
    const refused = { ...plan, id: 'p9', name: 'Plan 9', verified: false }
    const { user } = await open([refused, plan])
    await screen.findByRole('heading', { name: 'Plan 1' })
    const table = screen.getByRole('table', { name: 'Plan versions' })
    within(table).getByText('Rejected by the checker')
    await user.click(within(table).getByText('Plan 9'))
    await screen.findByText('The independent checker rejects this plan. Do not use it.')
  })

  it('opens the newest plan that keeps the rules, and gives no figures for the one that does not', async () => {
    const broken = { ...plan, id: 'p9', name: 'By hand', kind: 'edited' as const, feasible: false, verified: null, totals: { ...plan.totals, metal_cost: 100, metal_pct: 0.02, total_cost: 900 } }
    const { user } = await open([broken, plan])
    await screen.findByRole('heading', { name: 'Plan 1' })
    const table = screen.getByRole('table', { name: 'Plan versions' })
    const row = within(table).getByText('By hand').closest('tr') as HTMLElement
    within(row).getByText('Breaks rules')
    expect(row.textContent).not.toMatch(/€|%/)
    await user.click(within(table).getByText('By hand'))
    await screen.findByRole('heading', { name: 'By hand' })
  })

  it('keeps the menu of a version in view on a phone', async () => {
    const narrow = vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(330)
    await open([plan])
    const table = await screen.findByRole('table', { name: 'Plan versions' })
    narrow.mockRestore()
    expect(within(table).queryByRole('columnheader', { name: 'Orders short' })).toBeNull()
    expect(within(table).queryByRole('columnheader', { name: 'All costs' })).toBeNull()
    const name = within(table).getByText('Plan 1').closest('td')?.textContent
    expect(name).toContain('Orders short: 1')
    expect(name).toContain(`All costs: €${Math.round(plan.totals.total_cost).toLocaleString('en-US')}`)
  })

  it('marks unchecked plans in the list and points to the certificate, which checks itself', async () => {
    await open([{ ...plan, verified: null }])
    await screen.findByText(/Its certificate checks itself on your computer/)
    within(screen.getByRole('table', { name: 'Plan versions' })).getByText('Not checked')
    screen.getByRole('link', { name: /A4/ })
  })

  it('warns about the tickets and the certificate of a plan that breaks rules', async () => {
    await open([{ ...plan, feasible: false, verified: null }])
    await screen.findByText(/Look at the marks in the list of runs before anybody cuts from these tickets/)
    screen.getByText('Not valid for this plan. The page shows what does not hold.')
    screen.getByRole('link', { name: /A4/ })
  })

  it('shows no loss for a plan whose strips are wider than their coil', async () => {
    const runs = plan.view.runs.map((r, i) => (i === 0 ? { ...r, pieces: r.pieces.map((p) => (p.kind === 'edge' ? { ...p, width_mm: -200 } : p)) } : r))
    await open([{ ...plan, feasible: false, verified: null, view: { ...plan.view, runs, problems: [{ code: 'R3', where: 'run 1', message: 'strips are too wide for the coil by 400000000 nm' }] } }])
    const heading = await screen.findByRole('heading', { name: /The loss of this plan cannot be calculated/ })
    const top = heading.closest('section') as HTMLElement
    within(top).getByText('This plan breaks 1 rule')
    expect(top.textContent).not.toMatch(/€|%/)
    expect(within(top).queryByRole('img')).toBeNull()
    const costs = screen.getByRole('heading', { name: 'Cost breakdown' }).closest('section') as HTMLElement
    expect(within(costs).getByRole('row', { name: /^Metal loss/ }).textContent).toBe('Metal loss–')
    expect(within(costs).getByRole('row', { name: /^All costs/ }).textContent).toBe('All costs–')
  })

  it('has no percentage, floor or gauge for a plan without metal', async () => {
    const nothing = { ...plan.totals, metal_value: 0, metal_pct: null, metal_floor_pct: null, metal_cost: 5000, orders_short: 2, short_kg: 1500, breakdown: { ...plan.totals.breakdown, shortage: 5000 } }
    await open([{ ...plan, totals: nothing, verified: null }])
    const heading = await screen.findByRole('heading', { name: 'This plan uses no metal' })
    screen.getByText(/€5,000 is charged for 2 orders that together lack 1,500.kg/)
    const panel = heading.closest('section') as HTMLElement
    expect(within(panel).queryByRole('img')).toBeNull()
    expect(panel.textContent).not.toMatch(/%|No plan under these rules/)
    const row = within(screen.getByRole('table', { name: 'Plan versions' })).getByText('Plan 1').closest('tr')
    expect(row?.textContent).toMatch(/€5,000–/)
    expect(document.body.textContent).not.toMatch(/unchecked|not checked/i) // there is nothing to check
  })

  it('names head and tail scrap apart from the metal loss', async () => {
    const { breakdown } = plan.totals
    const totals = { ...plan.totals, head_tail_kg: 5100, breakdown: { ...breakdown, head_tail: 4000, handling: breakdown.handling - 4000 } }
    await open([{ ...plan, totals }])
    await screen.findByText(/Head and tail scrap comes on top: €4,000 for 5,100.kg/)
    screen.getByRole('heading', { name: /This plan loses €13,168/ })
    const names = screen.getAllByRole('rowheader').map((cell) => cell.textContent)
    const row = screen.getByRole('rowheader', { name: 'Head and tail scrap' }).closest('tr')
    expect(row?.textContent).toMatch(/5,100.kg€4,000/)
    expect(names.findIndex((x) => x?.startsWith('Metal loss'))).toBeLessThan(names.indexOf('Head and tail scrap'))
  })

  it('leaves head and tail out for old plans, which count them as handling', async () => {
    await open([plan])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(screen.queryByRole('rowheader', { name: 'Head and tail scrap' })).toBeNull()
    expect(screen.queryByText(/Head and tail scrap comes on top/)).toBeNull()
  })

  it('says when the data has changed since', async () => {
    await open([{ ...plan, stale: true }])
    await screen.findByText('The data has changed since this plan was made')
  })

  it('speaks Vietnamese', async () => {
    await open([plan], { lang: 'vi' })
    await screen.findByRole('heading', { name: /13\.168/ })
    expect(screen.queryByText(/table|loses|floor/)).toBeNull()
  })
})

describe('changing a plan', () => {
  const card = () => screen.getAllByRole('button', { name: new RegExp(run.coil) })[0] as HTMLElement

  it('prices each change, names the broken rule and saves a version of its own', async () => {
    const mine = { ...plan, id: 'p2', name: 'Mine', kind: 'edited' as const, feasible: false, verified: null }
    const { id, kept, calls, user } = await open([plan], { more: {
      [`POST /batches/b${count + 1}/plans`]: ({ body }: Call) => {
        kept.plans = [{ ...mine, name: (body as { name: string }).name }, plan]
        return answer(201, kept.plans[0])
      },
      'GET /plans/p2': () => mine,
    } })
    await screen.findByRole('heading', { name: /This plan loses/ })
    await user.click(card())
    await user.click(await screen.findByRole('button', { name: `One strip more for order ${strip.order}` }))

    const bar = screen.getByRole('region', { name: 'Changes not saved yet' })
    await user.click(await within(bar).findByRole('button', { name: /1 broken rule/ }))
    within(bar).getByText(/12.mm too wide for the coil/)

    await user.click(within(bar).getByRole('button', { name: 'Save as a new version' }))
    const dialog = screen.getByRole('dialog')
    within(dialog).getByText(/This plan breaks rules. It can be saved/)
    const name = within(dialog).getByRole('textbox')
    await user.clear(name)
    await user.type(name, 'Mine')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))

    await screen.findByRole('heading', { name: 'Mine' })
    const sent = bodyOf(calls, `/batches/${id}/plans`) as { runs: RunRow[]; name: string; floor_from: string }
    expect(sent).toMatchObject({ name: 'Mine', floor_from: 'p1' })
    expect(sent.runs[0]?.strips[0]).toEqual({ order: strip.order, count: strip.count + 1 })
    expect(sent.runs.slice(1)).toEqual(plan.runs.slice(1))
    expect(screen.queryByRole('region', { name: 'Changes not saved yet' })).toBeNull()
    screen.getByText(/This plan breaks/)
  })

  it('leaves every order its colour while the plan is being changed', async () => {
    const ids = demo.plan.orders.map((o) => o.id)
    // an answer with other orders side by side, which would share out the colours differently
    const runs = demo.plan.runs.map((r, n) => {
      const other = new Map(r.strips.map((s, i) => [s.order, ids[(n * 7 + i) % ids.length] as string]))
      return {
        ...r,
        strips: r.strips.map((s) => ({ ...s, order: other.get(s.order) as string })),
        pieces: r.pieces.map((p) => (p.order ? { ...p, order: other.get(p.order) as string } : p)),
      }
    })
    const { user } = await open([plan], { issues: [], more: {
      [`POST /batches/b${count + 1}/check`]: () => ({ feasible: true, view: { ...demo.plan, runs }, run_problems: [], issues: [] }),
    } })
    await screen.findByRole('heading', { name: /This plan loses/ })
    const colors = () => [...screen.getByRole('complementary', { name: 'Orders' }).querySelectorAll<HTMLElement>('tbody tr')]
      .map((row) => [row.textContent, row.querySelector<HTMLElement>('[style*=background]')?.style.background])
      .map(([text, color]) => `${text?.slice(0, 7)} ${color}`)
    const before = colors()
    expect(new Set(before.map((c) => c.slice(8))).size).toBeGreaterThan(5)

    await user.click(card())
    await user.click(await screen.findByRole('button', { name: `One strip more for order ${strip.order}` }))
    await within(screen.getByRole('region', { name: 'Changes not saved yet' })).findByText('Keeps all rules')
    await user.click(card())
    await waitFor(() => expect(colors()).toHaveLength(before.length))
    expect(colors()).toEqual(before)
  })

  it('plans the rest around locked coils, all runs of them', async () => {
    const { id, calls, user } = await open([plan], { more: { [`POST /batches/b${count + 1}/solve`]: () => answer(202, { job: 'j2' }) } })
    await screen.findByRole('heading', { name: /This plan loses/ })
    await user.click(screen.getAllByRole('button', { name: /^Lock this coil/ })[0] as HTMLElement)
    await user.click(screen.getAllByRole('button', { name: 'Re-plan the rest' })[0] as HTMLElement)
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Re-plan the rest' }))
    await waitFor(() => expect(FakeSource.all).toHaveLength(1))
    expect(bodyOf(calls, `/batches/${id}/solve`)).toMatchObject({
      locked: plan.runs.filter((r) => r.coil === run.coil),
      start_plan: 'p1',
    })
  })

  it('forbids an order on a coil, and takes it back', async () => {
    const { kept, user } = await open([plan])
    await screen.findByRole('heading', { name: /This plan loses/ })
    await user.click(card())
    await user.click(await screen.findByRole('button', { name: `More actions for ${strip.order}` }))
    await user.click(screen.getByRole('menuitem', { name: `Never cut order ${strip.order} from coil ${run.coil}` }))
    // at the top of the page, and as a message where the user is looking
    await waitFor(() => expect(screen.getAllByText(`Order ${strip.order} will not be cut from coil ${run.coil} any more`)).toHaveLength(2))
    expect(kept.batch.constraints.forbidden).toEqual([{ coil: run.coil, order: strip.order }])
    await user.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(kept.batch.constraints.forbidden).toEqual([]))
  })

  it('shows the runs of an order that is chosen in the list', async () => {
    const { user } = await open([plan])
    await screen.findByRole('heading', { name: /This plan loses/ })
    const table = screen.getByRole('table', { name: 'Orders' })
    await user.type(screen.getByRole('searchbox', { name: 'Find an order' }), strip.order)
    await user.click(within(table).getAllByText(strip.order)[0] as HTMLElement)
    const cutting = plan.runs.filter((r) => r.strips.some((s) => s.order === strip.order)).length
    await waitFor(() => expect(document.querySelectorAll('[data-picked]')).toHaveLength(cutting))
  })
})

describe('the orders of a plan', () => {
  const lost: PlanIssue = {
    level: 'error', scope: 'order', id: 'SO-9000', code: 'order_no_grade', params: { grade: 'DX51D' }, message: 'no coil of this grade',
    order: { ...(demoOrders[0] as OrderRow), id: 'SO-9000', customer: 'Thép Đông Á', grade: 'DX51D', width_mm: 140, weight_kg: 4000 },
  }
  const card = () => screen.getAllByRole('button', { name: new RegExp(run.coil) })[0] as HTMLElement
  const buttons = () => [...document.querySelectorAll('.orderFilters button')].map((b) => b.textContent)
  const counts = () => buttons().map((text) => Number(/\d+$/.exec(text ?? '')?.[0]))
  const adds = () => {
    const [all, ...groups] = counts()
    return all === groups.reduce((sum, n) => sum + n, 0)
  }

  it('lists what no coil can serve, finds it and says why', async () => {
    const { user } = await open([{ ...plan, issues: [lost] }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    const table = screen.getByRole('table', { name: 'Orders' })
    expect(counts()[0]).toBe(plan.view.orders.length + 1)
    expect(adds()).toBe(true)

    await user.type(screen.getByRole('searchbox', { name: 'Find an order' }), 'dong a')
    expect(adds()).toBe(true)
    const row = within(table).getByText('SO-9000').closest('tr') as HTMLElement
    expect(within(table).getAllByRole('row')).toHaveLength(2) // the heading and this one
    within(row).getByText('No usable coil')
    expect(row.textContent).toContain('1404,0000')

    await user.click(screen.getByRole('button', { name: 'Review 1' }))
    await user.click(within(table).getByText('SO-9000'))
    const panel = screen.getByRole('complementary', { name: 'Orders' })
    within(panel).getByText(/4,000.kg ordered, not in the plan/)
    expect(within(panel).getAllByText(/DX51D/).length).toBeGreaterThan(1) // the reason: beside the order, and in the fold
  })

  it('asks nobody to deal with a width for stock that no coil can serve, and does not call it ordered', async () => {
    const stock: PlanIssue = { ...lost, id: 'STOCK-LA', order: { ...(lost.order as OrderRow), id: 'STOCK-LA', customer: '', kind: 'stock' } }
    const orders = plan.view.orders.map((o) => ({ ...o, state: 'ok' as const }))
    const { user } = await open([{ ...plan, issues: [stock], view: { ...plan.view, orders } }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(buttons()).toEqual([`All ${orders.length + 1}`, 'Review 0', `OK ${orders.length}`, 'For stock 1'])
    const table = screen.getByRole('table', { name: 'Orders' })
    expect(within(table).getAllByRole('row').at(-1)?.textContent).toMatch(/^STOCK-LA.*No usable coil$/)
    await user.click(within(table).getByText('STOCK-LA'))
    const panel = screen.getByRole('complementary', { name: 'Orders' })
    within(panel).getByText(/^For stock, at most 4,000.kg, not in the plan$/)
    expect(panel.textContent).not.toMatch(/4,000.kg ordered/)
  })

  // beside the runs at 1280 to 1920 pixels, with and without a scrollbar on the page, and wider
  it.each([402, 430, 435, 451, 460, 484, 485, 572, 578, 644, 645, 700])('fits all columns into a panel of %s pixels, with a scrollbar of their own', async (width) => {
    const wide = vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(width)
    await open([plan])
    const table = await screen.findByRole('table', { name: 'Orders' })
    wide.mockRestore()
    expect(Number.parseFloat(table.style.minWidth)).toBeLessThanOrEqual(width - 17)
    expect(within(table).queryAllByRole('columnheader', { name: 'Customer' })).toHaveLength(width < 645 ? 0 : 1)
  })

  it('lists what no coil can serve today while the plan is changed, as its price is of today too', async () => {
    const { order, ...issue } = lost
    const { user } = await open([plan], { issues: [issue], orders: [...demoOrders, order as OrderRow] })
    await screen.findByRole('heading', { name: /This plan loses/ })
    const orders = screen.getByRole('complementary', { name: 'Orders' })
    expect(within(orders).queryByText('SO-9000')).toBeNull() // the plan was made before this order was there
    await user.click(card())
    await user.click(await screen.findByRole('button', { name: `One strip more for order ${strip.order}` }))
    await screen.findByRole('region', { name: 'Changes not saved yet' })
    await user.click(card())
    await waitFor(() => expect(within(orders).getAllByText('SO-9000').length).toBeGreaterThan(0))
    expect(counts()[0]).toBe(plan.view.orders.length + 1)
    expect(adds()).toBe(true)
  })

  it('has a long order number in full, on two lines or behind the pointer', async () => {
    const long = 'PO-2026/12/0045-GIA-CONG-THEP-DONG-A-LAN-2'
    const [first] = plan.view.orders
    const orders = Array.from({ length: 130 }, (_, i) => ({ ...(first as ViewOrder), id: i === 0 ? long : `SO-${i}` }))
    await open([{ ...plan, view: { ...plan.view, orders } }])
    const id = within(await screen.findByRole('table', { name: 'Orders' })).getByText(long)
    expect(id.closest('[title]')?.getAttribute('title')).toBe(long)
    expect(id.closest('[title]')?.className).toMatch(/twoLines/)
  })

  it('has every order in one group only, and for stock only when something is cut for stock', async () => {
    const orders = plan.view.orders.map((o, i) => ({ ...o, state: (['none', 'short', 'over', 'stock'] as const)[i] ?? ('ok' as const) }))
    const problems = [{ code: 'R8' as const, where: `order ${orders[2]?.id}`, message: '512000 g above the maximum' }]
    const { user } = await open([{ ...plan, feasible: false, verified: null, issues: [lost], view: { ...plan.view, orders, problems } }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(buttons()).toEqual([`All ${orders.length + 1}`, 'Review 4', `OK ${orders.length - 4}`, 'For stock 1'])
    expect(adds()).toBe(true)
    await user.click(screen.getByRole('button', { name: 'For stock 1' }))
    within(screen.getByRole('table', { name: 'Orders' })).getByText(orders[3]?.id ?? '')
  })

  it('has no button for stock where nothing is cut for stock', async () => {
    const orders = plan.view.orders.map((o) => ({ ...o, state: 'ok' as const }))
    await open([{ ...plan, view: { ...plan.view, orders } }])
    await screen.findByRole('heading', { name: /This plan loses/ })
    expect(buttons()).toEqual([`All ${orders.length}`, 'Review 0', `OK ${orders.length}`])
  })
})

describe('plan versions', () => {
  it('moves keyboard focus to the version history from the shortcut', async () => {
    const { user } = await open([plan])
    const shortcut = await screen.findByRole('button', { name: 'Plan versions' })
    await user.click(shortcut)
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Plan versions' }))
  })

  it('are renamed and deleted', async () => {
    const other = { ...plan, id: 'p0', name: 'Old plan', stale: true }
    const { kept, calls, user } = await open([plan, other], { more: {
      'PATCH /plans/p0': ({ body }: Call) => {
        kept.plans = [plan, { ...other, name: (body as { name: string }).name }]
        return kept.plans[1]
      },
      'DELETE /plans/p0': () => {
        kept.plans = [plan]
        return {}
      },
    } })
    const table = await screen.findByRole('table', { name: 'Plan versions' })
    within(table).getByText('Data changed since')

    await user.click(within(table).getByRole('button', { name: 'More actions for Old plan' }))
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
    const name = within(screen.getByRole('dialog')).getByRole('textbox')
    await user.clear(name)
    await user.type(name, 'Monday{Enter}')
    await within(table).findByText('Monday')

    await user.click(within(table).getByRole('button', { name: 'More actions for Monday' }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(within(table).queryByText('Monday')).toBeNull())
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/plans/p0')).toBe(true)
  })
})
