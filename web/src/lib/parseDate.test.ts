import { expect, it } from 'vitest'
import { parseDate } from './parseDate'

it.each([
  ['2026-12-31', 'en', '2026-12-31'],
  ['31.12.2026', 'en', '2026-12-31'],
  ['3.4.26', 'en', '2026-04-03'],
  ['12/31/2026', 'en', '2026-12-31'],
  ['31/12/2026', 'en', '2026-12-31'], // cannot be a month
  ['3/4/2026', 'en', '2026-03-04'],
  ['3/4/2026', 'vi', '2026-04-03'],
  ['Dec 31, 2026', 'en', '2026-12-31'],
  ['31 December 2026', 'en', '2026-12-31'],
  ['31 thg 12, 2026', 'vi', '2026-12-31'],
  ['31 tháng 12 năm 2026', 'vi', '2026-12-31'],
] as const)('reads %s in %s as %s', (text, lang, day) => {
  expect(parseDate(text, lang)).toBe(day)
})

it.each(['31.2.2026', '2026-13-01', 'next week', '5', '1.1.1999', 'Foo 3, 2026', '3 Dec 4, 2026', ''])('does not take %s for a day', (text) => {
  expect(parseDate(text, 'en')).toBeNull()
})
