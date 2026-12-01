import { MessagesSquare, UploadCloud } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useSlides } from '@/api/queries'
import type { Lecture } from '@/api/types'
import { buttonClasses } from '@/components/ui/button'
import { EmptyState, PageContainer } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { isActiveStatus } from '@/lib/lecture'
import { coursePath } from '@/lib/routes'
import { slideQuestion, tutorPath } from '@/lib/tutor'
import { ExplanationPane } from '../viewer/ExplanationPane'
import { PdfPane } from '../viewer/PdfPane'
import { usePdfDocument } from '../viewer/usePdfDocument'
import { nextZoom } from '../viewer/zoom'

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

/** True when a key press should be left alone because the user is typing or a dialog is open. */
function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return (
    target.isContentEditable ||
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) ||
    document.querySelector('dialog[open]') !== null
  )
}

type SlidesTabProps = {
  lecture: Lecture
  /** Side by side when there is room for it, otherwise the explanation sits under the slide. */
  split: boolean
  /** Told which slide is showing, so the Slides tab can reopen there. */
  onSlideChange?: (slideNumber: number) => void
}

/**
 * Lecture tab: the original slide on the left, its explanation on the right.
 * The slide number is kept in the address (`?slide=N`), so a slide can be linked to.
 * Loaded on demand: it brings PDF.js and the maths renderer with it.
 */
export default function SlidesTab({ lecture, split, onSlideChange }: SlidesTabProps) {
  const lectureId = lecture.lecture_id
  const hasFile = lecture.status !== 'awaiting_upload'
  const pdf = usePdfDocument(lectureId, hasFile)
  const slidesQuery = useSlides(lectureId, hasFile)
  const [searchParams, setSearchParams] = useSearchParams()
  const [zoom, setZoom] = useState(1)
  const explanationRef = useRef<HTMLElement>(null)

  const slides = slidesQuery.data
  const slideByNumber = useMemo(() => new Map((slides ?? []).map((s) => [s.slide_number, s])), [slides])
  const readySlides = useMemo(() => new Set(slideByNumber.keys()), [slideByNumber])

  const numPages =
    pdf.status === 'ready' ? pdf.doc.numPages : Math.max(lecture.slide_count ?? 0, slideByNumber.size, 1)
  // Until the PDF has loaded we may not know how many slides there are, so
  // don't clamp a deep link like "?slide=12" down to 1 too early.
  const wanted = Number.parseInt(searchParams.get('slide') ?? '', 10)
  const page = clamp(Number.isFinite(wanted) ? wanted : 1, 1, pdf.status === 'ready' ? numPages : 9999)

  // The newest slide number, readable inside event handlers. Without it, two
  // quick key presses would both start from the same (old) slide.
  const pageRef = useRef(page)
  useEffect(() => {
    pageRef.current = page
    onSlideChange?.(page)
  }, [page, onSlideChange])

  const goToPage = useCallback(
    (target: number) => {
      const next = clamp(Math.round(target), 1, numPages)
      pageRef.current = next
      setSearchParams(
        (previous) => {
          const params = new URLSearchParams(previous)
          params.set('slide', String(next))
          return params
        },
        { replace: true },
      )
    },
    [numPages, setSearchParams],
  )
  const stepPage = useCallback((delta: number) => goToPage(pageRef.current + delta), [goToPage])

  // Keyboard: left/right arrows change slide, + and - zoom, 0 fits.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || isTypingTarget(event.target)) return
      switch (event.key) {
        case 'ArrowLeft':
          stepPage(-1)
          break
        case 'ArrowRight':
          stepPage(1)
          break
        case '+':
        case '=':
          setZoom((z) => nextZoom(z, 1))
          break
        case '-':
          setZoom((z) => nextZoom(z, -1))
          break
        case '0':
          setZoom(1)
          break
        default:
          return
      }
      event.preventDefault()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [stepPage])

  // A new slide: start reading its explanation from the top.
  useEffect(() => {
    explanationRef.current?.scrollTo({ top: 0 })
  }, [page])

  if (!hasFile) {
    return (
      <PageContainer>
        <EmptyState
          icon={UploadCloud}
          title="This lecture’s file hasn’t been uploaded"
          description="The upload didn’t finish. Delete this lecture in its course and upload the PDF again."
          action={
            <Link to={coursePath(lecture.course_id)} className={buttonClasses('primary', 'md')}>
              Back to the course
            </Link>
          }
        />
      </PageContainer>
    )
  }

  const processing = isActiveStatus(lecture.status)
  const slide = slideByNumber.get(page)

  return (
    <div className={cn('flex-1', split && 'grid min-h-0 grid-cols-[minmax(0,11fr)_minmax(0,10fr)]')}>
      <section
        aria-label="Original slides"
        className={cn('border-border bg-subtle', split ? 'min-h-0 border-r' : 'border-b')}
      >
        <PdfPane
          pdf={pdf}
          page={page}
          numPages={numPages}
          onPageChange={goToPage}
          onStep={stepPage}
          zoom={zoom}
          onZoomChange={setZoom}
          fit={split ? 'contain' : 'width'}
          readySlides={readySlides}
          processing={processing}
          slideTitle={slide?.title}
          slides={slideByNumber}
        />
      </section>
      <section
        ref={explanationRef}
        aria-label="Explanation of the current slide"
        className={cn('relative', split && 'min-h-0 overflow-y-auto')}
      >
        <ExplanationPane
          lecture={lecture}
          pageNumber={page}
          slide={slide}
          loading={slidesQuery.isLoading}
          error={slidesQuery.isError ? errorMessage(slidesQuery.error) : null}
          onRetry={() => slidesQuery.refetch()}
          onGoToSlide={goToPage}
          action={
            lecture.status === 'completed' && (
              <Link
                to={tutorPath(lecture.course_id, { lectureId, ask: slideQuestion(page) })}
                className={buttonClasses('ghost', 'sm', '-my-1 -mr-2 h-7 px-2')}
                aria-label={`Ask the tutor about slide ${page}`}
              >
                <MessagesSquare className="h-3.5 w-3.5" aria-hidden="true" />
                Ask about this slide
              </Link>
            )
          }
        />
      </section>
    </div>
  )
}
