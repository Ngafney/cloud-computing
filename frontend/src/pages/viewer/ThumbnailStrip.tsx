import { memo, useCallback, useEffect, useRef, useState } from 'react'
import type { Slide, SlideKind } from '@/api/types'
import { cn } from '@/lib/cn'
import type { PDFDocumentProxy, RenderTask } from '@/lib/pdfjs'
import { isLowContentKind, slideKindOf, thumbnailHint } from './slideKind'

const THUMB_WIDTH = 112

type Schedule = <T>(job: () => Promise<T>) => Promise<T>

type ThumbnailStripProps = {
  doc: PDFDocumentProxy
  current: number
  onSelect: (pageNumber: number) => void
  /** Slides whose explanation is available. */
  readySlides: ReadonlySet<number>
  /** True while the lecture is still being processed. */
  processing: boolean
  /** The explained slides by number, to mark build slides and slides with nothing to study. */
  slides?: ReadonlyMap<number, Slide>
}

/** The row of small slide previews under the main slide. Previews are drawn only once scrolled into view. */
export function ThumbnailStrip({ doc, current, onSelect, readySlides, processing, slides }: ThumbnailStripProps) {
  const stripRef = useRef<HTMLDivElement>(null)

  // Draw thumbnails one after another, so they never compete with the main slide.
  const chain = useRef<Promise<unknown>>(Promise.resolve())
  const schedule = useCallback<Schedule>((job) => {
    const next = chain.current.then(job, job)
    chain.current = next.catch(() => undefined)
    return next
  }, [])

  // Keep the current slide's thumbnail in view, scrolling only the strip itself.
  useEffect(() => {
    const strip = stripRef.current
    const active = strip?.querySelector<HTMLElement>('[aria-current="true"]')
    if (!strip || !active) return
    const left = active.offsetLeft - strip.clientWidth / 2 + active.clientWidth / 2
    strip.scrollTo({ left: Math.max(0, left), behavior: 'smooth' })
  }, [current])

  const pages = Array.from({ length: doc.numPages }, (_, index) => index + 1)

  return (
    <div
      ref={stripRef}
      role="group"
      aria-label="Slide thumbnails"
      className="relative flex shrink-0 gap-2 overflow-x-auto border-t border-border bg-background px-3 py-2.5 scrollbar-thin"
    >
      {pages.map((pageNumber) => (
        <Thumbnail
          key={pageNumber}
          doc={doc}
          pageNumber={pageNumber}
          active={pageNumber === current}
          pending={processing && !readySlides.has(pageNumber)}
          kind={slideKindOf(slides?.get(pageNumber))}
          hint={thumbnailHint(slides?.get(pageNumber))}
          onSelect={onSelect}
          schedule={schedule}
        />
      ))}
    </div>
  )
}

type ThumbnailProps = {
  doc: PDFDocumentProxy
  pageNumber: number
  active: boolean
  pending: boolean
  kind: SlideKind
  /** A few words about the slide's kind ("builds on slide 3"), or "". */
  hint: string
  onSelect: (pageNumber: number) => void
  schedule: Schedule
}

const Thumbnail = memo(function Thumbnail({
  doc,
  pageNumber,
  active,
  pending,
  kind,
  hint,
  onSelect,
  schedule,
}: ThumbnailProps) {
  const buttonRef = useRef<HTMLButtonElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(false)
  const [drawn, setDrawn] = useState(false)
  const [aspectRatio, setAspectRatio] = useState(16 / 9)

  useEffect(() => {
    const button = buttonRef.current
    if (!button) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true)
          observer.disconnect()
        }
      },
      { rootMargin: '0px 300px' },
    )
    observer.observe(button)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!visible) return
    let cancelled = false
    let task: RenderTask | null = null

    schedule(async () => {
      if (cancelled) return
      const page = await doc.getPage(pageNumber)
      const canvas = canvasRef.current
      if (cancelled || !canvas) return
      const base = page.getViewport({ scale: 1 })
      const density = Math.min(window.devicePixelRatio || 1, 2)
      const viewport = page.getViewport({ scale: (THUMB_WIDTH * density) / base.width })
      canvas.width = Math.floor(viewport.width)
      canvas.height = Math.floor(viewport.height)
      setAspectRatio(base.width / base.height)
      task = page.render({ canvas, viewport })
      await task.promise
      if (!cancelled) setDrawn(true)
    }).catch(() => {
      // A thumbnail that fails to draw just stays blank. The main slide reports real problems.
    })

    return () => {
      cancelled = true
      task?.cancel()
    }
  }, [visible, doc, pageNumber, schedule])

  return (
    <button
      ref={buttonRef}
      type="button"
      onClick={() => onSelect(pageNumber)}
      aria-label={`Go to slide ${pageNumber}${hint ? ` (${hint})` : ''}${pending ? ' (explanation still in progress)' : ''}`}
      title={hint ? `Slide ${pageNumber}: ${hint}` : undefined}
      aria-current={active ? 'true' : undefined}
      className="group shrink-0 rounded-md text-center"
      style={{ width: THUMB_WIDTH }}
    >
      <span
        className={cn(
          'relative block overflow-hidden rounded-md bg-white ring-1 transition-shadow',
          active ? 'ring-2 ring-primary' : 'ring-border group-hover:ring-border-strong',
        )}
        style={{ aspectRatio }}
      >
        <canvas
          ref={canvasRef}
          aria-hidden="true"
          className={cn(
            'h-full w-full transition-opacity',
            // Slides with nothing to study are a little paler, so the eye skips them.
            !drawn ? 'opacity-0' : isLowContentKind(kind) && !active ? 'opacity-60' : 'opacity-100',
          )}
        />
        {!drawn && <span className="absolute inset-0 animate-pulse bg-muted" aria-hidden="true" />}
        {kind === 'incremental' && (
          // A small "+": this slide adds to the one before it. Fixed colours, because the
          // thumbnail is a picture of a (usually white) slide in both the light and dark theme.
          <span
            className="absolute bottom-1 left-1 flex h-3.5 w-3.5 items-center justify-center rounded-sm bg-black/60 text-[10px] font-bold leading-none text-white ring-1 ring-white/70"
            aria-hidden="true"
          >
            +
          </span>
        )}
        {pending && (
          <span
            className="absolute right-1 top-1 h-2 w-2 animate-pulse rounded-full bg-primary ring-2 ring-white"
            aria-hidden="true"
          />
        )}
      </span>
      <span
        className={cn(
          'mt-1 block text-[11px] tabular-nums',
          active ? 'font-semibold text-foreground' : 'text-muted-foreground',
        )}
      >
        {pageNumber}
      </span>
    </button>
  )
})
