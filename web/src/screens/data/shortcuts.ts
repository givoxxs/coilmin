import { isTable } from './paste'

// Shortcuts for a whole tab. Each function starts listening and returns what stops it, as an effect wants it.

const dialogOpen = () => document.querySelector('dialog[open]') !== null

/** Ctrl+Z takes back the last change, except while a text is being typed: there it belongs to the text. */
export function onUndoKey(undo: () => void): () => void {
  let typing = false
  const input = () => (typing = true)
  const focus = () => (typing = false)
  const key = (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === 'Escape') typing = false
    if (e.key.toLowerCase() !== 'z' || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return
    if (typing || dialogOpen()) return
    e.preventDefault()
    undo()
  }
  document.addEventListener('input', input)
  document.addEventListener('focusin', focus)
  document.addEventListener('keydown', key)
  return () => {
    document.removeEventListener('input', input)
    document.removeEventListener('focusin', focus)
    document.removeEventListener('keydown', key)
  }
}

/** Several cells copied from a spreadsheet and pasted anywhere on the page. */
export function onPastedCells(take: (text: string) => void): () => void {
  const paste = (e: ClipboardEvent) => {
    const text = e.clipboardData?.getData('text/plain') ?? ''
    if (dialogOpen() || !isTable(text)) return
    e.preventDefault()
    take(text)
  }
  document.addEventListener('paste', paste)
  return () => document.removeEventListener('paste', paste)
}
