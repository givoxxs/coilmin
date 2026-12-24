import { useSyncExternalStore } from 'react'

let context: CanvasRenderingContext2D | null | undefined

export const LABEL_FONT = "500 12px 'IBM Plex Sans Condensed', 'Arial Narrow', sans-serif"
export const STRIP_FONT = LABEL_FONT.replace('500', '600')

/** Width of a text in pixels, for deciding whether a label fits. */
export function textWidth(text: string, font = LABEL_FONT): number {
  if (context === undefined) context = document.createElement('canvas').getContext('2d')
  if (!context) return text.length * Number.parseInt(/(\d+)px/.exec(font)?.[1] ?? '12', 10) * 0.55
  context.font = font
  return context.measureText(text).width
}

let fontsReady = false

/** Re-renders once the web fonts are there, because labels measured with a fallback font may not fit. */
export function useFontsReady(): boolean {
  return useSyncExternalStore(
    (changed) => {
      if (!fontsReady && document.fonts) {
        void document.fonts.ready.then(() => {
          fontsReady = true
          changed()
        })
      }
      return () => {}
    },
    () => fontsReady,
  )
}
