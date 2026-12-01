import { ChevronRight, MoreHorizontal, Pencil, SearchX, Trash2 } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, Navigate, NavLink, useLocation, useNavigate, useParams } from 'react-router-dom'
import { errorMessage, isNotFound } from '@/api/errors'
import { useCourse, useLecture } from '@/api/queries'
import { DeleteLectureDialog } from '@/components/lecture/DeleteLectureDialog'
import { LectureStatusBadge } from '@/components/lecture/LectureStatus'
import { RenameLectureDialog } from '@/components/lecture/RenameLectureDialog'
import { Button, buttonClasses } from '@/components/ui/button'
import { Menu } from '@/components/ui/menu'
import { Callout, EmptyState, PageContainer, Progress, Skeleton, SkeletonText, Spinner } from '@/components/ui/primitives'
import { useUploadForLecture } from '@/features/uploads'
import { useLiveLecture } from '@/features/useLiveLecture'
import { cn } from '@/lib/cn'
import { useDocumentTitle, useElementWidth } from '@/lib/hooks'
import { isActiveStatus, progressLabel, progressPercent, queueSentence } from '@/lib/lecture'
import { coursePath, LECTURE_TABS, lecturePath, lectureTabFromParam, type LectureTab } from '@/lib/routes'
import { LectureNotReady } from './lecture/LectureNotReady'

// Each tab is loaded on demand: Slides brings PDF.js, the others the Markdown and maths renderer.
const SlidesTab = lazy(() => import('./lecture/SlidesTab'))
const GuideTab = lazy(() => import('./lecture/GuideTab'))
const FlashcardsTab = lazy(() => import('./lecture/FlashcardsTab'))
const QuizTab = lazy(() => import('./lecture/QuizTab'))
const TutorTab = lazy(() => import('./lecture/TutorTab'))

/**
 * The slide and its explanation sit side by side when the page is at least
 * this wide (in CSS pixels). Narrower than that, they are stacked. This depends
 * on the space actually available, so collapsing the sidebar can bring the
 * split view back on a small laptop.
 */
const SPLIT_MIN_WIDTH = 860

/**
 * Everything about one lecture, in one place: its slides with explanations,
 * study guide, flashcards, quizzes and the tutor. The tab is part of the
 * address (`/lectures/:id/flashcards`); `/lectures/:id` is the Slides tab.
 */
export default function LecturePage() {
  const { lectureId, tab: tabParam } = useParams<{ lectureId: string; tab?: string }>()
  const location = useLocation()
  const tab = lectureTabFromParam(tabParam)

  if (!lectureId) return <Navigate to="/courses" replace />
  // "/lectures/:id/slides" and tabs that don't exist: the lecture's own address, keeping "?slide=N".
  if (tab === null || tabParam === 'slides') {
    return <Navigate to={{ pathname: lecturePath(lectureId), search: location.search }} replace />
  }
  // A new key per lecture: the slide, zoom and anything typed never carry over to another lecture.
  return <LectureView key={lectureId} lectureId={lectureId} tab={tab} />
}

