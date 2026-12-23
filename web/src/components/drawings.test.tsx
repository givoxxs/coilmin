import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { ViewRun } from '../api/types'
import { demo } from '../fixtures/demo'
import { assignStripColors } from '../lib/stripColors'
import { show } from '../testing/render'
import { CoilBar } from './CoilBar'
import { FloorGauge } from './FloorGauge'

const colors = assignStripColors(demo.plan.runs)
const plain = (text: string | null | undefined) => (text ?? '').replaceAll('\u00a0', ' ')
const several = demo.plan.runs.find((r) => r.strips.length >= 3) as ViewRun

describe('CoilBar', () => {
  it('can be read without seeing it: coil, strips, orders and used length', () => {
    show(<CoilBar run={several} colors={colors} />)
    const text = plain(screen.getByRole('group').getAttribute('aria-label'))
    expect(text).toContain(`Coil ${several.coil}`)
    for (const { order, count } of several.strips) {
      expect(text).toContain(`order ${order}`)
      expect(text).toContain(`${count} ×`)
    }
    expect(text).toMatch(/Whole coil|% of the coil/)
  })

  it('draws every strip, and nothing beyond the width of the coil', () => {
    const { container } = show(<CoilBar run={several} colors={colors} />)
    const strips = several.pieces.filter((p) => p.kind === 'strip').length
    const drawn = [...container.querySelectorAll('[data-group] rect[fill^="#"]')].filter((r) => r.getAttribute('fill') !== 'none')
    expect(drawn).toHaveLength(strips)
    const total = Number(container.querySelector('svg')?.getAttribute('width'))
    for (const r of drawn) expect(Number(r.getAttribute('x')) + Number(r.getAttribute('width'))).toBeLessThanOrEqual(total)
  })

  it('selects orders with mouse and keyboard', async () => {
    const pick = vi.fn()
    const { container } = show(<CoilBar run={several} colors={colors} onSelect={pick} selected={several.strips[0]?.order} />)
    const user = userEvent.setup()
    const buttons = screen.getAllByRole('button')
    expect(buttons.filter((b) => b.getAttribute('aria-pressed') === 'true').length).toBeGreaterThan(0)
    await user.click(buttons[0] as Element)
    expect(pick).toHaveBeenCalledOnce()
    // one stop for the tab key, arrows inside
    expect(container.querySelectorAll('[data-group][tabindex="0"]')).toHaveLength(1)
    await user.keyboard('{ArrowRight}{Enter}')
    expect(pick).toHaveBeenCalledTimes(2)
    expect(pick.mock.calls[1]?.[0]).not.toBe(pick.mock.calls[0]?.[0])
  })

  it('shows the details of a strip on hover', async () => {
    const orders = new Map(demo.plan.orders.map((o) => [o.id, o]))
    show(<CoilBar run={several} colors={colors} orders={orders} onSelect={() => {}} />)
    await userEvent.setup().hover(screen.getAllByRole('button')[0] as Element)
    expect(plain(document.body.textContent)).toMatch(/From [\d.]+ mm to [\d,.]+ mm/)
    expect(plain(document.body.textContent)).toMatch(/kg per strip coil/)
  })

  it('draws every coil of both real plans', () => {
    for (const run of [...demo.plan.runs, ...demo.hand.runs]) {
      const { container, unmount } = show(<CoilBar run={run} colors={assignStripColors([run])} dense />)
      expect(container.innerHTML).not.toMatch(/NaN|Infinity|undefined/)
      unmount()
    }
  })
})

describe('FloorGauge', () => {
  const spoken = () => plain(screen.getByRole('img').getAttribute('aria-label'))

  it('tells floor, plan, distance and the other plan', () => {
    show(<FloorGauge floor={9949} plan={{ value: 13168 }} other={{ value: 38580, label: 'Plan that was run' }} />)
    expect(spoken()).toBe(
      'Proven floor: no plan can lose less €9,949, This plan €13,168, At most still on the table €3,219, Plan that was run €38,580',
    )
  })

  it('says so when nothing is left on the table', () => {
    show(<FloorGauge floor={9950} plan={{ value: 9950 }} />)
    expect(spoken()).toContain('Nothing left on the table')
    expect(spoken()).not.toMatch(/still on the table/i)
  })

  it('claims nothing when no floor is proven', () => {
    show(<FloorGauge floor={null} plan={{ value: 380 }} />)
    expect(spoken()).toBe('This plan €380.00. No floor proven yet')
  })

  it.each([
    [0, 0],
    [5, 5],
    [120, 100], // a plan that breaks rules can seem to cost less than the floor
  ])('survives odd values: floor %s, plan %s', (floor, plan) => {
    const { container } = show(<FloorGauge floor={floor} plan={{ value: plan }} other={{ value: 0, label: 'Other' }} />)
    expect(container.innerHTML).not.toMatch(/NaN|Infinity|"-\d+(\.\d+)?" height/)
    expect(spoken()).not.toMatch(/still on the table/i)
  })
})
