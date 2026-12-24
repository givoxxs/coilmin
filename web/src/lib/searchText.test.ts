import { expect, it } from 'vitest'
import { fold, found } from './searchText'

it('finds words typed without accents, and with them', () => {
  expect(fold('Ống thép ĐÔNG Á')).toBe('ong thep dong a')
  expect(found('hoa phat', 'Công ty Hòa Phát')).toBe(true)
  expect(found('Hòa Phát', 'CONG TY HOA PHAT')).toBe(true)
  expect(found('hoa phat'.normalize('NFD'), 'Ho\u0300a Pha\u0301t')).toBe(true) // letters and accents apart, as macOS writes them
  expect(found('đông', 'Dong A')).toBe(true)
  expect(found('an phu', 'Minh Tâm', null, undefined)).toBe(false)
})

it('finds everything while nothing is typed', () => {
  expect(found('  ', null)).toBe(true)
})
