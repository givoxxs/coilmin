import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import { commonEn } from '../i18n/common.en'
import type { SettingsFormProps } from '../screens/rules/SettingsForm'
import { type Call, fakeServer, refuse, session, someBatch, someSummary } from '../testing/server'
import { App } from './App'

// Stands in for the form of the rules, which has tests of its own; here only what the screens around it do counts.
vi.mock('../screens/rules/SettingsForm', () => ({
  SettingsForm: ({ settings, onChange }: SettingsFormProps) => (
    <>
      <button type="button" onClick={() => onChange({ ...settings, name: `${settings.name}+` })}>
        Change name
      </button>
      <button type="button" onClick={() => onChange({ ...settings, max_knives: 99 } as SettingsFormProps['settings'])}>
        Change knives
      </button>
    </>
  ),
}))

const open = (hash: string) => {
  location.hash = hash
  const app = render(
    <I18nProvider lang="en">
      <App />
    </I18nProvider>,
  )
  return { ...app, user: userEvent.setup() }
}

const { settings } = someBatch()
const line = (id: string, name: string) => ({ id, settings: { ...settings, name } })

/** A window of this width (jsdom's is 1024, without a sidebar); the answer changes it. */
function widthOf(width: number) {
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: width >= Number(/min-width: (\d+)px/.exec(query)?.[1]),
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
  }))
  return (next: number) => act(() => {
    width = next
    for (const listener of listeners) listener()
  })
}

beforeEach(() => {
  location.hash = ''
})

describe('signing in', () => {
  it('asks for the password, explains a wrong one and goes on after the right one', async () => {
    let signedIn = false
    fakeServer({
      'GET /session': () => ({ ...session, auth_required: true, signed_in: signedIn }),
      'POST /login': ({ body }: Call) => {
        if ((body as { password: string }).password !== 'right') return refuse(401, 'wrong_password')
        signedIn = true
        return { ...session, auth_required: true }
      },
      'GET /batches': () => [],
    })
    const { user } = open('#/batches')
    const box = await screen.findByLabelText('Password')
    const licence = () => screen.getByRole('link', { name: commonEn['nav.licence'] }).getAttribute('href')
    expect(licence()).toBe('/licences.txt') // before and after signing in
    await user.type(box, 'wrong{Enter}')
    expect(await screen.findByText('This password is not right.')).toBeInstanceOf(HTMLElement)
    await user.type(box, 'right{Enter}')
    expect(await screen.findByText('No batches yet')).toBeInstanceOf(HTMLElement)
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInstanceOf(HTMLElement)
    expect(licence()).toBe('/licences.txt')
  })

  it('asks again when the session runs out, without losing what is on the page', async () => {
    let expired = false
    fakeServer({
      'GET /session': () => ({ ...session, auth_required: true }),
      'GET /batches': () => (expired ? refuse(401, 'login_required') : [someSummary()]),
      'POST /login': () => {
        expired = false
        return session
      },
    })
    const { user } = open('#/batches')
    await screen.findByText('Week 52')
    expired = true
    window.dispatchEvent(new Event('focus'))
    await user.type(await screen.findByLabelText('Password'), 'right{Enter}')
    await waitFor(() => expect(screen.queryByLabelText('Password')).toBeNull())
    expect(screen.getByText('Week 52')).toBeInstanceOf(HTMLElement)
  })

  it('offers to try again when the server does not answer', async () => {
    let up = false
    fakeServer({ 'GET /session': () => (up ? session : refuse(502, 'internal_error')), 'GET /batches': () => [] })
    const { user } = open('#/batches')
    up = true
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('No batches yet')).toBeInstanceOf(HTMLElement)
    expect(screen.queryByRole('button', { name: 'Sign out' })).toBeNull() // no password, nothing to sign out of
  })
})

