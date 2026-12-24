import {
  type CSSProperties, Fragment, type KeyboardEvent, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react'
import type { Lang } from '../api/types'
import { useI18n } from '../i18n'
import { usePreference } from '../lib/usePreference'
import { compareBy, keepOrder, type Sort, type SortValue, visibleRows } from '../lib/tableOrder'
import { Icon } from './Icon'
import css from './Table.module.css'
import { Tooltip } from './Tooltip'

export type Column<Row> = {
  key: string
  header: string
  unit?: string // stands behind the heading, so the cells can go without
  hint?: string // explains the heading; on hover and focus
  width?: number // pixels; leave it out for the one column that takes the rest
  align?: 'left' | 'right' | 'center'
  /** Makes the column sortable. */
  sort?: (row: Row) => SortValue
  cell: (row: Row, index: number) => ReactNode
  /** The cell holds an input that should fill it. */
  control?: boolean
  foot?: ReactNode
}

export type RowTone = 'problem' | 'warning' | 'quiet'

export type TableProps<Row> = {
  label: string // read out as the name of the table
  columns: readonly Column<Row>[]
  rows: readonly Row[]
  /** Must stay the same while a row is edited, e.g. an id given on loading. */
  rowKey: (row: Row) => string
  sortKey?: string
  sort?: Sort // the order to start with
  /** A click or Enter on a row. */
  onOpen?: (row: Row) => void
  selected?: string | null // key of the highlighted row
  tone?: (row: Row) => RowTone | undefined
  /** Height of the scrolling area; without it the table is as high as its rows, up to 70% of the window. */
  height?: number | string
  /** Higher rows, for a list that is the whole page and has few of them. */
  roomy?: boolean
  empty?: ReactNode
  /** Scrolls to a row and puts the cursor into this column of it, once for every new object given here. */
  goTo?: { row: string; column: string } | null
}

const HEIGHTS = { row: 34, head: 36 } // the row is --row-h in tokens.css
const ROOMY = { row: 44, head: 38 }
export const DRAW_ALL = 100 // up to here every row is drawn and may be as high as its text
const FREE_COLUMN = 160 // least width of a column without one
const CONTROL = 'input:not(:disabled), select:not(:disabled)'

/**
 * The one table of the application: heading stays in view, columns sort, up and down arrows move between rows, and in
 * cells with an input Enter and the arrows go to the neighbouring cell, as in Excel (left and right only while the whole
 * text is selected; F2 puts the cursor into the text). Only visible rows are drawn, so thousands are no problem; then
 * every row is one line high.
 */
export function Table<Row>({
  label, columns, rows, rowKey, sortKey, sort: firstSort = null, onOpen, selected, tone, height, roomy = false, empty, goTo,
}: TableProps<Row>) {
  const { t, lang } = useI18n()
  const [sort, setSort] = usePreference<Sort>(sortKey && 'sort/' + sortKey, firstSort,
    v => v === null || (typeof v === 'object' && 'column' in v && typeof v.column === 'string'
      && 'down' in v && typeof v.down === 'boolean'))
  const ordered = useOrder(rows, rowKey, columns, sort, lang)
  const [active, setActive] = useState(0) // the row that Tab leads to
  const scroll = useRef<HTMLDivElement>(null)
  const view = useViewport(scroll)
  const focusAfter = useRef<{ row: number; column: number | null } | null>(null)
  const wentTo = useRef<TableProps<Row>['goTo']>(null)

  const { row: rowHeight, head: headHeight } = roomy ? ROOMY : HEIGHTS
  const windowed = ordered.length > DRAW_ALL
  const drawn = useMemo(
    () =>
      windowed
        ? visibleRows({ count: ordered.length, rowHeight, top: view.top, height: view.height, keep: active })
        : ordered.map((_, i) => i),
    [windowed, ordered, view, active, rowHeight],
  )

  // moving to a row that is not drawn yet: scroll first, focus once it exists
  const focusWanted = () => {
    const wanted = focusAfter.current
    const row = wanted && scroll.current?.querySelector<HTMLElement>(`tr[data-row="${wanted.row}"]`)
    if (!row) return
    focusAfter.current = null
    if (windowed) row.scrollIntoView({ block: 'nearest' }) // out from behind the totals, and the page itself along
    const cell = wanted.column === null ? row : row.children[wanted.column]?.querySelector<HTMLElement>(CONTROL)
    cell?.focus({ preventScroll: true })
  }
  useLayoutEffect(focusWanted)

  const moveTo = (row: number, column: number | null) => {
    const target = Math.max(0, Math.min(ordered.length - 1, row))
    const box = scroll.current
    if (box && windowed) {
      const top = target * rowHeight
      if (top < box.scrollTop) box.scrollTop = top
      else if (top + rowHeight + headHeight > box.scrollTop + box.clientHeight) {
        box.scrollTop = top + rowHeight + headHeight - box.clientHeight
      }
    } else box?.querySelector(`tr[data-row="${target}"]`)?.scrollIntoView({ block: 'nearest' })
    focusAfter.current = { row: target, column }
    setActive(target)
  }

  // looked at after every drawing, because the row may only appear a moment after it was asked for
  useEffect(() => {
    if (!goTo || goTo === wentTo.current) return
    const row = ordered.findIndex((r) => rowKey(r) === goTo.row)
    if (row < 0) return
    wentTo.current = goTo
    scroll.current?.scrollIntoView({ block: 'nearest' }) // the table itself may be further down the page
    // oxlint-disable-next-line react/set-state-in-effect -- the row may have to be drawn first, and only the scroll position tells
    moveTo(row, columns.findIndex((c) => c.key === goTo.column))
    focusWanted() // when it is the active row already, nothing is drawn again
  })

  const keys = (e: KeyboardEvent<HTMLTableSectionElement>) => {
    const target = e.target as HTMLElement
    const row = target.closest('tr')
    if (!row?.dataset.row) return
    const at = Number(row.dataset.row)
    if (target === row) {
      const page = Math.max(1, Math.floor(view.height / rowHeight) - 2)
      const to = { ArrowDown: at + 1, ArrowUp: at - 1, PageDown: at + page, PageUp: at - page, Home: 0, End: rows.length }[e.key]
      const current = ordered[at]
      if (to !== undefined) moveTo(to, null)
      else if (e.key === 'Enter' && current && onOpen) onOpen(current)
      else return
      e.preventDefault()
    } else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && leavesCell(target, e)) {
      const cells = [...row.children]
      const from = cells.findIndex((c) => c.contains(target))
      const ahead = e.key === 'ArrowLeft' ? cells.slice(0, from).toReversed() : cells.slice(from + 1)
      const next = ahead.map((c) => c.querySelector<HTMLElement>(CONTROL)).find(Boolean)
      if (!next) return
      e.preventDefault()
      next.focus()
      if (next instanceof HTMLInputElement) next.select()
    } else if (e.key === 'F2' && target instanceof HTMLInputElement && target.type === 'text') {
      target.setSelectionRange(target.value.length, target.value.length)
    } else if (target instanceof HTMLInputElement && target.type === 'text' && !e.altKey) {
      const step = e.key === 'ArrowUp' || (e.key === 'Enter' && e.shiftKey) ? -1 : e.key === 'ArrowDown' || e.key === 'Enter' ? 1 : 0
      const cell = target.closest('td')
      if (!step || !cell || at + step < 0 || at + step >= ordered.length) return
      e.preventDefault()
      moveTo(at + step, cell.cellIndex)
    }
  }

  const minWidth = columns.reduce((sum, c) => sum + (c.width ?? FREE_COLUMN), 0)
  const side = (c: Column<Row>) => (c.align && c.align !== 'left' ? css[c.align] : '')
  const feet = columns.some((c) => c.foot !== undefined)
  const rowsFocusable = Boolean(onOpen)

  return (
    <div
      ref={scroll}
      className={css.scroll}
      style={{ height, maxHeight: height === undefined ? '70vh' : undefined }}
      role="region"
      aria-label={label}
      // without focusable rows the area itself must be reachable, or it could not be scrolled by keyboard
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={rowsFocusable ? undefined : 0}
    >
      <table
        className={[css.table, windowed && css.fixed, roomy && css.roomy].filter(Boolean).join(' ')}
        style={{ minWidth, ['--row-height' as string]: `${rowHeight}px` } as CSSProperties}
        aria-label={label}
        aria-rowcount={ordered.length + 1}
      >
        <colgroup>
          {columns.map((c) => (
            <col key={c.key} style={{ width: c.width }} />
          ))}
        </colgroup>
        <thead>
          <tr aria-rowindex={1}>
            {columns.map((c) => (
              <HeadCell key={c.key} column={c} className={side(c)} sort={sort} onSort={setSort} />
            ))}
          </tr>
        </thead>
        {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- keys of the rows and inputs inside */}
        <tbody onKeyDown={keys}>
          {drawn.map((i, k) => {
            const row = ordered[i]
            if (row === undefined) return null
            const key = rowKey(row)
            const before = i - (drawn[k - 1] ?? -1) - 1
            const mark = tone?.(row)
            return (
              // the key keeps a row and what is being typed in it while others come and go around it
              <Fragment key={key}>
                {before > 0 && <Gap rows={before} rowHeight={rowHeight} columns={columns.length} />}
                <tr
                  data-row={i}
                  aria-rowindex={i + 2}
                  aria-selected={selected === undefined ? undefined : key === selected}
                  className={`${rowsFocusable ? css.active : ''} ${mark ? css[mark] : ''}`}
                  tabIndex={rowsFocusable ? (i === Math.min(active, ordered.length - 1) ? 0 : -1) : undefined}
                  onFocus={(e) => {
                    setActive(i)
                    uncover(e.target)
                  }}
                  onClick={onOpen && ((e) => !isControl(e.target) && onOpen(row))}
                >
                  {columns.map((c) => (
                    <td key={c.key} className={`${side(c)} ${c.control ? css.control : ''}`}>
                      {c.cell(row, i)}
                    </td>
                  ))}
                </tr>
              </Fragment>
            )
          })}
          {windowed && <Gap rows={ordered.length - 1 - (drawn.at(-1) ?? -1)} rowHeight={rowHeight} columns={columns.length} />}
        </tbody>
        {feet && rows.length > 0 && (
          <tfoot>
            <tr>
              {columns.map((c) => (
                <td key={c.key} className={side(c)}>
                  {c.foot}
                </td>
              ))}
            </tr>
          </tfoot>
        )}
      </table>
      {rows.length === 0 && <div className={css.empty}>{empty ?? t('table.empty')}</div>}
    </div>
  )
}

