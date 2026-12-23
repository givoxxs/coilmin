import type { Piece, PieceKind, ViewRun } from '../api/types'

/** Neighbouring pieces of the same order, or one edge, leftover or scrap strip. */
export type CoilGroup = {
  kind: PieceKind
  order: string | null
  count: number
  width_mm: number // of one piece
  from_mm: number
  to_mm: number
  coil_kg: number | null // one finished strip coil
  pieces: Piece[]
}

export function groupPieces(pieces: readonly Piece[]): CoilGroup[] {
  const groups: CoilGroup[] = []
  for (const p of pieces) {
    const last = groups.at(-1)
    if (last && p.kind === 'strip' && last.kind === 'strip' && last.order === p.order) {
      last.count += 1
      last.to_mm = p.to_mm
      last.pieces.push(p)
    } else {
      groups.push({
        kind: p.kind,
        order: p.order ?? null,
        count: 1,
        width_mm: p.width_mm,
        from_mm: p.from_mm,
        to_mm: p.to_mm,
        coil_kg: p.coil_kg ?? null,
        pieces: [p],
      })
    }
  }
  return groups
}

/** Share of the coil's length this run uses, 0 to 1. */
export function usedShare(run: Pick<ViewRun, 'consumed_kg' | 'coil_kg' | 'whole'>): number {
  return run.whole || run.coil_kg <= 0 ? 1 : Math.min(1, run.consumed_kg / run.coil_kg)
}
