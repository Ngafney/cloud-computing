import { Hourglass, Presentation, UploadCloud, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourseLectures } from '@/api/queries'
import type { Course, Lecture } from '@/api/types'
import { Button, buttonClasses } from '@/components/ui/button'
import { Field, Select } from '@/components/ui/form'
import { Callout, EmptyState, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { useLiveLecture } from '@/features/useLiveLecture'
import { pluralize } from '@/lib/format'
import { isActiveStatus } from '@/lib/lecture'

type LectureGateProps = {
  course: Course
  /** Shown in the empty states, e.g. "flashcards" or "practice quizzes". */
  noun: string
  icon: LucideIcon
  /** Called with the chosen lecture, which is always a finished one. */
  children: (lecture: Lecture) => ReactNode
}

/**
 * The top of the Flashcards and Practice Quiz tabs: loads the course's
 * lectures, lets the student pick one that has finished processing (kept in
 * the address as `?lecture=`), and explains what to do when there is none yet.
 */
export function LectureGate({ course, noun, icon, children }: LectureGateProps) {
  const lectures = useCourseLectures(course.course_id)
  const [searchParams, setSearchParams] = useSearchParams()
  const list = lectures.data ?? []
  const completed = list.filter((lecture) => lecture.status === 'completed')
  const stillWorking = list.filter((lecture) => isActiveStatus(lecture.status))
  // Keeps the list fresh while a lecture is being processed, so it shows up here when it is done.
  useLiveLecture(stillWorking[0])

  if (lectures.isLoading) {
    return (
      <div aria-busy="true" aria-label={`Loading ${noun}`}>
        <Skeleton className="h-9 w-72 max-w-full" />
        <Skeleton className="mt-8 h-64 w-full" />
        <SkeletonText lines={2} className="mt-6" />
      </div>
    )
  }

  if (lectures.isError) {
    return (
      <Callout
        tone="danger"
        title="We couldn’t load this course’s lectures"
        action={
          <Button variant="secondary" size="sm" onClick={() => lectures.refetch()}>
            Try again
          </Button>
        }
      >
        {errorMessage(lectures.error)}
      </Callout>
    )
  }

  if (completed.length === 0) {
    const waiting = stillWorking.length > 0
    return (
      <EmptyState
        icon={waiting ? Hourglass : icon}
        title={waiting ? 'Your lecture is still being processed' : `No ${noun} yet`}
        description={
          waiting
            ? `${pluralize(stillWorking.length, 'lecture is', 'lectures are')} being explained right now. The ${noun} become available as soon as one is ready. This page updates by itself.`
            : `Upload a lecture first. When it has been processed, you can study it with ${noun} here.`
        }
        action={
          <Link to={`/courses/${course.course_id}/lectures`} className={buttonClasses('primary', 'md')}>
            <UploadCloud className="h-4 w-4" aria-hidden="true" />
            {waiting ? 'See progress' : 'Upload a lecture'}
          </Link>
        }
      />
    )
  }

  const selected = completed.find((lecture) => lecture.lecture_id === searchParams.get('lecture')) ?? completed[0]!

  return (
    <div>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <Field label="Lecture" className="sm:w-96 sm:max-w-full">
          {(ids) => (
            <Select
              {...ids}
              value={selected.lecture_id}
              // Choosing another lecture starts fresh: any other parameter (an open quiz) is dropped.
              onChange={(event) => setSearchParams({ lecture: event.target.value }, { replace: true })}
            >
              {completed.map((lecture) => (
                <option key={lecture.lecture_id} value={lecture.lecture_id}>
                  {lecture.title}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Link to={`/lectures/${selected.lecture_id}`} className={buttonClasses('secondary', 'md')}>
          <Presentation className="h-4 w-4" aria-hidden="true" />
          Open slides
        </Link>
      </div>
      {/* A new key per lecture: nothing typed or flipped carries over to another lecture. */}
      <div key={selected.lecture_id} className="mt-6">
        {children(selected)}
      </div>
    </div>
  )
}
