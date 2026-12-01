import { useState, type FormEvent } from 'react'
import { errorMessage } from '@/api/errors'
import { useRenameLecture } from '@/api/queries'
import type { Lecture } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form'
import { useToast } from '@/components/ui/toast'
import { cleanLectureTitle, LECTURE_TITLE_MAX } from '@/lib/lecture'

type Props = {
  /** The lecture to rename. `null` keeps the window closed. */
  lecture: Lecture | null
  onClose: () => void
}

/**
 * A small window to change a lecture's title. It works whatever the lecture
 * is doing: waiting in line, being processed, or finished.
 */
export function RenameLectureDialog({ lecture, onClose }: Props) {
  return (
    <Dialog open={lecture !== null} onClose={onClose} title="Rename lecture">
      {/* Only mounted while open, and once per lecture: it always starts from the current title. */}
      {lecture && <RenameForm key={lecture.lecture_id} lecture={lecture} onClose={onClose} />}
    </Dialog>
  )
}

function RenameForm({ lecture, onClose }: { lecture: Lecture; onClose: () => void }) {
  const [value, setValue] = useState(lecture.title)
  const [problem, setProblem] = useState<string | null>(null)
  const rename = useRenameLecture()
  const toast = useToast()

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    const { title, error } = cleanLectureTitle(value)
    if (title === null) {
      setProblem(error)
      return
    }
    setProblem(null)
    if (title === lecture.title) {
      onClose()
      return
    }
    rename.mutate(
      { lecture, title },
      {
        onSuccess: () => {
          toast.success('Lecture renamed')
          onClose()
        },
      },
    )
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      <Field label="Title" error={problem} hint="Lectures in a course are listed in alphabetical order.">
        {(ids) => (
          <Input
            {...ids}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onFocus={(event) => event.target.select()}
            maxLength={LECTURE_TITLE_MAX}
            placeholder="e.g. CH 4: Markov chains"
            data-autofocus
            autoComplete="off"
            required
          />
        )}
      </Field>

      {rename.isError && (
        <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
          {errorMessage(rename.error)}
        </p>
      )}

      <div className="flex justify-end gap-2 pt-2">
        <Button variant="secondary" onClick={onClose} disabled={rename.isPending}>
          Cancel
        </Button>
        <Button type="submit" loading={rename.isPending}>
          Save
        </Button>
      </div>
    </form>
  )
}
