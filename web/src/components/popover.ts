type Box = { left: number; top: number; right: number; bottom: number }

const EDGE = 8 // distance to keep from the edge of the window

/** Puts an open popover next to its anchor: on the wished side if there is room, never outside the window. */
export function placeNear(
  popup: HTMLElement,
  anchor: Box,
  { side = 'below', align = 'start', distance = 4 }: { side?: 'above' | 'below'; align?: 'start' | 'center' | 'end'; distance?: number },
): void {
  const { offsetWidth: width, offsetHeight: height } = popup
  const above = anchor.top - distance - height
  const below = anchor.bottom + distance
  const fitsBelow = below + height <= innerHeight - EDGE
  const top = side === 'below' ? (fitsBelow || above < EDGE ? below : above) : above >= EDGE || !fitsBelow ? above : below
  const wished =
    align === 'start'
      ? anchor.left
      : align === 'end'
        ? anchor.right - width
        : (anchor.left + anchor.right) / 2 - width / 2
  popup.style.left = `${Math.round(Math.max(EDGE, Math.min(wished, innerWidth - width - EDGE)))}px`
  popup.style.top = `${Math.round(Math.max(EDGE, top))}px`
}
