import { errorMessage } from '@/api/errors'
import { useDeleteLecture } from '@/api/queries'
import type { Lecture } from '@/api/types'
import { ConfirmDialog } from '@/components/ui/dialog'
import { useToast } from '@/components/ui/toast'

type Props = {
  /** The lecture to delete. `null` keeps the dialog closed. */
  lecture: Lecture | null
  onClose: () => void
  onDeleted?: (lecture: Lecture) => void
}

/** Asks "are you sure?" and then deletes the lecture and everything generated from it. */
export function DeleteLectureDialog({ lecture, onClose, onDeleted }: Props) {
  const remove = useDeleteLecture()
  const toast = useToast()

  const confirm = () => {
    if (!lecture) return
    remove.mutate(lecture, {
      onSuccess: () => {
        toast.success('Lecture deleted')
        onDeleted?.(lecture)
      },
      onError: (error) => toast.error("Couldn't delete the lecture", errorMessage(error)),
      onSettled: onClose,
    })
  }

  return (
    <ConfirmDialog
      open={lecture !== null}
      onClose={onClose}
      onConfirm={confirm}
      busy={remove.isPending}
      title="Delete this lecture?"
      description={
        <>
          <strong className="font-medium text-foreground">{lecture?.title}</strong> will be removed along with
          its PDF, slide explanations and study guide. This can’t be undone.
        </>
      }
      confirmLabel="Delete lecture"
    />
  )
}
