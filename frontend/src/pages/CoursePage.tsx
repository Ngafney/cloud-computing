import { AlertCircle, ArrowLeft, Loader2, MessagesSquare, MoreHorizontal, Pencil, SearchX, Trash2, UploadCloud, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourse, useCourseLectures } from '@/api/queries'
import type { Lecture } from '@/api/types'
import { CourseFormDialog } from '@/components/course/CourseFormDialog'
import { DeleteCourseDialog } from '@/components/course/DeleteCourseDialog'
import { DeleteLectureDialog } from '@/components/lecture/DeleteLectureDialog'
import { LectureRow } from '@/components/lecture/LectureRow'
import { RenameLectureDialog } from '@/components/lecture/RenameLectureDialog'
import { UploadPanel, type UploadPanelHandle } from '@/components/lecture/UploadPanel'
import { Button, buttonClasses } from '@/components/ui/button'
import { Menu } from '@/components/ui/menu'
import { Callout, Card, EmptyState, PageContainer, Skeleton } from '@/components/ui/primitives'
import { useUploads, type UploadItem } from '@/features/uploads'
import { pluralize } from '@/lib/format'
import { useDocumentTitle } from '@/lib/hooks'
import { courseTutorPath } from '@/lib/routes'

/**
 * Files on their way to this course that don't have a lecture row yet, or that
 * failed before getting one. Files are sent one after another, so a pile of
 * them is summed up in one line instead of a row each.
 */
