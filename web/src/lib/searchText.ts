/** Text as people type it in a hurry: no capitals, no accents, đ as d. The server does the same, see `fold` in store.py. */
export function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replaceAll('đ', 'd')
}

/** Whether one of the texts contains what was typed; nothing typed is found everywhere. */
export function found(typed: string, ...texts: readonly (string | null | undefined)[]): boolean {
  const wanted = fold(typed.trim())
  return !wanted || texts.some((text) => text && fold(text).includes(wanted))
}
