import type { Band, Settings, Substitution } from '../../api/types'
import { gradeKey } from '../data/coverage'

const topOf = (b: Band) => b.max_thickness_mm ?? Infinity

/** Thinnest first, the open end last, as the engine wants them. */
export function sortBands(bands: readonly Band[]): Band[] {
  return bands.toSorted((a, b) => (topOf(a) === topOf(b) ? 0 : topOf(a) - topOf(b)))
}

/** The limits for a thickness; undefined when it is too thick for the line. */
export const bandFor = (bands: readonly Band[], thickness_mm: number): Band | undefined =>
  bands.find((b) => b.max_thickness_mm === null || thickness_mm <= b.max_thickness_mm)

/** A new row starts with the limits that count for its thickness until now. */
export function addBand(bands: readonly Band[], thickness_mm: number): Band[] {
  const like = bandFor(bands, thickness_mm) ?? bands.at(-1)
  return like ? sortBands([...bands, { ...like, max_thickness_mm: thickness_mm }]) : [...bands]
}

/** With a hair of tolerance, because 0.06 in typed twice need not be the same number of millimetres. */
export const hasTop = (bands: readonly Band[], thickness_mm: number): boolean =>
  bands.some((b) => b.max_thickness_mm !== null && Math.abs(b.max_thickness_mm - thickness_mm) < 1e-6)

export const widestTrim = ({ bands }: Settings): number => Math.max(...bands.map((b) => b.edge_trim_mm))

/** Both edges are cut as well, so there is one strip less than there are cuts. */
export const mostStrips = (band: Band): number => band.max_cuts - 1

/** The spelling of a grade does not matter, neither here nor in the search. */
export const sameSubstitution = (a: Substitution, b: Substitution): boolean =>
  gradeKey(a.order_grade) === gradeKey(b.order_grade) && gradeKey(a.coil_grade) === gradeKey(b.coil_grade)
