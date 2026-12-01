import { AlertCircle, FileText, Loader2, X } from 'lucide-react'
import { useState } from 'react'
import { errorMessage } from '@/api/errors'
import { useCourseLectures } from '@/api/queries'
import type { Course, Lecture } from '@/api/types'
import { DeleteLectureDialog } from '@/components/lecture/DeleteLectureDialog'
import { LectureRow } from '@/components/lecture/LectureRow'
import { UploadPanel } from '@/components/lecture/UploadPanel'
import { Button } from '@/components/ui/button'
import { Callout, Card, SectionTitle, Skeleton } from '@/components/ui/primitives'
import { useUploads } from '@/features/uploads'
import { pluralize } from '@/lib/format'

export function LecturesTab({ course }: { course: Course }) {
  const lectures = useCourseLectures(course.course_id)
  const { items, dismiss } = useUploads()
  const [deleting, setDeleting] = useState<Lecture | null>(null)

  // Uploads for this course that don't have a lecture row yet, or that failed.
  const pending = items.filter(
    (item) =>
      item.courseId === course.course_id &&
      (item.phase === 'waiting' || item.phase === 'creating' || item.phase === 'error'),
  )
  const list = lectures.data ?? []

  return (
    <div className="space-y-6">
      <section aria-labelledby="upload-heading">
        <SectionTitle className="mb-3">
          <span id="upload-heading">Upload a lecture</span>
        </SectionTitle>
        <UploadPanel courseId={course.course_id} />
      </section>

      {pending.length > 0 && (
        <ul className="space-y-2" aria-label="Uploads in progress">
          {pending.map((item) => (
            <li
              key={item.localId}
              className="flex items-start gap-3 rounded-lg border border-border bg-surface px-4 py-3 text-sm"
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
                  onClick={() => dismiss(item.localId)}
                  aria-label={`Dismiss failed upload ${item.title}`}
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      <section aria-labelledby="lectures-heading">
        <div className="mb-3 flex items-baseline justify-between">
          <SectionTitle>
            <span id="lectures-heading">Lectures</span>
          </SectionTitle>
          {lectures.isSuccess && list.length > 0 && (
            <p className="text-[13px] text-muted-foreground">{pluralize(list.length, 'lecture')}</p>
          )}
        </div>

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
                <Skeleton className="h-8 w-16" />
              </div>
            ))}
          </Card>
        )}

        {lectures.isSuccess && list.length === 0 && (
          <div className="flex flex-col items-center rounded-xl border border-dashed border-border-strong/60 px-6 py-10 text-center">
            <FileText className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
            <p className="mt-3 text-sm font-medium text-foreground">No lectures in this course yet</p>
            <p className="mt-1 max-w-sm text-[13px] text-muted-foreground">
              Add a PDF above. It will appear here with a progress bar while its slides are explained.
            </p>
          </div>
        )}

        {lectures.isSuccess && list.length > 0 && (
          <Card>
            <ul className="divide-y divide-border">
              {list.map((lecture) => (
                <LectureRow key={lecture.lecture_id} lecture={lecture} onDelete={setDeleting} />
              ))}
            </ul>
          </Card>
        )}
      </section>

      <DeleteLectureDialog lecture={deleting} onClose={() => setDeleting(null)} />
    </div>
  )
}