describe('the list of batches', () => {
  it('shows the latest result, the running state and missing results', async () => {
    fakeServer({
      'GET /session': () => session,
      'GET /batches': () => [
        someSummary({ id: 'a', name: 'Planned', plans: 2, latest: { plan_id: 'p', feasible: true, metal_pct: 2.57, metal_floor_pct: 1.94, orders_short: 3 } }),
        someSummary({ id: 'b', name: 'Busy', running_job: 'j' }),
        someSummary({ id: 'c', name: 'Fresh', grades: ['A', 'B', 'C', 'D'] }),
        someSummary({ id: 'd', name: 'Hollow', plans: 1, latest: { plan_id: 'q', feasible: true, metal_pct: null, metal_floor_pct: null, orders_short: 7 } }),
      ],
    })
    open('#/batches')
    const row = async (name: string) => (await screen.findByText(name)).closest('tr')?.textContent
    expect(await row('Planned')).toMatch(/2\.57%1\.94%3/)
    expect(await row('Hollow')).toMatch(/––7/) // a plan without metal has no percentage, least of all 0 %
    expect(await row('Busy')).toContain('Planning now')
    expect(await row('Fresh')).toMatch(/A, B and 2 more.*Not planned yet/)
    expect(screen.getByText('Planned').getAttribute('href')).toBe('#/batches/a/plan')
    expect(screen.getByText('Fresh').getAttribute('href')).toBe('#/batches/c/data')
  })

  it('has no figures for a batch that only has plans which break rules, and sorts it behind the others', async () => {
    const latest = { plan_id: 'p', feasible: true, metal_pct: 2.57, metal_floor_pct: 1.94, orders_short: 0 }
    fakeServer({
      'GET /session': () => session,
      'GET /batches': () => [
        someSummary({ id: 'a', name: 'Broken', plans: 1, latest: { ...latest, feasible: false, metal_pct: 0.11, orders_short: 4 } }),
        someSummary({ id: 'b', name: 'Worse', plans: 1, latest: { ...latest, metal_pct: 3.4 } }),
        someSummary({ id: 'c', name: 'Better', plans: 1, latest }),
      ],
    })
    const { user } = open('#/batches')
    const row = (await screen.findByText('Broken')).closest('tr') as HTMLElement
    within(row).getByText('Breaks rules')
    expect(row.textContent).not.toContain('%')
    const names = () => screen.getAllByRole('link', { name: /^(Broken|Worse|Better)$/ }).map((link) => link.textContent)
    const head = screen.getByRole('button', { name: /Metal loss/ })
    await user.click(head)
    expect(names()).toEqual(['Better', 'Worse', 'Broken'])
    await user.click(head)
    expect(names()).toEqual(['Worse', 'Better', 'Broken'])
  })

  it('keeps the loss in view on a phone', async () => {
    const narrow = vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(366)
    fakeServer({ 'GET /session': () => session, 'GET /batches': () => [someSummary({ id: 'a', name: 'Planned', grades: ['DC01'] })] })
    open('#/batches')
    const cell = (await screen.findByText('Planned')).closest('td')
    narrow.mockRestore()
    expect(cell?.textContent).toContain('DC01')
    expect(cell?.nextElementSibling?.textContent).toBe('Not planned yet')
  })

  it('creates a demo batch and opens it', async () => {
    const calls = fakeServer({
      'GET /session': () => session,
      'GET /batches': () => [],
      'GET /lines': () => [line('l1', 'Line 1')],
      'POST /batches': ({ body }: Call) => someBatch({ id: 'new', name: (body as { name: string }).name }),
      'GET /batches/new': () => someBatch({ id: 'new', name: 'Demo', sample: true }),
    })
    const { user } = open('#/batches')
    await user.click(await screen.findByRole('button', { name: 'Try it with demo data' }))
    await user.click(screen.getByLabelText(/inches and pounds/))
    await user.click(screen.getByRole('button', { name: 'Create batch' }))
    expect(await screen.findByRole('heading', { name: 'Demo', level: 1 })).toBeInstanceOf(HTMLElement)
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ name: 'Demo', sample: 'inch', lang: 'en' })
    expect(location.hash).toBe('#/batches/new/data')
  })

  it('creates an empty batch with the rules of the chosen line, but not without a name', async () => {
    const calls = fakeServer({
      'GET /session': () => session,
      'GET /batches': () => [someSummary()],
      'GET /lines': () => [line('l1', 'Line 1'), line('l2', 'Line 2')],
      'POST /batches': () => refuse(500, 'internal_error'),
    })
    const { user } = open('#/batches')
    await user.click(await screen.findByRole('button', { name: 'New batch' }))
    const name = screen.getByLabelText('Name')
    await user.clear(name)
    await user.keyboard('{Enter}')
    expect(screen.getByText('Give the batch a name.')).toBeInstanceOf(HTMLElement)
    await user.type(name, ' Week 1 ')
    await user.selectOptions(await screen.findByLabelText('Slitting line'), 'Line 2')
    const scrolled = vi.spyOn(Element.prototype, 'scrollIntoView')
    await user.click(screen.getByRole('button', { name: 'Create batch' }))
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([{ name: 'Week 1', line_id: 'l2' }])
    // it did not work: say so where it can be seen, and keep what was typed
    const why = await screen.findByText(/went wrong on the server/)
    expect(scrolled.mock.contexts.some((e) => e instanceof HTMLElement && e.contains(why))).toBe(true)
    scrolled.mockRestore()
    expect(screen.getByLabelText<HTMLInputElement>('Name').value).toBe(' Week 1 ')
  })

  it('creates a batch in another currency than its line with the prices that go with it', async () => {
    const calls = fakeServer({
      'GET /session': () => session,
      'GET /batches': () => [someSummary()],
      'GET /lines': () => [line('l1', 'Line 1')],
      'POST /batches': () => someBatch({ id: 'new' }),
      'GET /batches/new': () => someBatch({ id: 'new' }),
    })
    const { user } = open('#/batches')
    await user.click(await screen.findByRole('button', { name: 'New batch' }))
    const currency = await screen.findByLabelText<HTMLSelectElement>('Currency')
    expect(currency.value).toBe('EUR')
    await user.click(screen.getByLabelText(/inches and pounds/)) // a sample keeps its own
    expect(screen.queryByLabelText('Currency')).toBeNull()
    await user.click(screen.getByLabelText(/Empty tables/))
    await user.selectOptions(screen.getByLabelText('Currency'), 'VND')
    await user.click(screen.getByRole('button', { name: 'Create batch' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false) // the prices are missing
    await user.type(screen.getByLabelText(/^Price of metal/), '17500')
    await user.type(screen.getByLabelText(/^One hour of the line/), '500k')
    await user.click(screen.getByRole('button', { name: 'Create batch' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false) // nor is that an amount
    // the text that was refused goes with its box: what the new boxes show is good
    await user.clear(screen.getByLabelText(/^One hour of the line/))
    await user.type(screen.getByLabelText(/^One hour of the line/), '1500000')
    await user.tab()
    await user.type(screen.getByLabelText(/^One hour of the line/), 'x')
    await user.tab()
    await user.selectOptions(screen.getByLabelText('Currency'), 'EUR')
    await user.selectOptions(screen.getByLabelText('Currency'), 'VND')
    expect(screen.getByLabelText<HTMLInputElement>(/^One hour of the line/).value).toBe('1,500,000')
    await user.click(screen.getByRole('button', { name: 'Create batch' }))
    await waitFor(() => expect(location.hash).toBe('#/batches/new/data'))
    // in one step, so that nothing half made can stay behind
    expect(calls.filter((c) => c.method !== 'GET').map((c) => c.body)).toEqual([
      { name: expect.any(String), settings: expect.objectContaining({ name: 'Line 1', currency: 'VND', price_per_kg: 17_500, line_cost_per_hour: 1_500_000 }) },
    ])
  })

  it('says what a deletion destroys before doing it', async () => {
    let batches = [someSummary({ coils: 1, orders: 34, plans: 2, running_job: 'j' })]
    fakeServer({
      'GET /session': () => session,
      'GET /batches': () => batches,
      'DELETE /batches/b1': () => {
        batches = []
        return { ok: true }
      },
    })
    const { user } = open('#/batches')
    await user.click(await screen.findByRole('button', { name: 'More actions for Week 52' }))
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog.textContent).toMatch(/1 coil\b.*34 orders.*2 plans.*cannot.*will be stopped/s)
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('No batches yet')).toBeInstanceOf(HTMLElement)
  })
})