function LectureView({ lectureId, tab }: { lectureId: string; tab: LectureTab }) {
  const navigate = useNavigate()
  const lectureQuery = useLecture(lectureId)
  const lecture = useLiveLecture(lectureQuery.data)
  const upload = useUploadForLecture(lectureId)
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const { course } = useCourse(lecture?.course_id)
  const [frameRef, frameWidth] = useElementWidth()
  // Where the Slides tab was left, so coming back from another tab returns to the same slide.
  const [lastSlide, setLastSlide] = useState(1)
  const tabsRef = useRef<HTMLElement>(null)
  const tabLabel = LECTURE_TABS.find((item) => item.slug === tab)?.label
  useDocumentTitle(lecture ? (tab === 'slides' ? lecture.title : `${tabLabel} · ${lecture.title}`) : 'Lecture')

  // On a narrow screen the tabs scroll sideways: keep the current one in view.
  const loaded = !!lecture
  useEffect(() => {
    if (!loaded) return
    const current = tabsRef.current?.querySelector<HTMLElement>('[aria-current="page"]')
    current?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [tab, loaded])

  if (lectureQuery.isLoading) {
    return (
      <PageContainer>
        <div aria-busy="true" aria-label="Loading lecture">
          <Skeleton className="h-4 w-72 max-w-full" />
          <Skeleton className="mt-5 h-8 w-96 max-w-full" />
          <div className="mt-8 grid gap-6 lg:grid-cols-2">
            <Skeleton className="aspect-video w-full rounded-lg" />
            <SkeletonText lines={8} />
          </div>
        </div>
      </PageContainer>
    )
  }

  if (lectureQuery.isError || !lecture) {
    return (
      <PageContainer>
        {isNotFound(lectureQuery.error) ? (
          <EmptyState
            icon={SearchX}
            title="Lecture not found"
            description="It may have been deleted, or the link is wrong."
            action={
              <Link to="/courses" className={buttonClasses('primary', 'md')}>
                Go to Courses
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

  const processing = isActiveStatus(lecture.status)
  const ready = lecture.status === 'completed'
  // Flashcards and quizzes can be asked for early: they start when the lecture is ready.
  const canAskEarly = processing && (tab === 'flashcards' || tab === 'quiz')
  const split = tab === 'slides' && (frameWidth ?? window.innerWidth) >= SPLIT_MIN_WIDTH

  return (
    <div ref={frameRef} className={cn('flex min-h-full flex-col', split && 'h-full')}>
      <header className="shrink-0 bg-background lg:sticky lg:top-0 lg:z-10">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 pt-3 sm:px-6">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <nav aria-label="Breadcrumb" className="min-w-0">
              <ol className="flex min-w-0 items-center gap-1.5 text-sm">
                <li className="min-w-0 max-w-[45%] shrink-0">
                  <Link
                    to={coursePath(lecture.course_id)}
                    className="block truncate rounded text-muted-foreground hover:text-foreground hover:underline"
                  >
                    {course?.name ?? 'Course'}
                  </Link>
                </li>
                <li aria-hidden="true" className="shrink-0 text-subtle-foreground">
                  <ChevronRight className="h-3.5 w-3.5" />
                </li>
                <li className="min-w-0" aria-current="page">
                  <h1 className="truncate font-semibold tracking-tight text-foreground">{lecture.title}</h1>
                </li>
              </ol>
            </nav>
            <LectureStatusBadge lecture={lecture} upload={upload} />
            <Menu
              label="More actions for this lecture"
              className="shrink-0"
              items={[
                { label: 'Rename', icon: Pencil, onSelect: () => setRenaming(true) },
                { label: 'Delete', icon: Trash2, danger: true, onSelect: () => setDeleting(true) },
              ]}
            >
              <MoreHorizontal className="h-[18px] w-[18px]" aria-hidden="true" />
            </Menu>
          </div>

          {/* On the other tabs the "not ready yet" card shows the same progress, in the middle of the page. */}
          {processing && tab === 'slides' && lecture.status === 'queued' && (
            <p className="w-full text-xs text-muted-foreground sm:w-72" aria-live="polite">
              {queueSentence(lecture.queue_position)}
            </p>
          )}
          {processing && tab === 'slides' && lecture.status !== 'queued' && (
            <div className="w-full space-y-1 sm:w-64">
              <Progress value={progressPercent(lecture)} label={progressLabel(lecture)} />
              <p className="truncate text-xs text-muted-foreground" aria-live="polite">
                {progressLabel(lecture)}…
              </p>
            </div>
          )}
        </div>

        {/* The line under the tabs is drawn by the list, so the current tab's marker can sit on top of it. */}
        <nav ref={tabsRef} aria-label="Lecture sections" className="mt-1.5 overflow-x-auto overflow-y-hidden scrollbar-none">
          <ul className="flex w-max min-w-full gap-1 border-b border-border px-4 sm:px-6">
            {LECTURE_TABS.map(({ slug, label }) => (
              <li key={slug}>
                <NavLink
                  to={lecturePath(lectureId, slug, slug === 'slides' && lastSlide > 1 ? { slide: lastSlide } : {})}
                  end
                  className={({ isActive }) =>
                    cn(
                      '-mb-px inline-flex h-10 items-center rounded-t-md border-b-2 px-3 text-sm font-medium transition-colors',
                      'focus-visible:-outline-offset-2',
                      isActive
                        ? 'border-primary text-foreground'
                        : 'border-transparent text-muted-foreground hover:border-border-strong hover:text-foreground',
                    )
                  }
                >
                  {label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>

      <Suspense
        fallback={
          <div className="flex min-h-[40vh] flex-1 items-center justify-center">
            <Spinner label="Loading…" />
          </div>
        }
      >
        {tab === 'slides' ? (
          <SlidesTab lecture={lecture} split={split} onSlideChange={setLastSlide} />
        ) : (
          <div className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-8 sm:py-8">
            {!ready && !canAskEarly ? (
              <LectureNotReady lecture={lecture} tab={tab} />
            ) : tab === 'guide' ? (
              <GuideTab lecture={lecture} />
            ) : tab === 'flashcards' ? (
              <FlashcardsTab lecture={lecture} />
            ) : tab === 'quiz' ? (
              <QuizTab lecture={lecture} />
            ) : (
              <TutorTab lecture={lecture} />
            )}
          </div>
        )}
      </Suspense>

      <RenameLectureDialog lecture={renaming ? lecture : null} onClose={() => setRenaming(false)} />
      <DeleteLectureDialog
        lecture={deleting ? lecture : null}
        onClose={() => setDeleting(false)}
        onDeleted={() => navigate(coursePath(lecture.course_id), { replace: true })}
      />
    </div>
  )
}
