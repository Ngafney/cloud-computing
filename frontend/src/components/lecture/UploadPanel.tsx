import { FileText, UploadCloud, X } from 'lucide-react'
import { useId, useRef, useState, type DragEvent, type FormEvent } from 'react'
import type { ProcessingMode } from '@/api/types'
import { validatePdfFile } from '@/api/upload'
import { Button } from '@/components/ui/button'
import { Field, Input, Select } from '@/components/ui/form'
import { Card } from '@/components/ui/primitives'
import { MAX_PDF_BYTES, MAX_SLIDES_PER_PDF } from '@/config'
import { useUploads } from '@/features/uploads'
import { cn } from '@/lib/cn'
import { formatBytes, pluralize, titleFromFilename } from '@/lib/format'
import { PROCESSING_MODES } from '@/lib/lecture'

type StagedFile = { id: string; file: File; title: string }
type RejectedFile = { name: string; reason: string }

/**
 * Where lectures are added to a course: drop PDFs (or pick them), check the
 * titles, choose how they should be processed, then upload.
 */
export function UploadPanel({ courseId }: { courseId: string }) {
  const { enqueue } = useUploads()
  const [staged, setStaged] = useState<StagedFile[]>([])
  const [rejected, setRejected] = useState<RejectedFile[]>([])
  const [mode, setMode] = useState<ProcessingMode>('multimodal')
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const inputId = useId()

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
    setStaged([])
    setRejected([])
  }

  const selectedMode = PROCESSING_MODES.find((option) => option.value === mode)

  return (
    <Card className="overflow-hidden">
      <div
        onDrop={onDrop}
        onDragOver={(event) => event.preventDefault()}
        onDragEnter={onDragEnter}
        onDragLeave={onDragLeave}
        className={cn(
          'm-3 flex flex-col items-center rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors',
          dragging ? 'border-primary bg-accent-soft/60' : 'border-border-strong/60',
        )}
      >
        <div className="flex h-11 w-11 items-center justify-center rounded-full bg-muted text-muted-foreground">
          <UploadCloud className="h-5 w-5" aria-hidden="true" />
        </div>
        <p className="mt-3 text-[15px] font-medium text-foreground">
          {dragging ? 'Drop the PDF to add it' : 'Drag a lecture PDF here'}
        </p>
        <p className="mt-1 text-[13px] text-muted-foreground">
          PDF only · up to {formatBytes(MAX_PDF_BYTES)} · up to {MAX_SLIDES_PER_PDF} slides. Export PowerPoint
          or Keynote slides to PDF first.
        </p>
        <input
          ref={inputRef}
          id={inputId}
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
        <Button variant="secondary" className="mt-4" onClick={() => inputRef.current?.click()}>
          Choose PDF files
        </Button>
      </div>

      {rejected.length > 0 && (
        <ul role="alert" className="mx-3 mb-3 space-y-1 rounded-lg bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger">
          {rejected.map((file, index) => (
            <li key={`${file.name}-${index}`}>
              <span className="font-medium">{file.name}:</span> {file.reason}
            </li>
          ))}
        </ul>
      )}

      {staged.length > 0 && (
        <form onSubmit={onSubmit} className="border-t border-border p-4">
          <h3 className="text-sm font-semibold text-foreground">Ready to upload</h3>
          <ul className="mt-3 space-y-3">
            {staged.map((item) => (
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

          <div className="mt-5 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <Field label="How should the slides be read?" hint={selectedMode?.help} className="sm:max-w-md sm:flex-1">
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
            <div className="flex shrink-0 gap-2">
              <Button
                variant="ghost"
                onClick={() => {
                  setStaged([])
                  setRejected([])
                }}
              >
                Clear
              </Button>
              <Button type="submit">
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                Upload {pluralize(staged.length, 'lecture')}
              </Button>
            </div>
          </div>
        </form>
      )}
    </Card>
  )
}
