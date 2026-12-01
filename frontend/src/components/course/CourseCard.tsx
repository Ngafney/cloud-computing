import { Library, Pencil, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Course } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/primitives'
import { formatRelative, pluralize } from '@/lib/format'
import { coursePath } from '@/lib/routes'

type CourseCardProps = {
  course: Course
  onEdit?: (course: Course) => void
  onDelete?: (course: Course) => void
}

export function CourseCard({ course, onEdit, onDelete }: CourseCardProps) {
  return (
    <Card className="group relative flex flex-col p-4 transition-colors hover:border-border-strong">
      <div className="flex items-start gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
          <Library className="h-[18px] w-[18px]" aria-hidden="true" />
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-[15px] font-semibold text-foreground">
            {/* The link stretches over the whole card, so the card is one big target. */}
            <Link to={coursePath(course.course_id)} className="rounded after:absolute after:inset-0 after:rounded-xl">
              {course.name}
            </Link>
          </h3>
          <p className="mt-0.5 line-clamp-2 min-h-[1.25rem] text-[13px] text-muted-foreground">
            {course.description || 'No description'}
          </p>
        </div>
      </div>

      <div className="mt-4 flex items-center justify-between gap-2">
        <p className="text-[13px] text-muted-foreground">
          {pluralize(course.lecture_count, 'lecture')} · Updated {formatRelative(course.updated_at)}
        </p>
        {(onEdit || onDelete) && (
          <div className="relative z-10 -my-1.5 -mr-1.5 flex gap-0.5">
            {onEdit && (
              <Button
                variant="ghost"
                size="icon"
                onClick={() => onEdit(course)}
                aria-label={`Rename ${course.name}`}
                title="Rename course"
              >
                <Pencil className="h-4 w-4" aria-hidden="true" />
              </Button>
            )}
            {onDelete && (
              <Button
                variant="ghost"
                size="icon"
                onClick={() => onDelete(course)}
                aria-label={`Delete ${course.name}`}
                title="Delete course"
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
              </Button>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}
