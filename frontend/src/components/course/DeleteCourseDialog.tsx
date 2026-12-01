import { errorMessage } from '@/api/errors'
import { useDeleteCourse } from '@/api/queries'
import type { Course } from '@/api/types'
import { ConfirmDialog } from '@/components/ui/dialog'
import { useToast } from '@/components/ui/toast'
import { pluralize } from '@/lib/format'

type Props = {
  /** The course to delete. `null` keeps the dialog closed. */
  course: Course | null
  onClose: () => void
  onDeleted?: (course: Course) => void
}

/** Asks "are you sure?" and then deletes the course with all of its lectures. */
export function DeleteCourseDialog({ course, onClose, onDeleted }: Props) {
  const remove = useDeleteCourse()
  const toast = useToast()

  const confirm = () => {
    if (!course) return
    remove.mutate(course.course_id, {
      onSuccess: () => {
        toast.success('Course deleted')
        onDeleted?.(course)
      },
      onError: (error) => toast.error("Couldn't delete the course", errorMessage(error)),
      onSettled: onClose,
    })
  }

  const count = course?.lecture_count ?? 0

  return (
    <ConfirmDialog
      open={course !== null}
      onClose={onClose}
      onConfirm={confirm}
      busy={remove.isPending}
      title="Delete this course?"
      description={
        <>
          <strong className="font-medium text-foreground">{course?.name}</strong>
          {count > 0
            ? ` and its ${pluralize(count, 'lecture')} (PDFs, explanations and study guides) will be permanently deleted.`
            : ' will be permanently deleted.'}{' '}
          This can’t be undone.
        </>
      }
      confirmLabel="Delete course"
    />
  )
}
