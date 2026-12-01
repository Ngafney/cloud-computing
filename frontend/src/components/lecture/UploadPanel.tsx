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
import { validatePdfFile } from '@/api/upload'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form'
import { MAX_PDF_BYTES, MAX_SLIDES_PER_PDF } from '@/config'
import { useUploads } from '@/features/uploads'
import { cn } from '@/lib/cn'
import { formatBytes, pluralize, titleFromFilename } from '@/lib/format'
import { PROCESSING_MODES } from '@/lib/lecture'

type StagedFile = { id: string; file: File; title: string }
type RejectedFile = { name: string; reason: string }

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
 * small window then asks for the titles and how the slides should be read,
 * and the upload starts.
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

  const addFiles = (files: Iterable<File>) => {
    const accepted: StagedFile[] = []
    const refused: RejectedFile[] = []
    for (const file of files) {
      const problem = validatePdfFile(file)
      if (problem) refused.push({ name: file.name, reason: problem })
      else accepted.push({ id: crypto.randomUUID(), file, title: titleFromFilename(file.name) })
    }
    setStaged((current) => [...current, ...accepted])
    setRejected(refused)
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
    enqueue(
      courseId,
      staged.map(({ file, title }) => ({ file, title: title.trim() || titleFromFilename(file.name) })),
      mode,
    )
    reset()
  }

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
            {dragging ? 'Drop the PDF to add it' : 'Upload your first lecture'}
          </h2>
          <p className="mt-1.5 max-w-md text-sm text-muted-foreground">
            Drag a lecture PDF here. Every slide gets a clear explanation, and the lecture gets a study guide,
            flashcards, quizzes and a tutor.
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
              {dragging ? 'Drop the PDF to add it' : 'Drag a lecture PDF here'}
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
        title={staged.length > 0 ? `Upload ${pluralize(staged.length, 'lecture')}` : 'That file can’t be uploaded'}
        description={staged.length > 0 ? 'Check the title, then start the upload.' : undefined}
        className="max-w-lg"
        footer={
          staged.length > 0 ? (
            <>
              <Button variant="secondary" onClick={reset}>
                Cancel
              </Button>
              <Button type="submit" form={formId}>
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                Upload {pluralize(staged.length, 'lecture')}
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
          <ul role="alert" className="space-y-1 rounded-lg bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger">
            {rejected.map((file, index) => (
              <li key={`${file.name}-${index}`}>
                <span className="font-medium">{file.name}:</span> {file.reason}
              </li>
            ))}
          </ul>
        )}

        {staged.length > 0 && (
          <form id={formId} onSubmit={onSubmit} className={cn('space-y-5', rejected.length > 0 && 'mt-4')}>
            <ul className="space-y-3">
              {staged.map((item, index) => (
                <li key={item.id} className="flex items-start gap-3">
                  <FileText className="mt-2 hidden h-[18px] w-[18px] shrink-0 text-muted-foreground sm:block" aria-hidden="true" />
                  <div className="min-w-0 flex-1">
                    <Input
                      value={item.title}
                      onChange={(event) =>
                        setStaged((current) =>
                          current.map((s) => (s.id === item.id ? { ...s, title: event.target.value } : s)),
                        )
                      }
                      maxLength={200}
                      aria-label={`Lecture title for ${item.file.name}`}
                      placeholder="Lecture title"
                      data-autofocus={index === 0 ? true : undefined}
                    />
                    <p className="mt-1 truncate text-xs text-muted-foreground">
                      {item.file.name} · {formatBytes(item.file.size)}
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="mt-0.5"
                    onClick={() => setStaged((current) => current.filter((s) => s.id !== item.id))}
                    aria-label={`Remove ${item.file.name}`}
                    title="Remove"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                  </Button>
                </li>
              ))}
            </ul>

            <Field label="How should the slides be read?" hint={selectedMode?.help}>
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
