import { ChevronRight, FileText, MoreHorizontal, Pencil, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Lecture } from '@/api/types'
import { Menu, type MenuItem } from '@/components/ui/menu'
import { useUploadForLecture } from '@/features/uploads'
import { useLiveLecture } from '@/features/useLiveLecture'
import { cn } from '@/lib/cn'
import { formatRelative, pluralize } from '@/lib/format'
import { canOpenViewer } from '@/lib/lecture'
import { lecturePath, type LectureTab } from '@/lib/routes'
import { LectureStatusBadge, LectureStatusDetail } from './LectureStatus'

type LectureRowProps = {
  lecture: Lecture & { course_name?: string }
  /** Show which course the lecture belongs to (used on Home). */
  showCourse?: boolean
  /** Shortcuts to the study tools of a finished lecture (used on the course page). */
  quickLinks?: boolean
  /** When given, the row's "more" menu offers "Rename". */
  onRename?: (lecture: Lecture) => void
  /** When given, the row's "more" menu offers "Delete". */
  onDelete?: (lecture: Lecture) => void
}

const QUICK_LINKS: { tab: LectureTab; label: string }[] = [
  { tab: 'guide', label: 'Guide' },
  { tab: 'flashcards', label: 'Flashcards' },
  { tab: 'quiz', label: 'Quiz' },
]

/**
 * One lecture in a list, with live status. The whole row opens the lecture
 * (on its Slides tab) as soon as there is something to look at.
 */
export function LectureRow({
  lecture: listed,
  showCourse = false,
  quickLinks = false,
  onRename,
  onDelete,
}: LectureRowProps) {
  // A row that waits in line is kept up to date by its list, not by a request of its own.
  const lecture = useLiveLecture(listed, { pollQueued: false }) ?? listed
  const upload = useUploadForLecture(lecture.lecture_id)
  const viewable = canOpenViewer(lecture)
  const ready = lecture.status === 'completed'

  const facts = [
    showCourse && lecture.course_name,
    lecture.slide_count ? pluralize(lecture.slide_count, 'slide') : null,
    `Updated ${formatRelative(lecture.updated_at)}`,
  ].filter(Boolean)

  const actions: MenuItem[] = []
  if (onRename) actions.push({ label: 'Rename', icon: Pencil, onSelect: () => onRename(lecture) })
  if (onDelete) actions.push({ label: 'Delete', icon: Trash2, danger: true, onSelect: () => onDelete(lecture) })

  return (
    <li
      className={cn(
        'relative flex items-start gap-3 px-4 py-3.5 transition-colors first:rounded-t-xl last:rounded-b-xl sm:gap-4',
        viewable && 'hover:bg-muted/50',
      )}
    >
      <div className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground sm:flex">
        <FileText className="h-[18px] w-[18px]" aria-hidden="true" />
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          {viewable ? (
            // The link stretches over the whole row, so the row is one big target.
            <Link
              to={lecturePath(lecture.lecture_id)}
              className="min-w-0 truncate rounded text-[15px] font-medium text-foreground after:absolute after:inset-0"
            >
              {lecture.title}
            </Link>
          ) : (
            <span className="min-w-0 truncate text-[15px] font-medium text-foreground">{lecture.title}</span>
          )}
          <LectureStatusBadge lecture={lecture} upload={upload} />
        </div>
        <p className="mt-0.5 truncate text-[13px] text-muted-foreground">{facts.join(' · ')}</p>
        {/* A lecture that waits says so on its pill ("Queued · #3 in line"): a long list stays calm. */}
        {lecture.status !== 'queued' && (
          <LectureStatusDetail lecture={lecture} upload={upload} className="mt-2.5 max-w-xl" />
        )}
      </div>

      {/*
        Above the stretched link, so these stay clickable on their own. While
        the menu is open the cell is lifted further, above the rows below it.
      */}
      <div className="relative z-[1] flex shrink-0 items-center gap-0.5 self-center has-[[aria-expanded=true]]:z-30">
        {quickLinks && ready && (
          <ul className="mr-1 hidden items-center md:flex" aria-label={`Study tools for ${lecture.title}`}>
            {QUICK_LINKS.map(({ tab, label }) => (
              <li key={tab}>
                <Link
                  to={lecturePath(lecture.lecture_id, tab)}
                  className="inline-flex h-7 items-center rounded-md px-2 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-border/70 hover:text-foreground"
                >
                  {label}
                </Link>
              </li>
            ))}
          </ul>
        )}
        {actions.length > 0 && (
          <Menu label={`More actions for ${lecture.title}`} items={actions}>
            <MoreHorizontal className="h-[18px] w-[18px]" aria-hidden="true" />
          </Menu>
        )}
        {viewable && actions.length === 0 && (
          <ChevronRight className="pointer-events-none h-4 w-4 text-subtle-foreground" aria-hidden="true" />
        )}
      </div>
    </li>
  )
}
