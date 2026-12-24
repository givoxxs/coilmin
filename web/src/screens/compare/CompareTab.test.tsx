import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useSyncExternalStore } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { Batch, BatchPatch, Check, Inspection, OrderRow, Plan, Problem, ReadError, RunProblem, RunRow, View } from '../../api/types'
import { BatchStore } from '../../app/batchStore'
import { SessionContext } from '../../app/session'
import { demo } from '../../fixtures/demo'
import { show } from '../../testing/render'
import { type Call, fakeServer, refuse, session } from '../../testing/server'
import { demoBatch, demoOrders, handRuns, somePlan, summaryOf } from '../plan/testData'
import { CompareTab } from './CompareTab'

const plan = somePlan()
let count = 0

async function open(plans: Plan[], { problems = [], run_problems = [], oldFits = true, hand = demo.hand, slow, ...change }: Partial<Omit<Batch, 'plans'>> & {
  problems?: Problem[]
  run_problems?: RunProblem[]
  oldFits?: boolean
  hand?: View
  slow?: () => Promise<unknown> // what it answers takes the place of the usual answer
} = {}) {
  const id = `c${++count}`
  const kept = { batch: demoBatch({ id, actual: handRuns, plans: plans.map(summaryOf), ...change }) }
  const { metal_floor, metal_floor_pct, total_floor } = demo.plan.totals
  const calls = fakeServer({
    [`GET /batches/${id}`]: () => kept.batch,
    [`PATCH /batches/${id}`]: async ({ body }: Call) => {
      const instead = await slow?.()
      if (instead) return instead
      const { rev, ...patch } = body as BatchPatch & { rev: number }
      kept.batch = { ...kept.batch, ...patch, rev: rev + 1 }
      return kept.batch
    },
    [`POST /batches/${id}/check`]: ({ body }: Call): Check => {
      const { runs, floor_from } = body as { runs: RunRow[]; floor_from: string | null }
      const mine = JSON.stringify(runs) === JSON.stringify(plan.runs)
      const view = mine ? demo.plan : { ...hand, problems }
      const floors = floor_from ? { metal_floor, metal_floor_pct, total_floor } : { metal_floor: undefined }
      return { feasible: mine ? oldFits : problems.length === 0, view: { ...view, totals: { ...view.totals, ...floors } }, run_problems: mine ? [] : run_problems, issues: [] }
    },
    ...Object.fromEntries(plans.map((p) => [`GET /plans/${p.id}`, () => p])),
  })
  const store = new BatchStore(id)
  await store.load()
  function Tab() {
    const { batch, saving } = useSyncExternalStore(store.subscribe, store.getState)
    return batch && <CompareTab batch={batch} save={store.save} saving={saving} reload={store.load} query={{}} />
  }
  const page = () => show(<SessionContext value={session}><Tab /></SessionContext>)
  let shown = page()
  const again = () => {
    shown.unmount()
    shown = page()
  }
  return { id, kept, calls, store, again, user: userEvent.setup() }
}

beforeEach(() => sessionStorage.clear())

/** Metal alone, as the large figures say it: without the assumed charge for short orders. */
const steel = ({ totals }: View) => Math.round(totals.metal_cost - totals.breakdown.shortage)
const lost = steel(demo.hand)
const money = (value: number) => `€${Math.round(value).toLocaleString('en-US')}`
const lacking = (view: View, short_kg: number, shortage = view.totals.breakdown.shortage): View => {
  const { totals } = view
  const metal_cost = totals.metal_cost - totals.breakdown.shortage + shortage
  return { ...view, totals: { ...totals, short_kg, metal_cost, breakdown: { ...totals.breakdown, shortage } } }
}
const warnings = () => screen.getAllByRole('status').filter((notice) => /cannot be compared|got nothing/.test(notice.textContent ?? ''))

