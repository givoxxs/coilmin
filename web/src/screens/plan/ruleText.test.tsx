import { renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it } from 'vitest'
import type { Problem, Settings } from '../../api/types'
import { demo } from '../../fixtures/demo'
import { I18nProvider, useI18n } from '../../i18n'
import { UnitsProvider, useFormat } from '../../lib/useFormat'
import { INCH, METRIC } from '../../testing/render'
import { ruleText } from './ruleText'

function writer(units: Pick<Settings, 'width_unit' | 'weight_unit' | 'currency'>) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <I18nProvider lang="en">
      <UnitsProvider settings={units}>{children}</UnitsProvider>
    </I18nProvider>
  )
  const { t, f } = renderHook(() => ({ t: useI18n().t, f: useFormat() }), { wrapper }).result.current
  return (code: Problem['code'], message: string) =>
    ruleText({ code, message, where: 'run 1' }, demo.settings, t, f).replaceAll('\u00A0', ' ')
}

describe('ruleText', () => {
  // the messages of engine/coilmin/evaluate.py
  it.each([
    ['R2', 'order SO-7 is not allowed on this coil', 'Order SO-7 may not be cut from this coil'],
    ['R3', 'strips are too wide for the coil by 12000000 nm', 'Strips and edge trim are 12 mm too wide for the coil'],
    ['R4', '25 strips, the line allows 19', '25 strips side by side, the line takes 19 at this thickness'],
    ['R5', 'side remnant is too narrow to keep', 'The leftover is too narrow to keep, it needs'],
    ['R5', 'side remnant is too light to keep', 'The leftover is too light to keep, it needs'],
    ['R6', '3 runs, 2 allowed', 'The coil is on the line 3 times, 2 allowed'],
    ['R6', 'more metal used than the coil holds', 'More metal is used than the coil holds'],
    ['R7', 'partial coils are switched off', 'The rules only allow whole coils'],
    ['R7', 'the rest is too light to go back to stock', 'What goes back to stock is too light, it needs'],
    ['R7', 'the run is too short', 'The run is too short, it needs'],
    ['R8', '512300 g above the maximum', 'The order gets 512 kg more than allowed'],
    ['R9', 'strip coils for order SO 7/2 are heavier than allowed', 'Strip coils for order SO 7/2 are heavier than allowed'],
    ['R9', 'strip coils for order SO-7 are lighter than allowed', 'Strip coils for order SO-7 are lighter than allowed'],
  ] as const)('%s: %s', (code, message, text) => {
    expect(writer(METRIC)(code, message)).toContain(text)
  })

  it('writes amounts in the units of the user', () => {
    expect(writer(INCH)('R3', 'strips are too wide for the coil by 12700000 nm')).toContain('0.5 in')
  })

  it('falls back to the general rule for a message it does not know', () => {
    const text = writer(METRIC)
    for (const code of ['R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9'] as const) expect(text(code, 'something new')).not.toBe('')
    expect(text('R3', 'something new')).toBe('Strips and edge trim are wider than the coil')
  })
})
