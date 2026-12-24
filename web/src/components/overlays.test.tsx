import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import { show } from '../testing/render'
import { ConfirmDialog } from './Dialog'
import { FileDrop } from './FileDrop'
import { Menu } from './Menu'
import { useToast } from './Toast'

function Deleting({ remove }: { remove: () => Promise<void> }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Ask
      </button>
      <ConfirmDialog
        danger
        open={open}
        title="Delete plan?"
        confirm="Delete plan"
        onClose={() => setOpen(false)}
        onConfirm={async () => {
          await remove()
          setOpen(false)
        }}
      >
        It is gone for good.
      </ConfirmDialog>
    </>
  )
}

describe('ConfirmDialog', () => {
  it('starts on Cancel when something is lost, and gives the focus back', async () => {
    const remove = vi.fn(async () => {})
    show(<Deleting remove={remove} />)
    const user = userEvent.setup()
    await user.click(screen.getByText('Ask'))
    expect(document.activeElement?.textContent).toBe('Cancel')
    await user.keyboard('{Enter}')
    expect(screen.queryByText('Delete plan?')).toBeNull()
    expect(document.activeElement?.textContent).toBe('Ask')
    expect(remove).not.toHaveBeenCalled()
  })

  it('closes on Escape', async () => {
    show(<Deleting remove={async () => {}} />)
    await userEvent.setup().click(screen.getByText('Ask'))
    fireEvent(screen.getByRole('dialog'), new Event('cancel', { cancelable: true })) // what browsers send for Escape
    expect(screen.queryByText('Delete plan?')).toBeNull()
  })

  it('stays open and says why when it did not work', async () => {
    const remove = vi.fn().mockRejectedValueOnce(new ApiError('offline', 0, 'x')).mockResolvedValue(undefined)
    show(<Deleting remove={remove} />)
    const user = userEvent.setup()
    await user.click(screen.getByText('Ask'))
    await user.click(screen.getByText('Delete plan'))
    expect(await screen.findByText(/server/i)).toBeInstanceOf(HTMLElement)
    await user.click(screen.getByText('Delete plan'))
    await waitFor(() => expect(screen.queryByText('Delete plan?')).toBeNull())
  })
})

describe('Menu', () => {
  it('works with the keyboard and explains what cannot be chosen', async () => {
    const [rename, remove] = [vi.fn(), vi.fn()]
    show(
      <Menu
        label="More"
        items={[
          { label: 'Rename', onSelect: rename },
          { label: 'Tickets', href: '/t.pdf' },
          { label: 'Delete', disabled: 'The last one', onSelect: remove },
        ]}
      />,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'More' }))
    expect(document.activeElement?.textContent).toBe('Rename')
    await user.keyboard('{ArrowUp}{Enter}')
    expect(screen.getByText('The last one')).toBeInstanceOf(HTMLElement)
    expect(remove).not.toHaveBeenCalled()
    await user.keyboard('{Home}{Enter}')
    expect(rename).toHaveBeenCalledOnce()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'More' }))
  })
})

describe('FileDrop', () => {
  const setup = () => {
    const onFile = vi.fn()
    const { container } = show(<FileDrop types={['.xlsx', '.csv']} maxMb={1} onFile={onFile} />)
    const drop = (...files: File[]) => fireEvent.drop(screen.getByText('or drop it here'), { dataTransfer: { files, types: ['Files'] } })
    return { onFile, drop, input: container.querySelector('input') as HTMLInputElement }
  }

  it('takes a chosen and a dropped file, whatever the case of its ending', async () => {
    const { onFile, drop, input } = setup()
    const file = new File(['a'], 'ORDERS.XLSX')
    await userEvent.setup({ applyAccept: false }).upload(input, file)
    expect(onFile).toHaveBeenLastCalledWith(file)
    drop(file)
    expect(onFile).toHaveBeenCalledTimes(2)
  })

  it.each([
    [[new File(['a'], 'orders.pdf')], /not one of these/],
    [[new File([new Uint8Array(1_200_000)], 'orders.csv')], /limit is 1 MB/],
    [[new File(['a'], 'a.csv'), new File(['a'], 'b.csv')], /one file at a time/],
  ])('refuses what cannot work and says why', (files, reason) => {
    const { onFile, drop } = setup()
    drop(...files)
    expect(screen.getByText(reason)).toBeInstanceOf(HTMLElement)
    expect(onFile).not.toHaveBeenCalled()
  })
})

it('a toast goes by itself, also a warning; only a problem waits to be closed', () => {
  vi.useFakeTimers()
  function Page() {
    const toast = useToast()
    return (['done', 'warning', 'problem'] as const).map((tone) => (
      <button key={tone} type="button" onClick={() => toast({ text: `Told: ${tone}`, tone })}>{tone}</button>
    ))
  }
  show(<Page />)
  for (const name of ['done', 'warning', 'problem']) fireEvent.click(screen.getByRole('button', { name }))
  expect(screen.getAllByText(/^Told/)).toHaveLength(3)
  act(() => void vi.advanceTimersByTime(8000))
  vi.useRealTimers()
  expect(screen.getAllByText(/^Told/).map((e) => e.textContent)).toEqual(['Told: problem'])
})

it('a toast offers to undo', async () => {
  const undo = vi.fn()
  function Remove() {
    const toast = useToast()
    return (
      <button type="button" onClick={() => toast({ text: 'Row deleted', action: { label: 'Undo', run: undo } })}>
        Remove
      </button>
    )
  }
  show(<Remove />)
  const user = userEvent.setup()
  await user.click(screen.getByText('Remove'))
  await user.click(screen.getByText('Undo'))
  expect(undo).toHaveBeenCalledOnce()
  expect(screen.queryByText('Row deleted')).toBeNull()
})
