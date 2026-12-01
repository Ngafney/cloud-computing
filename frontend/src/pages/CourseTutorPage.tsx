import { ChevronRight, MessagesSquare, SearchX } from 'lucide-react'
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourse, useCourseLectures } from '@/api/queries'
import TutorChat from '@/components/tutor/TutorChat'
import { Button, buttonClasses } from '@/components/ui/button'
import { Callout, EmptyState, PageContainer, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { pluralize } from '@/lib/format'
import { useDocumentTitle } from '@/lib/hooks'
import { isActiveStatus } from '@/lib/lecture'
import { coursePath, legacyCourseRedirect } from '@/lib/routes'

/**
 * The tutor, asked about a whole course: answers can draw on every finished
 * lecture in it. (Each lecture has its own "Ask tutor" tab for questions
 * about that lecture only.) Loaded on demand: it renders Markdown and maths.
 */
export default function CourseTutorPage() {
  const { courseId } = useParams<{ courseId: string }>()
  const [searchParams] = useSearchParams()
  const { course, isLoading, error, notFound, refetch } = useCourse(courseId)
  const lectures = useCourseLectures(course?.course_id)
  useDocumentTitle(course ? `Ask the tutor · ${course.name}` : 'Ask the tutor')

  if (!courseId) return <Navigate to="/courses" replace />
  // An old link that asked about one lecture ("?lecture=..."): that conversation is on the lecture's page now.
  const moved = legacyCourseRedirect(courseId, 'tutor', searchParams)
  if (moved) return <Navigate to={moved} replace />

  if (isLoading || (course && lectures.isLoading)) {
    return (
      <PageContainer className="max-w-3xl">
        <div aria-busy="true" aria-label="Loading the tutor">
          <Skeleton className="h-4 w-64 max-w-full" />
          <Skeleton className="mt-8 h-40 w-full rounded-xl" />
          <SkeletonText lines={3} className="mt-6" />
        </div>
      </PageContainer>
    )
  }

  const failure = error ?? lectures.error
  if (failure) {
    return (
      <PageContainer className="max-w-3xl">
        <Callout
          tone="danger"
          title={error ? 'We couldn’t load this course' : 'We couldn’t load this course’s lectures'}
          action={
            <Button variant="secondary" size="sm" onClick={() => (error ? refetch() : lectures.refetch())}>
              Try again
            </Button>
          }
        >
          {errorMessage(failure)}
        </Callout>
      </PageContainer>
    )
  }

  if (notFound || !course) {
    return (
      <PageContainer className="max-w-3xl">
        <EmptyState
          icon={SearchX}
          title="Course not found"
          description="It may have been deleted, or the link is wrong."
          action={
            <Link to="/courses" className={buttonClasses('primary', 'md')}>
              Go to Courses
            </Link>
          }
        />
      </PageContainer>
    )
  }

  const list = lectures.data ?? []
  const ready = list.filter((lecture) => lecture.status === 'completed').length
  const inProgress = list.filter((lecture) => isActiveStatus(lecture.status)).length

  return (
    <PageContainer className="max-w-3xl">
      <nav aria-label="Breadcrumb">
        <ol className="flex min-w-0 items-center gap-1.5 text-sm">
          <li className="min-w-0">
            <Link
              to={coursePath(course.course_id)}
              className="block truncate rounded text-muted-foreground hover:text-foreground hover:underline"
            >
              {course.name}
            </Link>
          </li>
          <li aria-hidden="true" className="shrink-0 text-subtle-foreground">
            <ChevronRight className="h-3.5 w-3.5" />
          </li>
          <li className="shrink-0" aria-current="page">
            <h1 className="font-semibold tracking-tight text-foreground">Ask the tutor</h1>
          </li>
        </ol>
      </nav>

      <div className="mt-5">
        {ready === 0 ? (
          <EmptyState
            icon={MessagesSquare}
            title={inProgress > 0 ? 'Your lecture is still being processed' : 'Upload a lecture to ask the tutor'}
            description={
              inProgress > 0
                ? 'The tutor answers from your slides, so it needs a finished lecture. This usually takes a minute or two.'
                : 'The tutor answers questions using your own slides and points to the slide each answer comes from.'
            }
            action={
              <Link to={coursePath(course.course_id)} className={buttonClasses('primary', 'md')}>
                {inProgress > 0 ? 'See progress' : 'Go to the course'}
              </Link>
            }
          />
        ) : (
          <TutorChat
            key={course.course_id}
            scope={{ type: 'course', course_id: course.course_id }}
            note={
              <>
                Answers draw on {ready === 1 ? 'the 1 finished lecture' : `all ${ready} finished lectures`} in this
                course.
                {inProgress > 0 &&
                  ` ${pluralize(inProgress, 'lecture is', 'lectures are')} still being processed and can’t be searched yet.`}{' '}
                For one lecture only, open it and use its Ask tutor tab.
              </>
            }
          />
        )}
      </div>
    </PageContainer>
  )
}
