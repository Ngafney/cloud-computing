import { FileText, UploadCloud, X } from 'lucide-react'
import {
  forwardRef,
  useId,
  useImperativeHandle,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
} from 'react'
import type { ProcessingMode } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form'
import { MAX_PDF_BYTES, MAX_SLIDES_PER_PDF } from '@/config'
import { useUploads } from '@/features/uploads'
import { cn } from '@/lib/cn'
import { formatBytes } from '@/lib/format'
import { LECTURE_TITLE_MAX, PROCESSING_MODES } from '@/lib/lecture'
import {
  batchSummary,
  isBatch,
  stageFiles,
  uploadDialogCopy,
  uploadEntries,
  type RejectedFile,
  type StagedFile,
} from '@/lib/uploadBatch'

export type UploadPanelHandle = {
  /** Opens the file picker, as if "Choose files" had been pressed. */
  openPicker: () => void
}

type UploadPanelProps = {
  courseId: string
  /** "large" invites the first upload into an empty course; "compact" is one quiet row under a list. */
  size?: 'large' | 'compact'
}

/**
 * Where lectures are added to a course. Drop PDFs on it, or pick them (the
 * page's "Upload lecture" button opens the same picker through the ref). A
 * small window then confirms the upload: one file can be given a title; a
 * whole pile of files is listed, named after the files, and started with one
 * button. Lectures that have to wait their turn queue up by themselves.
 */
