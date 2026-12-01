import { useEffect, useRef, useState } from 'react'
import { Spinner } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { useDebouncedValue } from '@/lib/hooks'
import type { PDFDocumentProxy, PDFPageProxy } from '@/lib/pdfjs'

/** Space kept free around the slide, in CSS pixels (matches the `p-3` wrapper). */
const PADDING = 24
/** In the stacked layout, the slide may use up to this share of the screen height. */
const STACKED_MAX_HEIGHT = 0.6
/** Stay under the canvas size limits of phones and tablets (about 16 million pixels). */
const MAX_CANVAS_PIXELS = 16_000_000

type PdfCanvasProps = {
  doc: PDFDocumentProxy
  pageNumber: number
  /** 1 = fitted to the panel. 2 = twice that size. */
  zoom: number
  /**
   * "contain": fit the whole slide in the panel (side-by-side layout).
   * "width": fill the width, for the stacked layout where the page itself scrolls.
   */
  fit: 'contain' | 'width'
  label: string
}

/** Draws one PDF page, sharp on high-resolution screens, and redraws when the panel or zoom changes. */
export function PdfCanvas({ doc, pageNumber, zoom, fit, label }: PdfCanvasProps) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const holderRef = useRef<HTMLDivElement>(null)
  const [measured, setMeasured] = useState<{ width: number; height: number } | null>(null)
  const [loaded, setLoaded] = useState<{ number: number; page: PDFPageProxy } | null>(null)
  const [drawnPage, setDrawnPage] = useState<number | null>(null)
  const [failedPage, setFailedPage] = useState<number | null>(null)

  // Follow the size of the panel. Debounced so dragging a window edge doesn't redraw on every pixel.
  useEffect(() => {
    const element = viewportRef.current
    if (!element) return
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect
      if (!rect) return
      // Round down: half a pixel too many would be enough to show a scrollbar.
      const next = { width: Math.floor(rect.width), height: Math.floor(rect.height) }
      setMeasured((current) =>
        current && current.width === next.width && current.height === next.height ? current : next,
      )
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const settled = useDebouncedValue(measured, 120)
  const size = settled ?? measured
  const availableWidth = size ? Math.max(0, size.width - PADDING) : 0
  const availableHeight = size && fit === 'contain' ? Math.max(0, size.height - PADDING) : 0

  useEffect(() => {
    let cancelled = false
    doc.getPage(pageNumber).then(
      (page) => {
        if (!cancelled) setLoaded({ number: pageNumber, page })
      },
      () => {
        if (!cancelled) setFailedPage(pageNumber)
      },
    )
    return () => {
      cancelled = true
    }
  }, [doc, pageNumber])

  const page = loaded?.number === pageNumber ? loaded.page : null

  useEffect(() => {
    const holder = holderRef.current
    if (!page || !holder || availableWidth <= 0) return

    const base = page.getViewport({ scale: 1 })
    const fitScale =
      fit === 'contain' && availableHeight > 0
        ? Math.min(availableWidth / base.width, availableHeight / base.height)
        : // Stacked layout: fill the width, but never take much more than half the
          // screen height, so the explanation below stays within easy reach.
          Math.min(availableWidth / base.width, (window.innerHeight * STACKED_MAX_HEIGHT) / base.height)
    const cssScale = Math.max(0.05, fitScale * zoom)
    const cssWidth = Math.max(1, Math.floor(base.width * cssScale))
    const cssHeight = Math.max(1, Math.floor(base.height * cssScale))

    // Draw at the screen's real pixel density, within safe limits.
    const density = Math.min(window.devicePixelRatio || 1, 3)
    const outputScale = Math.min(density, Math.sqrt(MAX_CANVAS_PIXELS / (cssWidth * cssHeight)))
    const viewport = page.getViewport({ scale: cssScale * outputScale })

    // Draw on a fresh canvas and swap it in when finished, so the previous
    // slide stays visible meanwhile (no flicker) and renders never overlap.
    const canvas = document.createElement('canvas')
    canvas.width = Math.floor(viewport.width)
    canvas.height = Math.floor(viewport.height)
    canvas.style.width = `${cssWidth}px`
    canvas.style.height = `${cssHeight}px`
    canvas.style.display = 'block'

    let cancelled = false
    const task = page.render({ canvas, viewport })
    task.promise.then(
      () => {
        if (cancelled) return
        for (const old of Array.from(holder.children)) {
          if (old instanceof HTMLCanvasElement) old.width = old.height = 0 // release memory promptly
        }
        holder.replaceChildren(canvas)
        setDrawnPage(page.pageNumber)
        setFailedPage(null)
      },
      (error: unknown) => {
        if (cancelled || (error instanceof Error && error.name === 'RenderingCancelledException')) return
        setFailedPage(page.pageNumber)
      },
    )

    return () => {
      cancelled = true
      task.cancel()
      if (canvas.parentNode !== holder) canvas.width = canvas.height = 0
    }
  }, [page, availableWidth, availableHeight, zoom, fit])

  const failed = failedPage === pageNumber
  const drawing = !failed && drawnPage !== pageNumber

  return (
    <div
      ref={viewportRef}
      className={cn(
        'relative w-full scrollbar-thin',
        fit === 'contain' ? 'h-full overflow-auto' : 'min-h-[30vh] overflow-x-auto',
      )}
    >
      <div className="flex min-h-full w-max min-w-full p-3">
        <div
          ref={holderRef}
          role="img"
          aria-label={label}
          className={cn(
            'm-auto overflow-hidden rounded-md bg-white shadow-sm ring-1 ring-border transition-opacity',
            drawnPage === null && 'opacity-0',
            failed && 'hidden',
          )}
        />
      </div>

      {drawing && (
        <div className="pointer-events-none absolute inset-x-0 top-3 flex justify-center">
          <span className="rounded-full border border-border bg-surface px-3 py-1 shadow-sm">
            <Spinner label="Drawing slide…" />
          </span>
        </div>
      )}
      {failed && (
        <p role="alert" className="absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-muted-foreground">
          This slide couldn’t be drawn. Try another slide, or reload the page.
        </p>
      )}
    </div>
  )
}
