import { useCallback, useEffect, useState } from 'react'
import { api } from '@/api/client'
import { ApiError, errorMessage } from '@/api/errors'
import { pdfDocumentOptions, pdfjs, type PDFDocumentLoadingTask, type PDFDocumentProxy } from '@/lib/pdfjs'

export type PdfState =
  | { status: 'loading'; /** 0 to 1, or null when the size is unknown */ progress: number | null }
  | { status: 'ready'; doc: PDFDocumentProxy }
  | { status: 'error'; message: string }

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** Reads the whole response, reporting progress when the server says how big the file is. */
async function readAll(response: Response, onProgress: (fraction: number | null) => void): Promise<Uint8Array> {
  const total = Number(response.headers.get('Content-Length')) || 0
  if (!response.body) return new Uint8Array(await response.arrayBuffer())

  const reader = response.body.getReader()
  const chunks: Uint8Array[] = []
  let received = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    chunks.push(value)
    received += value.length
    onProgress(total > 0 ? Math.min(1, received / total) : null)
  }
  const bytes = new Uint8Array(received)
  let offset = 0
  for (const chunk of chunks) {
    bytes.set(chunk, offset)
    offset += chunk.length
  }
  return bytes
}

/**
 * Downloads the original PDF.
 *
 * `GET /lectures/{id}/pdf` returns a presigned link that only works for five
 * minutes, so a new link is requested every time, and the whole file is
 * downloaded straight away (after that, nothing can expire while you read).
 * If storage answers 403 (an expired link) or the download breaks off, one
 * more attempt is made with a fresh link.
 */
async function downloadPdf(
  lectureId: string,
  signal: AbortSignal,
  onProgress: (fraction: number | null) => void,
): Promise<Uint8Array> {
  let lastError: unknown = null
  for (let attempt = 0; attempt < 2; attempt++) {
    const { url } = await api.getLecturePdfUrl(lectureId, signal)
    try {
      // No Authorization header: the signature in the link is the permission.
      const response = await fetch(url, { signal })
      if (response.status === 403) {
        lastError = new Error('The link to this PDF expired. Please try again.')
        continue
      }
      if (!response.ok) {
        throw new ApiError(response.status, 'pdf_download_failed', `The PDF could not be downloaded (error ${response.status}).`)
      }
      return await readAll(response, onProgress)
    } catch (error) {
      if (isAbort(error) || error instanceof ApiError) throw error
      lastError = new Error('The PDF download was interrupted. Check your connection and try again.')
    }
  }
  throw lastError
}

function describeError(error: unknown): string {
  const name = error instanceof Error ? error.name : ''
  if (name === 'PasswordException') return 'This PDF is password-protected, so it can’t be shown here.'
  if (name === 'InvalidPDFException') return 'This file is damaged or is not a valid PDF.'
  return errorMessage(error, 'The PDF could not be opened.')
}

/**
 * Loads a lecture's original PDF and opens it with PDF.js.
 * `enabled` should be false until the file has actually been uploaded.
 */
export function usePdfDocument(lectureId: string | undefined, enabled: boolean): PdfState & { retry: () => void } {
  const [attempt, setAttempt] = useState(0)
  const requestKey = `${lectureId ?? ''}:${attempt}`
  const [result, setResult] = useState<{ key: string; state: PdfState } | null>(null)

  useEffect(() => {
    if (!lectureId || !enabled) return
    let cancelled = false
    const controller = new AbortController()
    let task: PDFDocumentLoadingTask | null = null
    const publish = (state: PdfState) => {
      if (!cancelled) setResult({ key: requestKey, state })
    }

    void (async () => {
      try {
        const bytes = await downloadPdf(lectureId, controller.signal, (progress) =>
          publish({ status: 'loading', progress }),
        )
        if (cancelled) return
        task = pdfjs.getDocument({ ...pdfDocumentOptions, data: bytes })
        const doc = await task.promise
        publish({ status: 'ready', doc })
      } catch (error) {
        if (!isAbort(error)) publish({ status: 'error', message: describeError(error) })
      }
    })()

    return () => {
      cancelled = true
      controller.abort()
      void task?.destroy()
    }
  }, [lectureId, enabled, requestKey])

  const retry = useCallback(() => setAttempt((n) => n + 1), [])
  const state: PdfState = result?.key === requestKey ? result.state : { status: 'loading', progress: null }
  return { ...state, retry }
}