function PendingUploads({ items, onDismiss }: { items: UploadItem[]; onDismiss: (localId: string) => void }) {
  if (items.length === 0) return null
  const waiting = items.filter((item) => item.phase === 'waiting')
  // Shown one by one: what failed, what is being sent right now, and a short wait list.
  const shown = waiting.length > 2 ? items.filter((item) => item.phase !== 'waiting') : items
  return (
    <ul className="mb-3 space-y-2" aria-label="Uploads in progress">
      {shown.length < items.length && (
        <li className="flex items-start gap-3 rounded-xl border border-border bg-surface px-4 py-3 text-sm">
          <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <p className="font-medium text-foreground">{pluralize(waiting.length, 'more file')} to upload</p>
            <p className="truncate text-[13px] text-muted-foreground">
              They are sent one after another. Next: {waiting[0]!.title}
            </p>
          </div>
        </li>
      )}
      {shown.map((item) => (        <li
          key={item.localId}
          className="flex items-start gap-3 rounded-xl border border-border bg-surface px-4 py-3 text-sm"
        >
          {item.phase === 'error' ? (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
          ) : (
            <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
          )}
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium text-foreground">{item.title}</p>
            {item.phase === 'error' ? (
              <p role="alert" className="text-[13px] text-danger">
                Upload failed: {item.error}
              </p>
            ) : (
              <p className="text-[13px] text-muted-foreground">
                {item.phase === 'creating' ? 'Getting ready to upload…' : 'Waiting for the upload before it…'}
              </p>
            )}
          </div>
          {item.phase === 'error' && (
            <Button
              variant="ghost"
              size="icon"
              className="-my-1"
              onClick={() => onDismiss(item.localId)}
              aria-label={`Dismiss failed upload ${item.title}`}
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
        </li>
      ))}
    </ul>
  )
}

/**
 * One course: its lectures, and the place to add more. Everything about a
 * single lecture (slides, study guide, flashcards, quiz, tutor) is on the
 * lecture's own page, one click from its row here.
 */
export default function CoursePage() {
  const { courseId } = useParams<{ courseId: string }>()
  const navigate = useNavigate()
  const { course, isLoading, error, notFound, refetch } = useCourse(courseId)
  const lectures = useCourseLectures(course?.course_id)
  const uploads = useUploads()
  const uploadRef = useRef<UploadPanelHandle>(null)
  const [editOpen, setEditOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deletingLecture, setDeletingLecture] = useState<Lecture | null>(null)
  const [renamingLecture, setRenamingLecture] = useState<Lecture | null>(null)
  useDocumentTitle(course?.name ?? 'Course')

  if (!courseId) return <Navigate to="/courses" replace />

  if (isLoading) {
    return (
      <PageContainer>
        <div aria-busy="true" aria-label="Loading course">
          <Skeleton className="h-3.5 w-20" />
          <Skeleton className="mt-4 h-7 w-72 max-w-full" />
          <Skeleton className="mt-3 h-4 w-40" />
          <Skeleton className="mt-8 h-48 w-full rounded-xl" />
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
              Go to Courses
            </Link>
          }
        />
      </PageContainer>
    )
  }

  const list = lectures.data ?? []
  // Uploads for this course that don't have a lecture row yet, or that failed.
  const pending = uploads.items.filter(
    (item) =>
      item.courseId === course.course_id &&
      (item.phase === 'waiting' || item.phase === 'creating' || item.phase === 'error'),
  )
  const hasLectures = list.length > 0
  const empty = lectures.isSuccess && !hasLectures && pending.length === 0
  const queued = list.filter((lecture) => lecture.status === 'queued').length
  const working = list.filter(
    (lecture) => lecture.status === 'processing' || lecture.status === 'generating_study_guide',
  ).length
  const count = lectures.isSuccess ? list.length : course.lecture_count
  const meta = [
    pluralize(count, 'lecture'),
    working > 0 && `${working} being processed`,
    queued > 0 && `${queued} waiting in line`,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <PageContainer>
      <Link
        to="/courses"
        className="inline-flex items-center gap-1 rounded text-[13px] text-muted-foreground hover:text-foreground hover:underline"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        Courses
      </Link>

      <header className="mb-6 mt-2 flex flex-wrap items-start justify-between gap-x-6 gap-y-4 sm:mb-8">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">{course.name}</h1>
          {course.description && <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{course.description}</p>}
          <p className="mt-1 text-[13px] text-muted-foreground">{meta}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {/* An empty course has one job, shown large below: these appear once there is a lecture. */}
          {hasLectures && (
            <>
              <Link to={courseTutorPath(course.course_id)} className={buttonClasses('secondary', 'md', 'px-3 sm:px-4')}>
                <MessagesSquare className="h-4 w-4" aria-hidden="true" />
                Ask the tutor
              </Link>
              <Button className="px-3 sm:px-4" onClick={() => uploadRef.current?.openPicker()}>
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                Upload lecture
              </Button>
            </>
          )}
          <Menu
            label="More actions for this course"
            items={[
              { label: 'Rename course', icon: Pencil, onSelect: () => setEditOpen(true) },
              { label: 'Delete course', icon: Trash2, danger: true, onSelect: () => setDeleteOpen(true) },
            ]}
          >
            <MoreHorizontal className="h-[18px] w-[18px]" aria-hidden="true" />
          </Menu>
        </div>
      </header>

      <section aria-labelledby="lectures-heading">
        <h2 id="lectures-heading" className="sr-only">
          Lectures
        </h2>

        <PendingUploads items={pending} onDismiss={uploads.dismiss} />

        {lectures.isError && (
          <Callout
            tone="danger"
            title="We couldn’t load the lectures"
            action={
              <Button variant="secondary" size="sm" onClick={() => lectures.refetch()}>
                Try again
              </Button>
            }
          >
            {errorMessage(lectures.error)}
          </Callout>
        )}

        {lectures.isLoading && (
          <Card className="divide-y divide-border" aria-busy="true" aria-label="Loading lectures">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex items-center gap-4 px-4 py-4">
                <Skeleton className="h-9 w-9 rounded-lg" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-3 w-1/3" />
                </div>
              </div>
            ))}
          </Card>
        )}

        {hasLectures && (
          <Card className="mb-3">
            <ul className="divide-y divide-border">
              {list.map((lecture) => (
                <LectureRow
                  key={lecture.lecture_id}
                  lecture={lecture}
                  quickLinks
                  onRename={setRenamingLecture}
                  onDelete={setDeletingLecture}
                />
              ))}
            </ul>
          </Card>
        )}

        {lectures.isSuccess && (
          <UploadPanel ref={uploadRef} courseId={course.course_id} size={empty ? 'large' : 'compact'} />
        )}
      </section>

      <CourseFormDialog open={editOpen} onClose={() => setEditOpen(false)} course={course} />
      <DeleteCourseDialog
        course={deleteOpen ? course : null}
        onClose={() => setDeleteOpen(false)}
        onDeleted={() => navigate('/courses', { replace: true })}
      />
      <RenameLectureDialog lecture={renamingLecture} onClose={() => setRenamingLecture(null)} />
      <DeleteLectureDialog lecture={deletingLecture} onClose={() => setDeletingLecture(null)} />
    </PageContainer>
  )
}