/** Left and right leave the cell unless the cursor stands in the middle of its text. */
function leavesCell(target: HTMLElement, e: KeyboardEvent): boolean {
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return false
  if (target instanceof HTMLSelectElement) return true
  if (!(target instanceof HTMLInputElement)) return false
  return target.type !== 'text' || (target.selectionStart === 0 && target.selectionEnd === target.value.length)
}

/**
 * Browsers bring a text field that gets the focus into view, but leave a list or a tick where it is while a part of it can
 * be seen, even under a column that stays in place. Not after a click: the cell would move away under the pointer.
 */
function uncover(target: HTMLElement) {
  if (!target.matches(CONTROL) || !target.matches(':focus-visible')) return
  if (target instanceof HTMLInputElement && target.type === 'text') return
  const cell = target.closest('td')
  if (cell && getComputedStyle(cell).position !== 'sticky') cell.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}

/** Links and buttons in a row do their own thing; a click on them does not open the row as well. */
function isControl(target: EventTarget): boolean {
  return target instanceof Element && target.closest('a, button, input, select, label, [popover]') !== null
}

function Gap({ rows, rowHeight, columns }: { rows: number; rowHeight: number; columns: number }) {
  if (rows <= 0) return null
  return (
    <tr aria-hidden="true">
      <td colSpan={columns} className={css.gap} style={{ height: rows * rowHeight }} />
    </tr>
  )
}

