import { useState, type FormEvent } from 'react'
import { errorMessage } from '@/api/errors'
import { useCreateCourse, useUpdateCourse } from '@/api/queries'
import type { Course } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, Input, Textarea } from '@/components/ui/form'

const NAME_MAX = 120
const DESCRIPTION_MAX = 500

type CourseFormDialogProps = {
  open: boolean
  onClose: () => void
  /** Pass a course to rename/edit it. Leave out to create a new one. */
  course?: Course
  /** Called with the saved course after a successful create or edit. */
  onSaved?: (course: Course) => void
}

/** The "New course" and "Rename course" window. */
export function CourseFormDialog({ open, onClose, course, onSaved }: CourseFormDialogProps) {
  return (
    // The form is only mounted while open, so it starts fresh every time.
    <Dialog
      open={open}
      onClose={onClose}
      title={course ? 'Edit course' : 'Create a course'}
      description={
        course ? undefined : 'A course keeps the lectures for one class together. You can rename it later.'
      }
    >
      <CourseForm course={course} onClose={onClose} onSaved={onSaved} />
    </Dialog>
  )
}

function CourseForm({ course, onClose, onSaved }: Omit<CourseFormDialogProps, 'open'>) {
  const [name, setName] = useState(course?.name ?? '')
  const [description, setDescription] = useState(course?.description ?? '')
  const [nameError, setNameError] = useState<string | null>(null)
  const create = useCreateCourse()
  const update = useUpdateCourse()
  const saving = create.isPending || update.isPending
  const serverError = create.error ?? update.error

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault()
    const trimmedName = name.trim()
    if (!trimmedName) {
      setNameError('Give the course a name, for example "Stochastic Modeling".')
      return
    }
    setNameError(null)
    const body = { name: trimmedName, description: description.trim() }
    try {
      const saved = course
        ? await update.mutateAsync({ courseId: course.course_id, body })
        : await create.mutateAsync(body)
      // Close first: `onSaved` usually navigates to the course, and that must be the last word.
      onClose()
      onSaved?.(saved)
    } catch {
      // Shown below through `serverError`.
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      <Field label="Course name" error={nameError}>
        {(ids) => (
          <Input
            {...ids}
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={NAME_MAX}
            placeholder="e.g. Stochastic Modeling"
            data-autofocus
            autoComplete="off"
            required
          />
        )}
      </Field>
      <Field label="Description (optional)">
        {(ids) => (
          <Textarea
            {...ids}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            maxLength={DESCRIPTION_MAX}
            placeholder="Term, instructor, or anything that helps you recognise it"
            rows={3}
          />
        )}
      </Field>

      {serverError && (
        <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
          {errorMessage(serverError)}
        </p>
      )}

      <div className="flex justify-end gap-2 pt-2">
        <Button variant="secondary" onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" loading={saving}>
          {course ? 'Save changes' : 'Create course'}
        </Button>
      </div>
    </form>
  )
}