describe('CompareTab', () => {
  it('asks for the plan that was run', async () => {
    await open([plan], { actual: [] })
    screen.getByText('Which plan did you run?')
    screen.getByRole('button', { name: 'Import the plan that was run' })
    expect(screen.getByRole('link', { name: 'Excel template' }).getAttribute('href')).toContain('actual')
  })

  it('states the avoidable part in money and percent against plan and floor', async () => {
    await open([plan])
    await screen.findByRole('heading', { name: new RegExp(`What was run lost ${money(lost)} of metal`.replace('$', '\\$')) })
    const best = steel(demo.plan)
    const verdict = screen.getByText(/was avoidable under the rules/)
    expect(verdict.textContent).toContain(`${money(best)} of metal for the same orders`)
    expect(verdict.textContent).toContain(`So ${money(lost - best)} of metal was avoidable`)
    expect(verdict.textContent).toContain(`${Math.round(((lost - best) / lost) * 100)}% of the loss`)
    expect(verdict.closest('section')?.textContent).toContain('No plan that delivers as well as the Coilmin plan can lose less than €9,770')
    expect(verdict.textContent).toMatch(/so at most €[\d,]+ was avoidable/)
    const row = screen.getByRole('rowheader', { name: 'Metal loss' }).closest('tr')
    expect(row?.lastElementChild?.textContent).toBe(`+${money(lost - best)}`)
    expect(screen.queryByText('This is invented data')).toBeNull()
  })

  it('says the assumed charge for short orders beside the figures, never in them', async () => {
    await open([plan])
    const heading = await screen.findByRole('heading', { name: /What was run lost/ })
    const [ran, best] = [demo.hand, demo.plan].map((view) => view.totals.breakdown.shortage)
    const line = within(heading.closest('section') as HTMLElement).getByText(/^Not included is the assumed charge for short orders/)
    expect(line.textContent).toContain(`${money(ran ?? 0)} in what was run`)
    expect(best).toBeLessThan(ran ?? 0)
    expect(line.textContent).not.toContain('leaves more weight short')
    expect(heading.closest('section')?.textContent).not.toContain(money(demo.hand.totals.metal_cost))
    // in the table it stands below the metal, and only the last line has it in its sum
    const names = screen.getAllByRole('rowheader').map((cell) => cell.textContent)
    expect(names.indexOf('Short orders (assumed charge)')).toBeGreaterThan(names.indexOf('Metal loss'))
    expect(names).toContain('All costs with the assumed charge')
  })

  it.each([
    ['says that the plan delivers less, however little is charged for it', 800, -5000, true],
    ['does not say so when only the charge is higher', -1000, 5000, false],
  ])('%s', async (_, kg, charge, said) => {
    const { short_kg, breakdown } = demo.hand.totals
    await open([{ ...plan, view: lacking(demo.plan, short_kg + kg, breakdown.shortage + charge) }])
    const line = await screen.findByText(/^Not included is the assumed charge for short orders/)
    expect(line.textContent?.includes('The Coilmin plan leaves more weight short')).toBe(said)
  })

  /** Nothing on the page may call one side the better one, or speak of what could have been saved. */
  const noVerdict = () => {
    expect(document.body.textContent).not.toMatch(/avoidable|does not beat|Difference in metal|floor of|No plan that delivers|could have saved|% (less|more)|use the actual metal value/)
    expect(screen.queryByRole('img', { name: /Proven floor/ })).toBeNull()
    expect(screen.queryByRole('textbox', { name: /working days per year/ })).toBeNull()
    expect(document.querySelector('svg[preserveAspectRatio=none]')).toBeNull() // the bars beside each other
  }

  it.each([
    ['what was run only did a part of the orders', demo.hand.totals.short_kg + 100_000, 500, /Check that what was run is complete/],
    ['the plan leaves much more short', demo.hand.totals.short_kg, demo.plan.totals.short_kg + 40_000, /Compare with a plan that delivers more/],
    ['the plan looks better and leaves a little more short', demo.hand.totals.short_kg, demo.hand.totals.short_kg + 3000, /Compare with a plan that delivers more/],
  ])('gives no verdict, on screen or on paper, when %s', async (_, ran, best, advice) => {
    await open([{ ...plan, view: lacking(demo.plan, best) }], { hand: lacking(demo.hand, ran) })
    const title = await screen.findByText('The two losses cannot be compared')
    const kg = (value: number) => Math.round(value).toLocaleString('en-US')
    const weights = `lacks ${kg(ran)} kg of the least it should deliver, the Coilmin plan ${kg(best)} kg`
    const check = () => {
      expect(screen.getByText(title.textContent ?? '').closest('[role=status]')?.textContent?.replace(/\s/g, ' ')).toContain(weights)
      expect(warnings()).toHaveLength(1)
      screen.getByText(advice)
      noVerdict()
    }
    check()
    screen.getByText(/There is no estimate for a year, because the two sides did not cut the same work/)
    // each loss is a share of the metal of its own side: the metal of the smaller one would make the other look bad
    const { metal_value } = demo.plan.totals
    const share = `${((100 * steel(demo.plan)) / metal_value).toFixed(2)}%`
    expect(screen.getByText('Metal lost in the Coilmin plan').closest('div')?.textContent).toContain(share)
    act(() => void dispatchEvent(new Event('beforeprint')))
    check()
    act(() => void dispatchEvent(new Event('afterprint')))
  })

  it('promises nothing more from a new plan when an old one did other work', async () => {
    await open([{ ...plan, stale: true }], { hand: lacking(demo.hand, 100_000) })
    await screen.findByText('Its runs were calculated again with the data of today. Plan again, then compare.')
    noVerdict()
  })

  it('never calls the plan the best one', async () => {
    await open([plan])
    await screen.findByRole('heading', { name: 'What was run against the Coilmin plan' })
    expect(document.body.textContent).not.toMatch(/best plan/i)
  })

  it('says when nobody has checked the plan, and does not offer one that was rejected', async () => {
    const refused = { ...plan, id: 'p9', name: 'Plan 9', verified: false, totals: { ...plan.totals, total_cost: 1 } }
    await open([refused, { ...plan, verified: null }])
    await screen.findByText('The independent checker has not checked “Plan 1”')
    expect(screen.queryByText(/Plan 9/)).toBeNull()
    expect(screen.queryByRole('combobox', { name: 'Compare with' })).toBeNull()
  })

  it('has nothing to compare when no run could be counted', async () => {
    const totals = { ...demo.hand.totals, metal_value: 0, metal_pct: null, metal_floor_pct: null }
    await open([plan], {
      hand: { ...demo.hand, runs: [], totals },
      run_problems: [{ run: 0, code: 'run_unknown_coil', message: 'Run 1: unknown coil C9', params: { coil: 'C9' } }],
    })
    const heading = await screen.findByRole('heading', { name: 'None of the runs could be counted, so there is no loss to compare' })
    expect(within(heading.closest('section') as HTMLElement).queryByRole('img')).toBeNull()
    expect(document.body.textContent).not.toMatch(/avoidable|%/)
    expect(screen.queryByText('Where the difference comes from')).toBeNull()
    expect(screen.queryByText('What could this be in a year?')).toBeNull()
  })

  it('marks invented data', async () => {
    await open([plan], { sample: true })
    await screen.findByText('This is invented data')
  })

  it('says that it is not like for like when what was run breaks rules', async () => {
    await open([plan], { problems: [{ code: 'R8', where: 'order SO-7300', message: '512000 g above the maximum' }] })
    await screen.findByText('What was run breaks the rules in 1 place, so this is not like for like')
    screen.getByText(/The order gets 512.kg more than allowed/)
  })

  it('does not trust figures of strips that cannot be cut', async () => {
    const [first, ...others] = demo.hand.runs
    if (!first) throw new Error('the demo has runs')
    const pieces = first.pieces.map((p) => (p.kind === 'edge' ? { ...p, width_mm: -305.5 } : p))
    await open([plan], { hand: { ...demo.hand, runs: [{ ...first, pieces }, ...others] } })
    await screen.findByText('What was run contains 1 run that cannot be cut')
    screen.getByText(new RegExp(`Coil ${first.coil}: the strips are wider than the coil`))
    expect(document.body.textContent).not.toContain(money(lost)) // neither at the top nor in the table
    screen.getByRole('heading', { name: 'The loss of what was run cannot be calculated' })
    const costs = screen.getByRole('table')
    expect(within(costs).getByRole('row', { name: /^Metal loss/ }).textContent).toMatch(/^Metal loss–€[\d,]+–$/)
    expect(screen.queryByRole('textbox', { name: /working days per year/ })).toBeNull()
  })

  it('still counts a run that had less edge trim than the line should have', async () => {
    await open([plan], { problems: [{ code: 'R3', where: 'run 1, coil C26248', message: 'strips are too wide for the coil by 300000 nm' }] })
    await screen.findByText('What was run breaks the rules in 1 place, so this is not like for like')
    expect(screen.queryByText(/cannot be cut/)).toBeNull()
    screen.getByRole('textbox', { name: /working days per year/ })
  })

  it('points out orders that were left out altogether, they may belong to another day', async () => {
    const orders = demo.hand.orders.map((o, i) => (i < 2 ? { ...o, state: 'none' as const, short_kg: 1000, cost: 5000 } : o))
    const { id } = await open([plan], { hand: { ...demo.hand, orders } })
    await screen.findByText('2 orders got nothing from what was run')
    screen.getByText(/without the assumed charge of €10,000 for these orders/)
    screen.getByText(orders.slice(0, 2).map((o) => o.id).join(', '))
    // they weigh little: the two sides can still be compared
    screen.getByText(/was avoidable under the rules/)
    expect(document.body.textContent).not.toMatch(/did not cut the same work/)
    expect(screen.getByRole('link', { name: 'Go to the orders' }).getAttribute('href')).toContain(`${id}/data?view=orders`)
    // a year of days on which the two did different work says nothing
    screen.getByText(/There is no estimate for a year, because 2 orders in the data got nothing from what was run/)
    expect(screen.queryByRole('textbox', { name: /working days per year/ })).toBeNull()
  })

  it('names the first orders that were left out, and gives one notice when they make the comparison unfair', async () => {
    const orders = demo.hand.orders.map((o, i) => (i < 10 ? { ...o, state: 'none' as const, short_kg: 10_000, cost: 5000 } : o))
    await open([plan], { hand: { ...lacking(demo.hand, 103_000), orders } })
    await screen.findByText('10 orders got nothing from what was run')
    screen.getByText(`${orders.slice(0, 8).map((o) => o.id).join(', ')} and 2 more`)
    expect(warnings()).toHaveLength(1)
    expect(warnings()[0]?.textContent).toMatch(/did not cut the same work: what was run lacks 103,000.kg/)
    noVerdict()
  })

  it('speaks of a single order as one', async () => {
    const orders = demo.hand.orders.map((o, i) => (i < 1 ? { ...o, state: 'none' as const, short_kg: 1000, cost: 5000 } : o))
    await open([plan], { hand: { ...demo.hand, orders } })
    await screen.findByText('1 order got nothing from what was run')
    expect(warnings()[0]?.textContent).toMatch(/€5,000 for this order. If it was not meant for this day, take it out/)
  })

  it('claims nothing avoidable, and no floor, when what was run only lost less because it delivered less', async () => {
    const { totals } = demo.hand
    const hand = (short_kg: number): View =>
      ({ ...demo.hand, totals: { ...totals, short_kg, breakdown: { ...totals.breakdown, shortage: totals.metal_cost - 5000 } } })
    const { again } = await open([plan], { hand: hand(500) }) // hardly more than the plan lacks
    await screen.findByRole('heading', { name: /What was run lost €5,000 of metal/ })
    screen.getByText(/It does not beat what was run/)
    screen.getByText(/The proven floor of €9,770 only speaks about plans that keep the rules and deliver as well as the Coilmin plan/)
    expect(document.body.textContent).not.toMatch(/was avoidable|No plan that delivers as well as the Coilmin plan can lose less than/)
    again()
    cleanup()
    await open([plan], { hand: hand(3000) })
    await screen.findByText('The two losses cannot be compared')
    noVerdict()
  })

  it('goes on saying which rows of the file are missing, on paper too', async () => {
    const { store, user } = await open([plan], { actual: [] })
    const bad: ReadError = { row: 3, column: 'coil', value: '', code: 'needed', message: 'Needed.', params: {} }
    const inspection: Inspection = {
      sheets: [], sheet: null, header_row: 1, rows: 3, columns: [{ index: 0, name: 'Coil', samples: ['C1'], currency: null }],
      fields: [{ name: 'coil', required: true }], mapping: { coil: 0 }, width_unit: 'mm', thickness_unit: 'mm', weight_unit: 'kg',
      price_unit: 'kg', decimal: '.', date_order: 'ymd', guessed_from: 'header', doubts: [],
    }
    const { id } = store.getState().batch as Batch
    fakeServer({
      'POST /import/inspect': () => inspection,
      'POST /import/read': () => ({ rows: handRuns, errors: [bad], count: handRuns.length, skipped_blank: 0, skipped_totals: [], hidden_rows: 0 }),
      [`PATCH /batches/${id}`]: () => ({ ...store.getState().batch, actual: handRuns, rev: 9 }),
      [`POST /batches/${id}/check`]: () => ({ feasible: true, view: demo.hand, run_problems: [], issues: [] }),
      [`GET /plans/${plan.id}`]: () => plan,
    })
    await user.click(screen.getByRole('button', { name: 'Import the plan that was run' }))
    await user.upload(document.querySelector('input[type=file]') as HTMLInputElement, new File(['x'], 'shift.csv'))
    const now = await screen.findByRole<HTMLButtonElement>('button', { name: /^Import \d+/ })
    await waitFor(() => expect(now.disabled).toBe(false))
    await user.click(now)
    await screen.findByRole('heading', { name: /What was run lost/ })
    const notice = screen.getByText(/row 3 of shift\.csv has errors, so its whole run was left out/).closest('[role=status]') as HTMLElement
    for (const button of within(notice).getAllByRole('button')) expect(button.className).toContain('no-print')
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    screen.getByText(/row 3 of shift\.csv has errors/)
  })

  it('says when the prices cannot belong together, as every figure is made of them', async () => {
    const { coils } = demoBatch({})
    await open([plan], { coils: coils.map((c) => ({ ...c, price_per_kg: 18_000 })) })
    await screen.findByRole('heading', { name: /What was run lost/ })
    screen.getByText(/^The coils have prices around .*too far apart/)
  })

  it('says when runs could not be counted', async () => {
    await open([plan], { run_problems: [{ run: 2, code: 'run_unknown_coil', message: 'Run 3: unknown coil C9', params: { coil: 'C9' } }] })
    await screen.findByText('1 run could not be counted')
  })

  it('keeps head and tail scrap out of the avoidable loss, but not out of the metal saved in a year', async () => {
    const withHeadTail = (view: View, cost: number, kg: number): View => {
      const { breakdown } = view.totals
      return { ...view, totals: { ...view.totals, head_tail_kg: kg, breakdown: { ...breakdown, head_tail: cost, handling: breakdown.handling - cost } } }
    }
    const best = { ...plan, view: withHeadTail(demo.plan, 4000, 5000) }
    const { calls } = await open([best], { hand: withHeadTail(demo.hand, 3400, 4300) })
    await screen.findByText('Head and tail scrap is not part of these figures: €3,400 in what was run, €4,000 in the Coilmin plan.')
    screen.getByText(new RegExp(`So ${money(lost - steel(demo.plan))} of metal was avoidable`.replace('$', '\\$')))
    const last = (name: string) => screen.getByRole('rowheader', { name }).closest('tr')?.lastElementChild?.textContent
    expect(last('Head and tail scrap')).toBe('-€600')
    expect(last('Head and tail scrapped')).toMatch(/^-700.kg$/)
    screen.getByText(/The €600.00 for more head and tail scrap in the Coilmin plan are already taken off/)
    expect(calls.filter((c) => c.path.endsWith('/check'))).toHaveLength(1)
  })

  it('splits the costs of a plan from before head and tail were counted like those of what was run', async () => {
    const { breakdown } = demo.hand.totals
    const hand = { ...demo.hand, totals: { ...demo.hand.totals, breakdown: { ...breakdown, head_tail: 3400 } } }
    const { id, calls } = await open([plan], { hand })
    await screen.findByRole('rowheader', { name: 'Head and tail scrap' })
    const sent = calls.filter((c) => c.path === `/batches/${id}/check`).map((c) => (c.body as { runs: RunRow[] }).runs)
    expect(sent).toContainEqual(plan.runs)
    expect(screen.queryByText(/The data has changed/)).toBeNull()
  })

  it('compares with an old plan on the data of today', async () => {
    const { id, calls } = await open([{ ...plan, stale: true }])
    await screen.findByText('The data has changed since “Plan 1” was made')
    const sent = calls.filter((c) => c.path === `/batches/${id}/check`).map((c) => (c.body as { runs: RunRow[] }).runs)
    expect(sent).toContainEqual(plan.runs)
  })

  it('does not compare with an old plan that no longer fits the data', async () => {
    await open([{ ...plan, stale: true }], { oldFits: false })
    await screen.findByText(/“Plan 1” no longer fits/)
    expect(screen.queryByText(/was avoidable/)).toBeNull()
    screen.getByRole('link', { name: 'Find a plan' })
  })

  it('does without a plan and offers to find one', async () => {
    await open([])
    await screen.findByRole('heading', { name: /What was run lost/ })
    screen.getByText(/^Not included is the assumed charge of €[\d,]+ for \d+ orders that together lack/)
    screen.getByRole('heading', { name: 'Costs of what was run' }) // there is no difference to speak of
    screen.getByRole('link', { name: 'Find a plan' })
    expect(screen.queryByText(/was avoidable/)).toBeNull()
  })

  it('projects a year only from the days somebody enters, and calls it an estimate', async () => {
    const { user } = await open([plan])
    await screen.findByRole('heading', { name: /What was run lost/ })
    expect(screen.queryByText(/An estimate from your own assumption/)).toBeNull()
    await user.type(screen.getByRole('textbox', { name: /working days per year/ }), '200{Enter}')
    await screen.findByText(/An estimate from your own assumption that 200 days/)
    screen.getByText(money((lost - steel(demo.plan)) * 200)) // the amount as it is written on the page, times the days
  })

  it('finds the orders without a usable coil among those of the corrections too', async () => {
    const order = { ...(demoOrders[0] as OrderRow), id: 'SO-9000', grade: 'DX51D' }
    const issue = { level: 'error', scope: 'order', id: 'SO-9000', code: 'order_no_grade', params: { grade: 'DX51D' }, message: 'no coil of this grade' } as const
    const { user } = await open([plan], { orders: [...demoOrders, order], issues: [issue] })
    await screen.findByRole('heading', { name: /What was run lost/ })
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    await user.type(await screen.findByRole('searchbox', { name: 'Find an order' }), 'so-9000')
    within(screen.getByRole('table', { name: 'Orders' })).getByText('No usable coil')
  })

  it('keeps corrections of what was run', async () => {
    const { kept, user } = await open([plan])
    await screen.findByRole('heading', { name: /What was run lost/ })
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    const first = handRuns[0]
    if (!first) throw new Error('the demo has runs')
    await user.click(screen.getAllByRole('button', { name: new RegExp(first.coil) })[0] as HTMLElement)
    await user.click(await screen.findByRole('button', { name: 'Remove this run' }))
    const bar = await screen.findByRole('region', { name: 'Changes not saved yet' })
    const store = within(bar).getByRole('button', { name: 'Save the plan that was run' })
    await waitFor(() => expect(store.hasAttribute('disabled')).toBe(false)) // only a checked plan can be saved
    await user.click(store)
    await waitFor(() => expect(kept.batch.actual).toEqual(handRuns.slice(1)))
    await screen.findByRole('heading', { name: /What was run lost/ })
  })

  it.each([false, true])('lets nobody change anything while the corrections are being saved (another tab: %s)', async (leave) => {
    let answer = () => {}
    const { user, again, kept } = await open([plan], { slow: () => new Promise<void>((done) => (answer = done)) })
    await screen.findByRole('heading', { name: /What was run lost/ })
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    await user.click(screen.getAllByRole('button', { name: new RegExp(handRuns[0]?.coil ?? '') })[0] as HTMLElement)
    await user.click(await screen.findByRole('button', { name: 'Remove this run' }))
    const save = await screen.findByRole('button', { name: 'Save the plan that was run' })
    await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
    expect(save.closest('[inert]')).toBeNull()
    screen.getByText('0 runs changed, 1 removed')
    await user.click(save)
    await waitFor(() => expect(save.closest('[inert]')).not.toBeNull())
    if (leave) again()
    expect((await screen.findByRole('button', { name: 'Save the plan that was run' })).closest('[inert]')).not.toBeNull()
    expect(screen.queryByText(/imported again since you began/)).toBeNull()
    screen.getByText('0 runs changed, 1 removed')
    answer()
    await screen.findByRole('heading', { name: /What was run lost/ })
    expect(kept.batch.actual).toHaveLength(handRuns.length - 1)
    expect(sessionStorage).toHaveLength(0)
  })

  it('keeps a run that has no strips yet, and what is changed while nothing seems to be saved', async () => {
    let answer = () => {}
    const { user, kept, store } = await open([plan], { slow: () => new Promise<void>((done) => (answer = done)) })
    await screen.findByRole('heading', { name: /What was run lost/ })
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    await user.click(screen.getAllByRole('button', { name: new RegExp(handRuns[0]?.coil ?? '') })[0] as HTMLElement)
    await user.click(await screen.findByRole('button', { name: 'Remove this run' }))
    await user.click(screen.getByRole('button', { name: 'Add a run' }))
    await user.click((await screen.findByRole('dialog')).querySelector('tbody tr td strong') as HTMLElement)
    screen.getByText('1 run changed, 1 removed')
    // somebody else makes the same correction
    kept.batch = { ...kept.batch, actual: handRuns.slice(1), rev: kept.batch.rev + 1 }
    await act(() => store.load())
    await screen.findByText('1 run changed')
    expect(screen.queryByText(/imported again since you began/)).toBeNull()
    const save = await screen.findByRole('button', { name: 'Save the plan that was run' })
    await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
    expect(save.closest('[inert]')).toBeNull()
    await user.click(save) // sends the same runs again: the new one has no strips
    await waitFor(() => expect(save.closest('[inert]')).not.toBeNull())
    answer()
    await screen.findByRole('heading', { name: /What was run lost/ })
  })

  it('opens the corrections again when the server does not take them', async () => {
    const { user } = await open([plan], { slow: () => Promise.resolve(refuse(422, 'validation_failed')) })
    await screen.findByRole('heading', { name: /What was run lost/ })
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    await user.click(screen.getAllByRole('button', { name: new RegExp(handRuns[0]?.coil ?? '') })[0] as HTMLElement)
    await user.click(await screen.findByRole('button', { name: 'Remove this run' }))
    const save = await screen.findByRole('button', { name: 'Save the plan that was run' })
    await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
    await user.click(save)
    await new Promise((r) => setTimeout(r, 50))
    expect(save.isConnected && save.closest('[inert]')).toBeNull()
    screen.getByText('0 runs changed, 1 removed')
  })

  it('asks before old corrections replace a plan that was imported again', async () => {
    const { kept, store, user } = await open([plan])
    await screen.findByRole('heading', { name: /What was run lost/ })
    await user.click(screen.getByRole('button', { name: 'Change what was run' }))
    await user.click(screen.getAllByRole('button', { name: new RegExp(handRuns[0]?.coil ?? '') })[0] as HTMLElement)
    await user.click(await screen.findByRole('button', { name: 'Remove this run' }))
    const imported = handRuns.slice(0, 5)
    await act(() => store.save({ actual: imported }))
    await screen.findByText('What was run has been changed or imported again since you began')

    const save = await screen.findByRole('button', { name: 'Save the plan that was run' })
    await waitFor(() => expect(save.hasAttribute('disabled')).toBe(false))
    await user.click(save)
    const dialog = await screen.findByRole('dialog')
    expect(kept.batch.actual).toEqual(imported)
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await user.click(screen.getByRole('button', { name: 'Discard my changes' }))
    await waitFor(() => expect(screen.queryByText(/imported again since you began/)).toBeNull())
    expect(kept.batch.actual).toEqual(imported)
  })
})
