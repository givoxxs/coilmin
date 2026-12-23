/** Cells copied from a spreadsheet arrive as text with tabs. One cell alone is just text for the box it is pasted into. */
export function isTable(text: string): boolean {
  return /\t|\n./.test(text.trimEnd())
}

const QUOTED = /"((?:[^"]|"")*)"(?=\t|\r?\n|$)/y
const PLAIN = /[^\t\n]*/y

/** Rows and cells of copied text. Excel puts a cell in quotes only when it contains a tab or a line break. */
export function parseCopied(text: string): string[][] {
  const rows: string[][] = [[]]
  let at = 0
  while (at <= text.length) {
    QUOTED.lastIndex = PLAIN.lastIndex = at
    const quoted = QUOTED.exec(text)
    const cell = quoted ? (quoted[1] ?? '').replaceAll('""', '"') : (PLAIN.exec(text)?.[0] ?? '').replace(/\r$/, '')
    rows.at(-1)?.push(cell)
    at = quoted ? QUOTED.lastIndex : PLAIN.lastIndex
    if (text.startsWith('\r\n', at)) at += 1
    if (text[at] === '\n') rows.push([])
    at += 1
  }
  if (rows.length > 1 && rows.at(-1)?.join('') === '') rows.pop() // the line break behind the last row
  return rows
}

/** Copied cells as a .csv file, so that they take the same way as any other file. */
export function fileFromCopied(text: string, name: string): File {
  const csv = text.includes('\t')
    ? parseCopied(text)
        .map((row) => row.map((cell) => `"${cell.replaceAll('"', '""')}"`).join(','))
        .join('\r\n')
    : text // a list with commas or semicolons, e.g. from a mail
  return new File([csv], `${name}.csv`, { type: 'text/csv' })
}
