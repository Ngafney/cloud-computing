import { BookOpenText, FileText, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Lecture } from '@/api/types'
import { Button, buttonClasses } from '@/components/ui/button'
import { useUploadForLecture } from '@/features/uploads'
import { useLiveLecture } from '@/features/useLiveLecture'
import { formatRelative, pluralize } from '@/lib/format'
import { canOpenViewer, MODE_LABELS } from '@/lib/lecture'
import { LectureStatusBadge, LectureStatusDetail } from './LectureStatus'

type LectureRowProps = {
  lecture: Lecture & { course_name?: string }
  /** Show which course the lecture belongs to (used on Home and Recent Lectures). */
  showCourse?: boolean
  /** When given, a delete button is shown. */
  onDelete?: (lecture: Lecture) => void
}

/** One lecture in a list, with live status and the actions that make sense for it. */
export function LectureRow({ lecture: listed, showCourse = false, onDelete }: LectureRowProps) {
  const lecture = useLiveLecture(listed) ?? listed
  const upload = useUploadForLecture(lecture.lecture_id)
  const viewable = canOpenViewer(lecture)
  const viewerPath = `/lectures/${lecture.lecture_id}`

  const facts = [
    showCourse && lecture.course_name,
    lecture.original_filename,
    MODE_LABELS[lecture.processing_mode],
    lecture.slide_count ? pluralize(lecture.slide_count, 'slide') : null,
    `Updated ${formatRelative(lecture.updated_at)}`,
  ].filter(Boolean)

  return (
    <li className="flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-start sm:gap-4">
      <div className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground sm:flex">
        <FileText className="h-[18px] w-[18px]" aria-hidden="true" />
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          {viewable ? (
            <Link
              to={viewerPath}
              className="min-w-0 truncate rounded text-[15px] font-medium text-foreground hover:underline"
            >
              {lecture.title}
            </Link>
          ) : (
            <span className="min-w-0 truncate text-[15px] font-medium text-foreground">{lecture.title}</span>
          )}
          <LectureStatusBadge lecture={lecture} upload={upload} />
        </div>
        <p className="mt-0.5 truncate text-[13px] text-muted-foreground">{facts.join(' · ')}</p>
        <LectureStatusDetail lecture={lecture} upload={upload} className="mt-2.5 max-w-xl" />
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        {lecture.status === 'completed' && (
          <Link
            to={`/courses/${lecture.course_id}/study-guide?lecture=${lecture.lecture_id}`}
            className={buttonClasses('ghost', 'sm')}
          >
            <BookOpenText className="h-4 w-4" aria-hidden="true" />
            Study guide
          </Link>
        )}
        {viewable && (
          <Link to={viewerPath} className={buttonClasses('secondary', 'sm')}>
            Open
            <span className="sr-only">: {lecture.title}</span>
          </Link>
        )}
        {onDelete && (
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onDelete(lecture)}
            aria-label={`Delete ${lecture.title}`}
            title="Delete lecture"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
          </Button>
        )}
      </div>
    </li>
  )
}
