import { describe, expect, it } from 'vitest'
import { parseRoute, TABS, to } from './router'

describe('addresses', () => {
  it('leads every address back to where it came from', () => {
    for (const tab of TABS) {
      const id = 'a/b ü?&#1'
      expect(parseRoute(to.batch(id, tab, { plan: '7 & 8' }))).toEqual({ screen: 'batch', id, tab, query: { plan: '7 & 8' } })
    }
    expect(parseRoute(to.batches())).toEqual({ screen: 'batches' })
    expect(parseRoute(to.lines('l 1'))).toEqual({ screen: 'lines', query: { line: 'l 1' } })
  })

  it('opens the data first and shows the list for anything unknown', () => {
    expect(parseRoute('#/batches/42')).toMatchObject({ id: '42', tab: 'data' })
    expect(parseRoute('#/batches/42/nonsense')).toMatchObject({ id: '42', tab: 'data' })
    for (const hash of ['', '#', '#/', '#/nonsense', '#/batches/']) expect(parseRoute(hash)).toEqual({ screen: 'batches' })
    expect(parseRoute('#/batches/%E0%A4%A')).toMatchObject({ id: '%E0%A4%A' })
  })
})
