/** Zoom levels for the slide viewer. 1 means "fitted to the panel". */
export const ZOOM_STEPS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 2.5, 3, 4] as const

export const MIN_ZOOM: number = ZOOM_STEPS[0]
export const MAX_ZOOM: number = ZOOM_STEPS[ZOOM_STEPS.length - 1]!

/** The next zoom level up (1) or down (-1). Stays put at either end. */
export function nextZoom(zoom: number, direction: 1 | -1): number {
  if (direction === 1) return ZOOM_STEPS.find((step) => step > zoom + 0.001) ?? zoom
  return [...ZOOM_STEPS].reverse().find((step) => step < zoom - 0.001) ?? zoom
}