describe('a batch', () => {
  it('switches to bilingual terms and opens batch search with the keyboard', async () => {
    fakeServer({ 'GET /session': () => session, 'GET /batches/b1': () => someBatch() })
    const { user } = open('#/batches/b1/data')
    await user.selectOptions(await screen.findByLabelText('Language'), 'dual')
    expect(await screen.findByRole('link', { name: 'Kế hoạch cắt · Cut plan' })).toBeTruthy()
    await user.keyboard('{Control>}k{/Control}')
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('searchbox')).toBeTruthy()
    await user.keyboard('{Escape}')
    await user.selectOptions(screen.getByLabelText('Ngôn ngữ'), 'en')
  })

  it('finds a matching order in another batch from the home screen', async () => {
    fakeServer({
      'GET /session': () => session, 'GET /batches': () => [],
      'POST /search': () => [{ batch: 'b2', name: 'Alpha', id: 'SO-77', label: 'SO-77', kind: 'orders' }],
    })
    const { user } = open('#/batches')
    await user.click(await screen.findByRole('button', { name: 'Search batches' }))
    await user.type(screen.getByRole('searchbox'), 'SO-77')
    const hit = await screen.findByRole('link', { name: /SO-77 Alpha/ })
    expect(hit.getAttribute('href')).toBe('#/batches/b2/data?view=orders&row=SO-77')
  })

  it('keeps the batch navigation available when collapsed', async () => {
    fakeServer({ 'GET /session': () => session, 'GET /batches/b1': () => someBatch() })
    widthOf(1500)
    const { user } = open('#/batches/b1/data')
    await user.click(await screen.findByRole('button', { name: 'Collapse sidebar' }))
    expect((await screen.findByRole('link', { name: 'Open plan' })).getAttribute('href')).toBe('#/batches/b1/plan')
    await user.click(screen.getByRole('button', { name: 'Expand sidebar' }))
    expect(screen.getByRole('button', { name: 'Collapse sidebar' }).getAttribute('aria-expanded')).toBe('true')
  })

  it('collapses its navigation where the window is narrow, until the user decides', async () => {
    localStorage.clear()
    const resize = widthOf(1366)
    fakeServer({ 'GET /session': () => session, 'GET /batches/b1': () => someBatch({ name: 'Week 1' }) })
    const { user, unmount } = open('#/batches/b1/data')
    const collapsed = () => screen.queryByRole('button', { name: 'Expand sidebar' }) !== null
    await screen.findByRole('button', { name: 'Expand sidebar' })
    // still says which batch this is, once, and where to go
    expect(screen.getAllByText('Week 1')).toEqual([screen.getByRole('heading', { level: 1 })])
    expect(screen.getByRole('link', { name: 'Buying' }).textContent).toBe('Buying')
    resize(1500)
    expect(collapsed()).toBe(false)
    expect(screen.getAllByText('Week 1')).toEqual([screen.getByRole('heading', { level: 1 })])
    resize(1499)
    expect(collapsed()).toBe(true)

    await user.click(screen.getByRole('button', { name: 'Expand sidebar' }))
    expect(collapsed()).toBe(false)
    unmount()
    open('#/batches/b1/data')
    expect(await screen.findByRole('button', { name: 'Collapse sidebar' })).toBeInstanceOf(HTMLElement)

    await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    resize(1920)
    expect(collapsed()).toBe(true)
    resize(1000) // no sidebar there: the name stands in the bar at the top
    expect(screen.getAllByText('Week 1')).toHaveLength(1)
    localStorage.clear()
  })

  it('can be renamed in its header; Escape and an empty name change nothing', async () => {
    const calls = fakeServer({
      'GET /session': () => session,
      'GET /batches/b1': () => someBatch(),
      'PATCH /batches/b1': ({ body }: Call) => someBatch({ rev: 2, name: (body as { name: string }).name }),
    })
    const { user } = open('#/batches/b1/plan')
    const rename = async (keys: string) => {
      await user.click(await screen.findByRole('button', { name: 'Rename' }))
      await user.keyboard(keys)
    }
    await rename('Oops{Escape}')
    await rename('{Delete}{Enter}')
    expect(calls.filter((c) => c.method === 'PATCH')).toEqual([])
    await rename('Week 1{Enter}')
    expect(await screen.findByRole('heading', { name: 'Week 1', level: 1 })).toBeInstanceOf(HTMLElement)
    expect(await screen.findByText('All changes saved')).toBeInstanceOf(HTMLElement)
    expect(document.title).toBe('Week 1, Plan - Coilmin')
    expect(screen.getByRole('link', { name: 'Plan' }).getAttribute('aria-current')).toBe('page')
  })

  it('explains an address that leads nowhere', async () => {
    fakeServer({ 'GET /session': () => session, 'GET /batches/x': () => refuse(404, 'batch_not_found') })
    open('#/batches/x/data')
    expect(await screen.findByText('This batch does not exist any more')).toBeInstanceOf(HTMLElement)
    expect(screen.getByRole('link', { name: 'All batches' })).toBeInstanceOf(HTMLElement)
  })
})

describe('slitting lines', () => {
  it('do not lose the first of two quick changes', async () => {
    let stored = [line('l1', 'Line 1')]
    fakeServer({
      'GET /session': () => session,
      'GET /lines': () => stored,
      'PUT /lines/l1': async ({ body }: Call) => {
        await new Promise((resolve) => setTimeout(resolve, 20))
        stored = [{ id: 'l1', ...(body as { settings: typeof settings }) }]
        return stored[0]
      },
    })
    const { user } = open('#/lines')
    await user.click(await screen.findByText('Change name'))
    await user.click(screen.getByText('Change knives'))
    await waitFor(() => expect(stored[0]?.settings).toMatchObject({ name: 'Line 1+', max_knives: 99 }))
    expect(screen.getByRole('button', { name: 'Delete this line' })).toHaveProperty('disabled', true)
  })
})
