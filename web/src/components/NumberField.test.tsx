import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { INCH, METRIC, show } from '../testing/render'
import { NumberField, NumberInput, type NumberInputProps } from './NumberField'

function Harness({ first, commit, ...rest }: { first: number | null; commit: (v: number | null) => void } & Partial<NumberInputProps>) {
  const [value, setValue] = useState(first)
  return (
    <NumberField
      label="Strip width"
      kind="width"
      {...rest}
      value={value}
      onCommit={(v) => {
        commit(v)
        setValue(v)
      }}
    />
  )
}

const setup = (props: { first: number | null } & Partial<NumberInputProps>, options?: Parameters<typeof show>[1]) => {
  const commit = vi.fn()
  show(<Harness commit={commit} {...props} />, options)
  return { commit, user: userEvent.setup(), box: screen.getByLabelText<HTMLInputElement>('Strip width') }
}

describe('NumberField', () => {
  it('takes the number over on Enter and shows it tidied up', async () => {
    const { commit, user, box } = setup({ first: null, kind: 'weight' })
    await user.type(box, '18.500,5{Enter}')
    expect(commit).toHaveBeenCalledExactlyOnceWith(18500.5)
    expect(box.value).toBe('18,501')
  })

  it('takes the number over when the box is left', async () => {
    const { commit, user, box } = setup({ first: 100 })
    await user.type(box, '5 1/4 in')
    expect(commit).not.toHaveBeenCalled()
    await user.tab()
    expect(commit).toHaveBeenCalledExactlyOnceWith(133.35)
    expect(box.value).toBe('133.35')
  })

  it('works in inches', async () => {
    const { commit, user, box } = setup({ first: 133.35 }, { units: INCH })
    expect(box.value).toBe('5.25')
    expect(screen.getByText('in')).toBeInstanceOf(HTMLElement)
    await user.type(box, '6{Enter}')
    expect(commit).toHaveBeenCalledExactlyOnceWith(152.4)
  })

  it('reads and writes numbers the Vietnamese way', async () => {
    const { commit, user, box } = setup({ first: 74.5 }, { lang: 'vi', units: METRIC })
    expect(box.value).toBe('74,5')
    await user.type(box, '1.250{Enter}')
    expect(commit).toHaveBeenCalledExactlyOnceWith(1250)
  })

  it('keeps a text it cannot read, explains it and changes nothing', async () => {
    const { commit, user, box } = setup({ first: 100 })
    await user.type(box, '12 abc')
    await user.tab()
    expect(box.value).toBe('12 abc')
    expect(box.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByText(/“12 abc” cannot be read as a size/)).toBeInstanceOf(HTMLElement)
    expect(commit).not.toHaveBeenCalled()
  })

  it.each<[Partial<NumberInputProps>, string, RegExp]>([
    [{ min: 0 }, '-5', /at least 0 mm/],
    [{ above: 0 }, '0', /more than 0 mm/],
    [{ max: 5000 }, '5001', /at most 5,000 mm/],
    [{ required: true }, ' ', /Fill this in/],
    [{ kind: 'integer' }, '2.5', /whole number/],
  ])('refuses what the limits %o do not allow', async (limits, text, reason) => {
    const { commit, user, box } = setup({ first: 100, ...limits })
    await user.clear(box)
    await user.type(box, `${text}{Enter}`)
    expect(screen.getByText(reason)).toBeInstanceOf(HTMLElement)
    expect(commit).not.toHaveBeenCalled()
  })

  it('accepts a limit exactly as it is shown, although inches are rounded', async () => {
    const { commit, user, box } = setup({ first: 100, max: 149 }, { units: INCH }) // 149 mm shows as 5.866 in = 148.9964 mm
    await user.type(box, '5.8662{Enter}')
    expect(commit).toHaveBeenCalledExactlyOnceWith(149)
  })

  it('goes back to the old value on Escape', async () => {
    const { commit, user, box } = setup({ first: 100 })
    await user.type(box, 'abc{Enter}{Escape}')
    expect(box.value).toBe('100')
    expect(box.getAttribute('aria-invalid')).toBeNull()
    expect(commit).not.toHaveBeenCalled()
  })

  it('does not commit when only the rounding of the display differs', async () => {
    const { commit, user, box } = setup({ first: 149 }, { units: INCH })
    await user.click(box)
    await user.tab()
    await user.type(box, '5.866{Enter}')
    expect(commit).not.toHaveBeenCalled()
  })

  it('does not send the form with an unreadable number in it', async () => {
    const send = vi.fn((e: React.FormEvent) => e.preventDefault())
    show(
      <form onSubmit={send}>
        <NumberInput aria-label="Width" kind="width" value={1} onCommit={() => {}} />
        <button type="submit">Send</button>
      </form>,
    )
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Width'), 'x{Enter}')
    expect(send).not.toHaveBeenCalled()
    await user.type(screen.getByLabelText('Width'), '{Escape}7{Enter}')
    expect(send).toHaveBeenCalledOnce()
  })
})
