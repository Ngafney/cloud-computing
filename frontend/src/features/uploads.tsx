/**
 * Upload manager.
 *
 * Lives above the pages so an upload keeps going while you move around the
 * app. Files are sent one at a time (kind to slow connections and to the
 * backend's limits). The steps for each file follow docs/API.md:
 *   1. POST /lectures/upload  -> creates the lecture, returns a presigned POST
 *   2. POST the file straight to S3
 *   3. S3 starts processing by itself; we then poll the lecture's status
 */
import { useQueryClient } from '@tanstack/react-query'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { api } from '@/api/client'
import { errorMessage } from '@/api/errors'
import { queryKeys } from '@/api/queries'
import type { Lecture, ProcessingMode } from '@/api/types'
import { sendToPresignedPost } from '@/api/upload'
import { useToast } from '@/components/ui/toast'

export type UploadPhase = 'waiting' | 'creating' | 'uploading' | 'done' | 'error'

export type UploadItem = {
  localId: string
  courseId: string
  file: File
  title: string
  mode: ProcessingMode
  phase: UploadPhase
  /** 0 to 1, while `phase` is "uploading". */
  progress: number
  /** Known once step 1 has succeeded. */
  lectureId: string | null
  error: string | null
  finishedAt: number | null
}

type UploadsContextValue = {
  items: UploadItem[]
  /** Adds files to the queue and starts uploading. */
  enqueue: (courseId: string, files: { file: File; title: string }[], mode: ProcessingMode) => void
  /** Removes a failed upload from the list. */
  dismiss: (localId: string) => void
}

const UploadsContext = createContext<UploadsContextValue | null>(null)

/** After the file reaches S3, processing should start within moments. Stop waiting after this long. */
const AWAIT_PROCESSING_MS = 2 * 60 * 1000

export function UploadsProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const toast = useToast()
  const [items, setItems] = useState<UploadItem[]>([])
  const queue = useRef<UploadItem[]>([])
  const running = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const patch = useCallback((localId: string, changes: Partial<UploadItem>) => {
    if (!mounted.current) return
    setItems((current) => current.map((item) => (item.localId === localId ? { ...item, ...changes } : item)))
  }, [])

  const uploadOne = useCallback(
    async (item: UploadItem) => {
      const { localId, courseId, file, title, mode } = item
      let lecture: Lecture | null = null
      patch(localId, { phase: 'creating' })
      try {
        const response = await api.requestUpload({
          course_id: courseId,
          title,
          filename: file.name,
          file_size: file.size,
          processing_mode: mode,
        })
        lecture = response.lecture
        const created = response.lecture
        patch(localId, { phase: 'uploading', lectureId: created.lecture_id, progress: 0 })
        // Show the new lecture in its course right away.
        queryClient.setQueryData<Lecture[]>(queryKeys.lectures(courseId), (old) =>
          old ? [created, ...old.filter((l) => l.lecture_id !== created.lecture_id)] : old,
        )
        void queryClient.invalidateQueries({ queryKey: queryKeys.courses })

        let lastPercent = -1
        await sendToPresignedPost(response.upload, file, {
          onProgress: (fraction) => {
            const percent = Math.round(fraction * 100)
            if (percent !== lastPercent) {
              lastPercent = percent
              patch(localId, { progress: fraction })
            }
          },
        })

        patch(localId, { phase: 'done', progress: 1, finishedAt: Date.now() })
        void queryClient.invalidateQueries({ queryKey: queryKeys.lectures(courseId) })
        toast.success('Upload complete', `"${title}" is now being processed.`)
      } catch (error) {
        const message = errorMessage(error, 'The upload failed. Please try again.')
        patch(localId, { phase: 'error', error: message })
        if (mounted.current) toast.error(`Couldn't upload "${title}"`, message)
        if (lecture) {
          // Don't leave a lecture without a file behind: it would still count
          // towards the 20-lecture limit.
          try {
            await api.deleteLecture(lecture.lecture_id)
          } catch {
            // Best effort. The row stays visible as "Upload incomplete" and can be deleted by hand.
          }
          void queryClient.invalidateQueries({ queryKey: queryKeys.lectures(courseId) })
          void queryClient.invalidateQueries({ queryKey: queryKeys.courses })
        }
      }
    },
    [patch, queryClient, toast],
  )

  const run = useCallback(async () => {
    if (running.current) return
    running.current = true
    try {
      while (mounted.current) {
        const next = queue.current.shift()
        if (!next) break
        await uploadOne(next)
      }
    } finally {
      running.current = false
    }
  }, [uploadOne])

  const enqueue = useCallback<UploadsContextValue['enqueue']>(
    (courseId, files, mode) => {
      const added: UploadItem[] = files.map(({ file, title }) => ({
        localId: crypto.randomUUID(),
        courseId,
        file,
        title,
        mode,
        phase: 'waiting',
        progress: 0,
        lectureId: null,
        error: null,
        finishedAt: null,
      }))
      queue.current.push(...added)
      setItems((current) => [...current, ...added])
      void run()
    },
    [run],
  )

  const dismiss = useCallback((localId: string) => {
    setItems((current) => current.filter((item) => item.localId !== localId))
  }, [])

  // Warn before closing the tab in the middle of an upload.
  const busy = items.some((i) => i.phase === 'waiting' || i.phase === 'creating' || i.phase === 'uploading')
  useEffect(() => {
    if (!busy) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [busy])

  const value = useMemo(() => ({ items, enqueue, dismiss }), [items, enqueue, dismiss])
  return <UploadsContext.Provider value={value}>{children}</UploadsContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useUploads(): UploadsContextValue {
  const value = useContext(UploadsContext)
  if (!value) throw new Error('useUploads must be used inside <UploadsProvider>')
  return value
}

/** The upload this browser tab started for a lecture, if there is one. */
// eslint-disable-next-line react-refresh/only-export-components
export function useUploadForLecture(lectureId: string | undefined): UploadItem | undefined {
  const { items } = useUploads()
  return lectureId ? items.find((item) => item.lectureId === lectureId) : undefined
}

/**
 * True for a short while after this tab finished sending a lecture's file:
 * S3 has the file, and the backend is about to pick it up.
 */
// eslint-disable-next-line react-refresh/only-export-components
export function isAwaitingProcessing(upload: UploadItem | undefined, now: number = Date.now()): boolean {
  return upload?.phase === 'done' && upload.finishedAt !== null && now - upload.finishedAt < AWAIT_PROCESSING_MS
}
