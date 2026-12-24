import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { OrderRow } from '../api/types'
import { NEW_ROW } from '../screens/data/fields'
import { show } from '../testing/render'
import { fakeServer, someBatch } from '../testing/server'
import { BatchFinder } from './BatchFinder'

it('finds tabs, orders and the batch itself without accents, and asks the server the same way', async () => {
  const order = { ...NEW_ROW.orders, id: 'DH-1', customer: 'Ống thép An Phú' } as unknown as OrderRow
  const calls = fakeServer({
    'POST /search': () => [{ batch: 'b2', name: 'Lô 2', id: 'DH-7', label: 'DH-7 · Cơ khí An Phú', kind: 'orders' }],
  })
  const user = userEvent.setup()
  show(<BatchFinder batch={someBatch({ name: 'Lô tháng Mười Hai', orders: [order] })} />, { lang: 'vi' })
  await user.click(screen.getByRole('button', { name: 'Tìm mọi lô' }))
  const box = screen.getByRole('searchbox')
  await user.type(box, 'ke hoach')
  expect(screen.getByRole('link', { name: /^Kế hoạch cắt/ })).toBeTruthy()
  await user.clear(box)
  await user.type(box, 'thang muoi hai')
  expect(screen.getByRole('link', { name: /^Lô tháng Mười Hai/ })).toBeTruthy()
  await user.clear(box)
  await user.type(box, 'An Phú')
  expect(screen.getByRole('link', { name: /^DH-1/ })).toBeTruthy()
  expect(await screen.findByRole('link', { name: /^DH-7/ })).toBeTruthy()
  expect(calls.at(-1)?.body).toMatchObject({ query: 'an phu', exclude: 'b1' })
})
