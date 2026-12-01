import { BookOpenText, FileText, Presentation, UploadCloud } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourseLectures, useStudyGuide } from '@/api/queries'
import type { Course, Lecture } from '@/api/types'
import { LectureStatusDetail } from '@/components/lecture/LectureStatus'
import { Markdown } from '@/components/Markdown'
import { Button, buttonClasses } from '@/components/ui/button'
import { Field, Select } from '@/components/ui/form'
import { Callout, Card, EmptyState, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { useLiveLecture } from '@/features/useLiveLecture'
import { formatDateTime } from '@/lib/format'
import { isActiveStatus, STATUS_LABELS } from '@/lib/lecture'

/** Picks the lecture to show: the one in the URL, else the newest finished one, else the newest. */
function chooseLecture(lectures: Lecture[], wantedId: string | null): Lecture | undefined {
  return (
    lectures.find((l) => l.lecture_id === wantedId) ??
    lectures.find((l) => l.status === 'completed') ??
    lectures[0]
  )
}

export default function StudyGuideTab({ course }: { course: Course }) {
  const lectures = useCourseLectures(course.course_id)
  const [searchParams, setSearchParams] = useSearchParams()
  const list = lectures.data ?? []
  const selected = useLiveLecture(chooseLecture(list, searchParams.get('lecture')))
  const isReady = selected?.status === 'completed'
  const guide = useStudyGuide(selected?.lecture_id, isReady)

  if (lectures.isLoading) {
    return (
      <div aria-busy="true" aria-label="Loading study guide">
        <Skeleton className="h-9 w-72 max-w-full" />
        <Skeleton className="mt-8 h-7 w-2/3" />
        <SkeletonText lines={5} className="mt-5" />
        <SkeletonText lines={4} className="mt-6" />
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

  if (!selected) {
    return (
      <EmptyState
        icon={BookOpenText}
        title="No study guide yet"
        description="Upload a lecture first. When it has been processed, its study guide appears here."
        action={
          <Link to={`/courses/${course.course_id}/lectures`} className={buttonClasses('primary', 'md')}>
            <UploadCloud className="h-4 w-4" aria-hidden="true" />
            Upload a lecture
          </Link>
        }
      />
    )
  }

  return (
    <div>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <Field label="Lecture" className="sm:w-96 sm:max-w-full">
          {(ids) => (
            <Select
              {...ids}
              value={selected.lecture_id}
              onChange={(event) => setSearchParams({ lecture: event.target.value }, { replace: true })}
            >
              {list.map((lecture) => (
                <option key={lecture.lecture_id} value={lecture.lecture_id}>
                  {lecture.title}
                  {lecture.status === 'completed' ? '' : ` (${STATUS_LABELS[lecture.status].toLowerCase()})`}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {selected.status !== 'awaiting_upload' && (
          <Link to={`/lectures/${selected.lecture_id}`} className={buttonClasses('secondary', 'md')}>
            <Presentation className="h-4 w-4" aria-hidden="true" />
            Open slides
          </Link>
        )}
      </div>

      <div className="mt-6">
        {isActiveStatus(selected.status) && (
          <Card className="p-5">
            <p className="text-[15px] font-semibold text-foreground">This study guide is on its way</p>
            <p className="mt-1 text-sm text-muted-foreground">
              It is written after every slide has been explained. This page updates by itself.
            </p>
            <LectureStatusDetail lecture={selected} className="mt-4 max-w-md" />
          </Card>
        )}

        {selected.status === 'failed' && (
          <Callout tone="danger" title="This lecture couldn’t be processed">
            {selected.error_message || 'Something went wrong while processing it.'} Delete it on the Lectures tab
            and upload the PDF again.
          </Callout>
        )}

        {selected.status === 'awaiting_upload' && (
          <Callout tone="warning" title="The upload for this lecture didn’t finish">
            Delete it on the Lectures tab and upload the PDF again.
          </Callout>
        )}

        {isReady && guide.isLoading && (
          <div aria-busy="true" aria-label="Loading study guide">
            <Skeleton className="h-7 w-2/3" />
            <SkeletonText lines={5} className="mt-5" />
            <SkeletonText lines={4} className="mt-6" />
          </div>
        )}

        {isReady && guide.isError && (
          <Callout
            tone="danger"
            title="We couldn’t load the study guide"
            action={
              <Button variant="secondary" size="sm" onClick={() => guide.refetch()}>
                Try again
              </Button>
            }
          >
            {errorMessage(guide.error)}
          </Callout>
        )}

        {isReady && guide.isSuccess && guide.data === null && (
          <EmptyState
            icon={FileText}
            title="The study guide isn’t available yet"
            description="The lecture is marked as ready, but its study guide hasn’t been saved. Try again in a moment."
            action={
              <Button variant="secondary" onClick={() => guide.refetch()}>
                Check again
              </Button>
            }
          />
        )}

        {isReady && guide.data && (
          <article aria-label={`Study guide for ${selected.title}`}>
            <p className="mb-6 border-b border-border pb-3 text-[13px] text-muted-foreground">
              Study guide for <span className="font-medium text-foreground">{selected.title}</span> · Generated{' '}
              {formatDateTime(guide.data.generated_at)}
              {guide.data.model_id ? ` · ${guide.data.model_id}` : ''}. AI-written: check anything important
              against your slides.
            </p>
            <div className="mx-auto max-w-3xl">
              <Markdown>{guide.data.markdown}</Markdown>
            </div>
          </article>
        )}
      </div>
    </div>
  )
}
