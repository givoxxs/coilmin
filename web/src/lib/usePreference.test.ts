import { act, renderHook } from '@testing-library/react'
import { expect, it } from 'vitest'
import { isWidths, usePreference } from './usePreference'

it('restores display preferences on remount and ignores invalid saved widths', () => {
  const key = 'coilmin.ui.v1.test-widths'
  const mount = () => renderHook(() => usePreference('test-widths', {}, isWidths))
  const first = mount()
  act(() => first.result.current[1]({ grade: 120 }))
  first.unmount()
  const next = mount()
  expect(next.result.current[0]).toEqual({ grade: 120 })
  next.unmount()
  localStorage.setItem(key, '{"grade":-100}')
  expect(mount().result.current[0]).toEqual({})
  localStorage.removeItem(key)
})
