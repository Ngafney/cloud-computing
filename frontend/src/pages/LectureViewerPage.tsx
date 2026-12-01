import { ArrowLeft, BookOpenText, MessagesSquare, SearchX, UploadCloud } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { errorMessage, isNotFound } from '@/api/errors'
import { useCourse, useLecture, useSlides } from '@/api/queries'
import { LectureStatusBadge } from '@/components/lecture/LectureStatus'
import { Button, buttonClasses } from '@/components/ui/button'
import { Callout, EmptyState, PageContainer, Progress, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { useLiveLecture } from '@/features/useLiveLecture'
import { cn } from '@/lib/cn'
import { useDocumentTitle, useElementWidth } from '@/lib/hooks'
import { isActiveStatus, progressLabel, progressPercent } from '@/lib/lecture'
import { slideQuestion, tutorPath } from '@/lib/tutor'
import { ExplanationPane } from './viewer/ExplanationPane'
import { PdfPane } from './viewer/PdfPane'
import { usePdfDocument } from './viewer/usePdfDocument'
import { nextZoom } from './viewer/zoom'

/**
 * The two panels sit side by side when the viewer itself is at least this
 * wide (in CSS pixels). Narrower than that, they are stacked. This depends on
 * the space actually available, so collapsing the sidebar can bring the split
 * view back on a small laptop.
 */
const SPLIT_MIN_WIDTH = 860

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

/** Split-screen lecture viewer: the original slide on the left, its explanation on the right. */
export default function LectureViewerPage() {
  const { lectureId } = useParams<{ lectureId: string }>()
  const lectureQuery = useLecture(lectureId)
  const lecture = useLiveLecture(lectureQuery.data)
  const { course } = useCourse(lecture?.course_id)
  const hasFile = !!lecture && lecture.status !== 'awaiting_upload'
  const pdf = usePdfDocument(lectureId, hasFile)
  const slidesQuery = useSlides(lectureId, hasFile)
  const [searchParams, setSearchParams] = useSearchParams()
  const [zoom, setZoom] = useState(1)
  const [viewerRef, viewerWidth] = useElementWidth()
  const split = (viewerWidth ?? window.innerWidth) >= SPLIT_MIN_WIDTH
  const explanationRef = useRef<HTMLElement>(null)
  useDocumentTitle(lecture?.title ?? 'Lecture')

  const slides = slidesQuery.data
  const slideByNumber = useMemo(() => new Map((slides ?? []).map((s) => [s.slide_number, s])), [slides])
  const readySlides = useMemo(() => new Set(slideByNumber.keys()), [slideByNumber])

  const numPages =
    pdf.status === 'ready' ? pdf.doc.numPages : Math.max(lecture?.slide_count ?? 0, slideByNumber.size, 1)
  // Until the PDF has loaded we may not know how many slides there are, so
  // don't clamp a deep link like "?slide=12" down to 1 too early.
  const wanted = Number.parseInt(searchParams.get('slide') ?? '', 10)
  const page = clamp(Number.isFinite(wanted) ? wanted : 1, 1, pdf.status === 'ready' ? numPages : 9999)

  // The newest slide number, readable inside event handlers. Without it, two
  // quick key presses would both start from the same (old) slide.
  const pageRef = useRef(page)
  useEffect(() => {
    pageRef.current = page
  }, [page])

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

  if (lectureQuery.isLoading) {
    return (
      <PageContainer>
        <div aria-busy="true" aria-label="Loading lecture">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="mt-3 h-7 w-96 max-w-full" />
          <div className="mt-8 grid gap-6 lg:grid-cols-2">
            <Skeleton className="aspect-video w-full rounded-lg" />
            <SkeletonText lines={8} />
          </div>
        </div>
      </PageContainer>
    )
  }

  if (lectureQuery.isError || !lecture) {
    const missing = isNotFound(lectureQuery.error)
    return (
      <PageContainer>
        {missing ? (
          <EmptyState
            icon={SearchX}
            title="Lecture not found"
            description="It may have been deleted, or the link is wrong."
            action={
              <Link to="/courses" className={buttonClasses('primary', 'md')}>
                Go to My Courses
              </Link>
            }
          />
        ) : (
          <Callout
            tone="danger"
            title="We couldn’t load this lecture"
            action={
              <Button variant="secondary" size="sm" onClick={() => lectureQuery.refetch()}>
                Try again
              </Button>
            }
          >
            {errorMessage(lectureQuery.error)}
          </Callout>
        )}
      </PageContainer>
    )
  }

  const coursePath = `/courses/${lecture.course_id}`
  const processing = isActiveStatus(lecture.status)
  const slide = slideByNumber.get(page)

  return (
    <div ref={viewerRef} className={cn('flex min-h-full flex-col', split && 'h-full')}>
      <header className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-4 py-2.5">
        <div className="min-w-0 flex-1">
          <Link
            to={`${coursePath}/lectures`}
            className="inline-flex max-w-full items-center gap-1 rounded text-[13px] text-muted-foreground hover:text-foreground hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">{course?.name ?? 'Back to course'}</span>
          </Link>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h1 className="min-w-0 truncate text-base font-semibold tracking-tight text-foreground">
              {lecture.title}
            </h1>
            <LectureStatusBadge lecture={lecture} />
          </div>
        </div>

        {processing && (
          <div className="w-full max-w-[15rem] space-y-1 sm:w-60">
            <Progress value={progressPercent(lecture)} label={progressLabel(lecture)} />
            <p className="truncate text-xs text-muted-foreground" aria-live="polite">
              {progressLabel(lecture)}…
            </p>
          </div>
        )}

        {lecture.status === 'completed' && (
          <Link
            to={tutorPath(lecture.course_id, { lectureId: lecture.lecture_id, ask: slideQuestion(page) })}
            className={buttonClasses('secondary', 'sm')}
            aria-label={`Ask the tutor about slide ${page}`}
            title="Ask the tutor about this slide"
          >
            <MessagesSquare className="h-4 w-4" aria-hidden="true" />
            <span>
              Ask the tutor<span className="hidden xl:inline"> about this slide</span>
            </span>
          </Link>
        )}

        {lecture.status === 'completed' && (
          <Link
            to={`${coursePath}/study-guide?lecture=${lecture.lecture_id}`}
            className={buttonClasses('secondary', 'sm')}
          >
            <BookOpenText className="h-4 w-4" aria-hidden="true" />
            Study guide
          </Link>
        )}
      </header>

      {!hasFile ? (
        <PageContainer>
          <EmptyState
            icon={UploadCloud}
            title="This lecture’s file hasn’t been uploaded"
            description="The upload didn’t finish. Delete this lecture on the Lectures tab and upload the PDF again."
            action={
              <Link to={`${coursePath}/lectures`} className={buttonClasses('primary', 'md')}>
                Go to Lectures
              </Link>
            }
          />
        </PageContainer>
      ) : (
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
            />
          </section>
        </div>
      )}
    </div>
  )
}