export const UploadPanel = forwardRef<UploadPanelHandle, UploadPanelProps>(function UploadPanel(
  { courseId, size = 'compact' },
  ref,
) {
  const { enqueue } = useUploads()
  const [staged, setStaged] = useState<StagedFile[]>([])
  const [rejected, setRejected] = useState<RejectedFile[]>([])
  const [mode, setMode] = useState<ProcessingMode>('multimodal')
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const formId = useId()

  const openPicker = () => inputRef.current?.click()
  useImperativeHandle(ref, () => ({ openPicker: () => inputRef.current?.click() }), [])

  const addFiles = (files: File[]) => {
    const result = stageFiles(staged, files)
    setStaged(result.staged)
    setRejected(result.rejected)
  }

  const reset = () => {
    setStaged([])
    setRejected([])
  }

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    dragDepth.current = 0
    setDragging(false)
    addFiles(Array.from(event.dataTransfer.files))
  }

  const onDragEnter = (event: DragEvent<HTMLDivElement>) => {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    dragDepth.current += 1
    setDragging(true)
  }

  const onDragLeave = () => {
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setDragging(false)
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (staged.length === 0) return
    enqueue(courseId, uploadEntries(staged), mode)
    reset()
  }

  const remove = (id: string) => setStaged((current) => current.filter((item) => item.id !== id))

  const batch = isBatch(staged)
  const copy = uploadDialogCopy(staged.length)
  const selectedMode = PROCESSING_MODES.find((option) => option.value === mode)
  const limits = `PDF only · up to ${formatBytes(MAX_PDF_BYTES)} · up to ${MAX_SLIDES_PER_PDF} slides`
  const dropProps = { onDrop, onDragEnter, onDragLeave, onDragOver: (event: DragEvent) => event.preventDefault() }

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(event) => {
          if (event.target.files) addFiles(Array.from(event.target.files))
          event.target.value = '' // allow picking the same file again
        }}
      />

      {size === 'large' ? (
        <div
          {...dropProps}
          className={cn(
            'flex flex-col items-center rounded-xl border-2 border-dashed px-6 py-14 text-center transition-colors',
            dragging ? 'border-primary bg-accent-soft/60' : 'border-border-strong/60',
          )}
        >
          <div className="flex h-12 w-12 items-center justify-center rounded-full bg-accent-soft text-accent">
            <UploadCloud className="h-6 w-6" aria-hidden="true" />
          </div>
          <h2 className="mt-4 text-base font-semibold text-foreground">
            {dragging ? 'Drop the PDFs to add them' : 'Upload your first lectures'}
          </h2>
          <p className="mt-1.5 max-w-md text-sm text-muted-foreground">
            Drag one lecture PDF here, or a whole course’s chapters at once. Every slide gets a clear explanation,
            and each lecture gets a study guide, flashcards, quizzes and a tutor.
          </p>
          <Button className="mt-5" onClick={openPicker}>
            Choose PDF files
          </Button>
          <p className="mt-4 text-xs text-subtle-foreground">
            {limits}. Export PowerPoint or Keynote slides to PDF first.
          </p>
        </div>
      ) : (
        <div
          {...dropProps}
          className={cn(
            'flex items-center gap-3 rounded-xl border border-dashed py-2 pl-4 pr-2 transition-colors',
            dragging ? 'border-primary bg-accent-soft/60' : 'border-border-strong/60',
          )}
        >
          <UploadCloud className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <p className="min-w-0 flex-1 text-[13px] text-muted-foreground">
            <span className="font-medium text-foreground">
              {dragging ? 'Drop the PDFs to add them' : 'Drag lecture PDFs here, one or many'}
            </span>
            <span className="hidden sm:inline"> · {limits}</span>
          </p>
          <Button variant="ghost" size="sm" onClick={openPicker}>
            Choose files
          </Button>
        </div>
      )}

      <Dialog
        open={staged.length > 0 || rejected.length > 0}
        onClose={reset}
        title={copy.title}
        description={copy.description}
        className="max-w-lg"
        footer={
          staged.length > 0 ? (
            <>
              <Button variant="secondary" onClick={reset}>
                Cancel
              </Button>
              <Button type="submit" form={formId} data-autofocus={batch ? true : undefined}>
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                {copy.confirm}
              </Button>
            </>
          ) : (
            <>
              <Button variant="secondary" onClick={reset}>
                Close
              </Button>
              <Button
                data-autofocus
                onClick={() => {
                  reset()
                  // After this window has closed: the picker belongs to the page behind it.
                  window.setTimeout(openPicker, 0)
                }}
              >
                Choose another file
              </Button>
            </>
          )
        }
      >
        {rejected.length > 0 && (
          <ul
            role="alert"
            className="max-h-32 space-y-1 overflow-y-auto rounded-lg bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger"
          >
            {rejected.map((file, index) => (
              <li key={`${file.name}-${index}`}>
                <span className="font-medium">{file.name}:</span> {file.reason}
              </li>
            ))}
          </ul>
        )}

        {staged.length > 0 && (
          <form id={formId} onSubmit={onSubmit} className={cn('space-y-5', rejected.length > 0 && 'mt-4')}>
            {batch ? (
              <div>
                <div className="mb-1.5 flex items-baseline justify-between gap-3">
                  <p className="text-[13px] font-medium text-foreground">Lectures to add</p>
                  <p className="text-xs text-muted-foreground">{batchSummary(staged)}</p>
                </div>
                {/* A whole course fits: the list scrolls, the buttons stay in view. */}
                <ul
                  aria-label="Lectures to add"
                  className="max-h-64 divide-y divide-border overflow-y-auto rounded-lg border border-border"
                >
                  {staged.map((item) => (
                    <li key={item.id} className="flex items-center gap-3 py-1.5 pl-3 pr-1.5">
                      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm text-foreground">{item.title}</p>
                        <p className="truncate text-xs text-muted-foreground">
                          {item.file.name} · {formatBytes(item.file.size)}
                        </p>
                      </div>
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => remove(item.id)}
                        aria-label={`Remove ${item.file.name}`}
                        title="Remove"
                      >
                        <X className="h-4 w-4" aria-hidden="true" />
                      </Button>
                    </li>
                  ))}
                </ul>
                <p className="mt-2 text-[13px] text-muted-foreground">
                  They are uploaded in this order and processed two at a time. The others wait in line and start
                  by themselves, so you can add them all now.
                </p>
              </div>
            ) : (
              <ul className="space-y-3">
                {staged.map((item) => (
                  <li key={item.id} className="flex items-start gap-3">
                    <FileText
                      className="mt-2 hidden h-[18px] w-[18px] shrink-0 text-muted-foreground sm:block"
                      aria-hidden="true"
                    />
                    <div className="min-w-0 flex-1">
                      <Input
                        value={item.title}
                        onChange={(event) =>
                          setStaged((current) =>
                            current.map((s) => (s.id === item.id ? { ...s, title: event.target.value } : s)),
                          )
                        }
                        maxLength={LECTURE_TITLE_MAX}
                        aria-label={`Lecture title for ${item.file.name}`}
                        placeholder="Lecture title"
                        data-autofocus
                      />
                      <p className="mt-1 truncate text-xs text-muted-foreground">
                        {item.file.name} · {formatBytes(item.file.size)}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="mt-0.5"
                      onClick={() => remove(item.id)}
                      aria-label={`Remove ${item.file.name}`}
                      title="Remove"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </li>
                ))}
              </ul>
            )}

            <Field
              label={batch ? 'How should the slides be read? (applies to all of them)' : 'How should the slides be read?'}
              hint={selectedMode?.help}
            >
              {(ids) => (
                <Select {...ids} value={mode} onChange={(event) => setMode(event.target.value as ProcessingMode)}>
                  {PROCESSING_MODES.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </form>
        )}
      </Dialog>
    </>
  )
})
