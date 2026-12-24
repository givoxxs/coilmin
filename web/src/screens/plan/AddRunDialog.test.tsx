import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { CoilRow } from '../../api/types'
import { show } from '../../testing/render'
import { someBatch } from '../../testing/server'
import { NEW_ROW } from '../data/fields'
import { AddRunDialog } from './AddRunDialog'

it('finds a coil without accents', async () => {
  const coil = (id: string, location: string) =>
    ({ ...NEW_ROW.coils, id, grade: 'DC01', thickness_mm: 1, width_mm: 1250, weight_kg: 10_000, location }) as CoilRow
  const batch = someBatch({ coils: [coil('C1', 'Kho Đông Anh'), coil('C2', 'Kho Hải Phòng')] })
  show(<AddRunDialog batch={batch} runs={[]} onChoose={() => {}} onClose={() => {}} />, { lang: 'vi' })
  await userEvent.setup().type(screen.getByRole('searchbox'), 'dong anh')
  expect(screen.getByText('C1')).toBeTruthy()
  expect(screen.queryByText('C2')).toBeNull()
})
