import { describe, expect, it } from 'vitest'
import { lineName } from './lineName'
import { translate } from '.'
import type { Translate } from '.'

const vi = ((key: never, values: never) => translate('vi', key, values)) as Translate
const en = ((key: never, values: never) => translate('en', key, values)) as Translate

describe('lineName', () => {
  it('translates the lines Coilmin comes with and leaves the names of the user alone', () => {
    expect(lineName('Slitting line (mm, kg)', vi)).toBe('Dây chuyền xả băng (mm, kg)')
    for (const name of ['Slitting line (mm, kg)', 'Slitting line (inch, lb)', 'Demo slitting line']) {
      expect(lineName(name, en)).toBe(name)
      expect(lineName(name, vi)).not.toBe(name)
    }
    expect(lineName('Line 2', vi)).toBe('Line 2')
  })
})
