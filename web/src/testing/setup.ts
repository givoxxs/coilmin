import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

afterEach(cleanup)

// What browsers have and jsdom does not (it hides popovers but cannot show them). Nothing here has layout, so sizes stay at the components' defaults.
class NoResizeObserver implements ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoResizeObserver
HTMLCanvasElement.prototype.getContext = () => null
Element.prototype.scrollIntoView ??= () => {}
globalThis.scrollTo = vi.fn(() => Promise.resolve()) as unknown as typeof scrollTo // a promise, as in new browsers
HTMLElement.prototype.showPopover ??= function showPopover(this: HTMLElement) {
  this.style.display = 'block'
}
HTMLElement.prototype.hidePopover ??= function hidePopover(this: HTMLElement) {
  this.style.removeProperty('display')
}
HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) {
  this.open = true
}
HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
  this.open = false
}
