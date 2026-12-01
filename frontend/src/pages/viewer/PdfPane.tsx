import { ChevronLeft, ChevronRight, Maximize, ZoomIn, ZoomOut } from 'lucide-react'
import type { FormEvent } from 'react'
import type { Slide } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Callout, Progress, Skeleton } from '@/components/ui/primitives'
import { PdfCanvas } from './PdfCanvas'
import { ThumbnailStrip } from './ThumbnailStrip'
import type { PdfState } from './usePdfDocument'
import { MAX_ZOOM, MIN_ZOOM, nextZoom } from './zoom'

type PdfPaneProps = {
  pdf: PdfState & { retry: () => void }
  page: number
  numPages: number
  onPageChange: (pageNumber: number) => void
  /** Move forwards (1) or backwards (-1) by one slide. */
  onStep: (delta: 1 | -1) => void
  zoom: number
  onZoomChange: (zoom: number) => void
  /** "contain" on wide screens, "width" when the panels are stacked. */
  fit: 'contain' | 'width'
  readySlides: ReadonlySet<number>
  processing: boolean
  slideTitle?: string
  /** The explained slides by number, so thumbnails can mark build and filler slides. */
  slides?: ReadonlyMap<number, Slide>
}

/** The left half of the viewer: the original slide with paging, zoom and thumbnails. */
export function PdfPane({
  pdf,
  page,
  numPages,
  onPageChange,
  onStep,
  zoom,
  onZoomChange,
  fit,
  readySlides,
  processing,
  slideTitle,
  slides,
}: PdfPaneProps) {
  const ready = pdf.status === 'ready'

  const onJump = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const input = event.currentTarget.elements.namedItem('slide') as HTMLInputElement | null
    const wanted = Number.parseInt(input?.value ?? '', 10)
    if (Number.isFinite(wanted)) onPageChange(wanted)
    else if (input) input.value = String(page)
    input?.blur()
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div
        role="toolbar"
        aria-label="Slide controls"
        className="flex shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border-b border-border bg-background px-3 py-1.5"
      >
        <div className="flex items-center gap-1">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onStep(-1)}
            disabled={!ready || page <= 1}
            aria-label="Previous slide"
            title="Previous slide (left arrow key)"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </Button>
          <form onSubmit={onJump} className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
            <label htmlFor="viewer-slide-number" className="sr-only">
              Slide number
            </label>
            <input
              // Remount when the slide changes so the box always shows the current number.
              key={page}
              id="viewer-slide-number"
              name="slide"
              type="text"
              inputMode="numeric"
              pattern="[0-9]*"
              defaultValue={page}
              disabled={!ready}
              onBlur={(event) => {
                const wanted = Number.parseInt(event.target.value, 10)
                if (Number.isFinite(wanted) && wanted !== page) onPageChange(wanted)
                else event.target.value = String(page)
              }}
              onFocus={(event) => event.target.select()}
              className="h-7 w-11 rounded-md border border-border-strong/70 bg-surface text-center text-[13px] tabular-nums text-foreground"
            />
            <span className="tabular-nums" aria-label={`of ${numPages} slides`}>
              / {numPages}
            </span>
          </form>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onStep(1)}
            disabled={!ready || page >= numPages}
            aria-label="Next slide"
            title="Next slide (right arrow key)"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>

        <div className="flex items-center gap-0.5">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onZoomChange(nextZoom(zoom, -1))}
            disabled={!ready || zoom <= MIN_ZOOM}
            aria-label="Zoom out"
            title="Zoom out"
          >
            <ZoomOut className="h-4 w-4" aria-hidden="true" />
          </Button>
          <span className="w-12 text-center text-[13px] tabular-nums text-muted-foreground" aria-live="polite">
            {Math.round(zoom * 100)}%
          </span>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onZoomChange(nextZoom(zoom, 1))}
            disabled={!ready || zoom >= MAX_ZOOM}
            aria-label="Zoom in"
            title="Zoom in"
          >
            <ZoomIn className="h-4 w-4" aria-hidden="true" />
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onZoomChange(1)}
            disabled={!ready || zoom === 1}
            title="Fit the slide to the panel"
            className="ml-1 px-2"
          >
            <Maximize className="h-3.5 w-3.5" aria-hidden="true" />
            Fit
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1">
        {pdf.status === 'loading' && (
          <div className="flex h-full min-h-[40vh] flex-col items-center justify-center gap-4 p-6" aria-busy="true">
            <Skeleton className="aspect-video w-full max-w-xl rounded-md" />
            <div className="w-full max-w-xs space-y-1.5 text-center">
              <Progress
                value={pdf.progress === null ? null : pdf.progress * 100}
                label="Downloading the slides"
              />
              <p className="text-[13px] text-muted-foreground">Loading the slides…</p>
            </div>
          </div>
        )}
        {pdf.status === 'error' && (
          <div className="flex h-full min-h-[30vh] items-center justify-center p-6">
            <Callout
              tone="danger"
              title="We couldn’t show the slides"
              className="max-w-md"
              action={
                <Button variant="secondary" size="sm" onClick={pdf.retry}>
                  Try again
                </Button>
              }
            >
              {pdf.message}
            </Callout>
          </div>
        )}
        {pdf.status === 'ready' && (
          <PdfCanvas
            doc={pdf.doc}
            pageNumber={page}
            zoom={zoom}
            fit={fit}
            label={`Slide ${page} of ${numPages}${slideTitle ? `: ${slideTitle}` : ''}`}
          />
        )}
      </div>

      {pdf.status === 'ready' && (
        <ThumbnailStrip
          doc={pdf.doc}
          current={page}
          onSelect={onPageChange}
          readySlides={readySlides}
          processing={processing}
          slides={slides}
        />
      )}
    </div>
  )
}