function HeadCell<Row>({ column, className, sort, onSort }: {
  column: Column<Row>
  className: string | undefined
  sort: Sort
  onSort: (sort: Sort) => void
}) {
  const { header, unit, hint, key } = column
  const down = sort?.column === key ? sort.down : null
  const text = (
    <>
      <span>
        {header} {unit && <span className={css.unit}>{unit}</span>}
      </span>
      {down !== null && <Icon name={down ? 'downward' : 'up'} size={12} />}
    </>
  )
  // first up, then down, then the order the rows came in
  const next: Sort = down === null ? { column: key, down: false } : down ? null : { column: key, down: true }
  const content = column.sort ? (
    <button type="button" className={css.head} onClick={() => onSort(next)}>
      {text}
    </button>
  ) : hint ? (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- so that the explanation can be reached by keyboard
    <span className={css.head} tabIndex={0}>
      {text}
    </span>
  ) : (
    <span className={css.head}>{text}</span>
  )
  return (
    <th scope="col" className={className} aria-sort={down === null ? undefined : down ? 'descending' : 'ascending'}>
      {hint ? <Tooltip text={hint}>{content}</Tooltip> : content}
    </th>
  )
}

function useOrder<Row>(
  rows: readonly Row[], rowKey: (row: Row) => string, columns: readonly Column<Row>[], sort: Sort, lang: Lang,
): readonly Row[] {
  const [last, setLast] = useState<{ sort: Sort; keys: string[]; signature: string } | null>(null)
  const value = columns.find((c) => c.key === sort?.column)?.sort
  if (!sort || !value) return rows
  const byKey = new Map(rows.map((row) => [rowKey(row), row]))
  const signature = [...byKey.keys()].join('\n')
  let keys = last?.sort === sort ? last.keys : null
  if (!keys || last?.signature !== signature) {
    keys = keys && keepOrder(keys, [...byKey.keys()])
    keys ??= rows.toSorted(compareBy(value, sort.down, lang)).map(rowKey)
    setLast({ sort, keys, signature })
  }
  return keys.map((key) => byKey.get(key)).filter((row) => row !== undefined)
}

/** Scroll position and height of the scrolling area. */
function useViewport(area: { current: HTMLElement | null }): { top: number; height: number } {
  const [view, setView] = useState({ top: 0, height: 800 })
  const read = useCallback(() => {
    const box = area.current
    if (!box) return
    setView((old) =>
      old.top === box.scrollTop && old.height === box.clientHeight ? old : { top: box.scrollTop, height: box.clientHeight },
    )
  }, [area])
  useEffect(() => {
    const box = area.current
    if (!box) return undefined
    const size = new ResizeObserver(read) // calls once at the start
    size.observe(box)
    box.addEventListener('scroll', read, { passive: true })
    return () => {
      size.disconnect()
      box.removeEventListener('scroll', read)
    }
  }, [area, read])
  return view
}
