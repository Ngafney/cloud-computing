import { ChevronRight, Pencil, SearchX, Trash2 } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import { Link, Navigate, NavLink, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourse } from '@/api/queries'
import { CourseFormDialog } from '@/components/course/CourseFormDialog'
import { DeleteCourseDialog } from '@/components/course/DeleteCourseDialog'
import { Button, buttonClasses } from '@/components/ui/button'
import { Callout, EmptyState, PageContainer, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { useDocumentTitle } from '@/lib/hooks'
import { LecturesTab } from './course/LecturesTab'
import { OverviewTab } from './course/OverviewTab'

// Loaded on demand: it brings the Markdown and maths renderer with it.
const StudyGuideTab = lazy(() => import('./course/StudyGuideTab'))
const TutorTab = lazy(() => import('./course/TutorTab'))
// Loaded on demand for the same reason.
const FlashcardsTab = lazy(() => import('./course/FlashcardsTab'))
const QuizTab = lazy(() => import('./course/QuizTab'))

const TABS = [
  { slug: 'overview', label: 'Overview' },
  { slug: 'lectures', label: 'Lectures' },
  { slug: 'study-guide', label: 'Study Guide' },
  { slug: 'flashcards', label: 'Flashcards' },
  { slug: 'quiz', label: 'Practice Quiz' },
  { slug: 'tutor', label: 'AI Tutor' },
] as const

type TabSlug = (typeof TABS)[number]['slug']

function isTab(value: string | undefined): value is TabSlug {
  return TABS.some((tab) => tab.slug === value)
}

export default function CoursePage() {
  const { courseId, tab } = useParams<{ courseId: string; tab?: string }>()
  const navigate = useNavigate()
  const { course, isLoading, error, notFound, refetch } = useCourse(courseId)
  const [editOpen, setEditOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  useDocumentTitle(course?.name ?? 'Course')

  if (!courseId) return <Navigate to="/courses" replace />
  if (!isTab(tab)) return <Navigate to={`/courses/${courseId}/overview`} replace />

  if (isLoading) {
    return (
      <PageContainer>
        <div aria-busy="true" aria-label="Loading course">
          <Skeleton className="h-3.5 w-32" />
          <Skeleton className="mt-4 h-7 w-72 max-w-full" />
          <Skeleton className="mt-3 h-4 w-96 max-w-full" />
          <Skeleton className="mt-8 h-9 w-full" />
          <SkeletonText lines={4} className="mt-8" />
        </div>
      </PageContainer>
    )
  }

  if (error) {
    return (
      <PageContainer>
        <Callout
          tone="danger"
          title="We couldn’t load this course"
          action={
            <Button variant="secondary" size="sm" onClick={() => refetch()}>
              Try again
            </Button>
          }
        >
          {errorMessage(error)}
        </Callout>
      </PageContainer>
    )
  }

  if (notFound || !course) {
    return (
      <PageContainer>
        <EmptyState
          icon={SearchX}
          title="Course not found"
          description="It may have been deleted, or the link is wrong."
          action={
            <Link to="/courses" className={buttonClasses('primary', 'md')}>
              Go to My Courses
            </Link>
          }
        />
      </PageContainer>
    )
  }

  return (
    <PageContainer>
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-[13px] text-muted-foreground">
        <Link to="/courses" className="rounded hover:text-foreground hover:underline">
          My Courses
        </Link>
        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="truncate text-foreground" aria-current="page">
          {course.name}
        </span>
      </nav>

      <div className="mt-3 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">{course.name}</h1>
          {course.description && (
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{course.description}</p>
          )}
        </div>
        <div className="flex shrink-0 gap-1.5">
          <Button variant="secondary" size="sm" onClick={() => setEditOpen(true)}>
            <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
            Rename
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setDeleteOpen(true)}
            aria-label="Delete course"
            title="Delete course"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>
      </div>

      <nav
        aria-label="Course sections"
        className="-mx-4 mt-6 overflow-x-auto overflow-y-hidden px-4 scrollbar-thin sm:mx-0 sm:px-0"
      >
        <ul className="flex min-w-max gap-1 border-b border-border">
          {TABS.map(({ slug, label }) => (
            <li key={slug}>
              <NavLink
                to={`/courses/${course.course_id}/${slug}`}
                className={({ isActive }) =>
                  cn(
                    '-mb-px inline-flex h-10 items-center border-b-2 px-3 text-sm font-medium transition-colors',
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

      <div className="mt-6">
        {tab === 'overview' && <OverviewTab course={course} />}
        {tab === 'lectures' && <LecturesTab course={course} />}
        {tab === 'study-guide' && (
          <Suspense fallback={<SkeletonText lines={6} />}>
            <StudyGuideTab course={course} />
          </Suspense>
        )}
        {tab === 'tutor' && (
          <Suspense fallback={<SkeletonText lines={6} />}>
            <TutorTab key={course.course_id} course={course} />
          </Suspense>
        )}
        {tab === 'flashcards' && (
          <Suspense fallback={<SkeletonText lines={6} />}>
            <FlashcardsTab course={course} />
          </Suspense>
        )}
        {tab === 'quiz' && (
          <Suspense fallback={<SkeletonText lines={6} />}>
            <QuizTab course={course} />
          </Suspense>
        )}
      </div>

      <CourseFormDialog open={editOpen} onClose={() => setEditOpen(false)} course={course} />
      <DeleteCourseDialog
        course={deleteOpen ? course : null}
        onClose={() => setDeleteOpen(false)}
        onDeleted={() => navigate('/courses', { replace: true })}
      />
    </PageContainer>
  )
}
