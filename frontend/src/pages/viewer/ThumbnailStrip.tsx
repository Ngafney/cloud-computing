import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { cn } from '@/lib/cn'
import type { PDFDocumentProxy, RenderTask } from '@/lib/pdfjs'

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
}

/** The row of small slide previews under the main slide. Previews are drawn only once scrolled into view. */
export function ThumbnailStrip({ doc, current, onSelect, readySlides, processing }: ThumbnailStripProps) {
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
  onSelect: (pageNumber: number) => void
  schedule: Schedule
}

const Thumbnail = memo(function Thumbnail({ doc, pageNumber, active, pending, onSelect, schedule }: ThumbnailProps) {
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
      aria-label={`Go to slide ${pageNumber}${pending ? ' (explanation still in progress)' : ''}`}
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
          className={cn('h-full w-full transition-opacity', drawn ? 'opacity-100' : 'opacity-0')}
        />
        {!drawn && <span className="absolute inset-0 animate-pulse bg-muted" aria-hidden="true" />}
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
