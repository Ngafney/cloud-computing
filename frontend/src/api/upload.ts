import { MAX_PDF_BYTES } from '@/config'
import { formatBytes } from '@/lib/format'
import type { PresignedPost } from './types'

/** Checks a file before anything is sent. Returns a message, or null if it is fine. */
export function validatePdfFile(file: { name: string; size: number; type?: string }): string | null {
  const isPdfName = /\.pdf$/i.test(file.name)
  const isPdfType = !file.type || file.type === 'application/pdf'
  if (!isPdfName || !isPdfType) {
    return 'Only PDF files are supported. In PowerPoint or Keynote, use "Export as PDF" first.'
  }
  if (file.size === 0) return 'This file is empty.'
  if (file.size > MAX_PDF_BYTES) {
    return `This file is ${formatBytes(file.size)}. The limit is ${formatBytes(MAX_PDF_BYTES)}.`
  }
  return null
}

/**
 * Builds the form for an S3 presigned POST exactly as docs/API.md describes:
 * every entry of `fields` first, then the file, which must be the last entry.
 */
export function buildUploadForm(fields: Record<string, string>, file: Blob): FormData {
  const form = new FormData()
  for (const [name, value] of Object.entries(fields)) {
    form.append(name, value)
  }
  form.append('file', file)
  return form
}

export class UploadError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'UploadError'
  }
}

/** Reads the `<Code>` S3 puts in its XML error body and explains it in plain words. */
function describeStorageError(status: number, responseText: string): string {
  const code = /<Code>([^<]+)<\/Code>/.exec(responseText)?.[1] ?? ''
  const detail = /<Message>([^<]+)<\/Message>/.exec(responseText)?.[1] ?? ''
  if (code === 'EntityTooLarge') return 'This file is too large. The limit is 25 MB.'
  if (code === 'AccessDenied' && /expired/i.test(detail)) {
    return 'The upload link expired before the upload finished. Please try again.'
  }
  return `The upload was rejected by file storage (${code || `error ${status}`}). Please try again.`
}

type SendOptions = {
  /** Called with a number from 0 to 1 as bytes are sent. */
  onProgress?: (fraction: number) => void
  signal?: AbortSignal
}

/**
 * Step 2 of the upload flow: sends the file straight to S3.
 * No Authorization header is sent. The signed form fields are the credentials.
 */
export async function sendToPresignedPost(
  upload: PresignedPost,
  file: File,
  { onProgress, signal }: SendOptions = {},
): Promise<void> {
  const form = buildUploadForm(upload.fields, file)

  if (__USE_MOCK_API__) {
    const { mockUpload } = await import('@/mocks/server')
    return mockUpload(upload.url, form, { onProgress, signal })
  }

  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', upload.url)
    // Deliberately no request headers: the browser sets the multipart
    // Content-Type (with its boundary) itself, and S3 needs nothing else.
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress?.(event.loaded / event.total)
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(1)
        resolve()
      } else {
        reject(new UploadError(describeStorageError(xhr.status, xhr.responseText)))
      }
    }
    xhr.onerror = () =>
      reject(new UploadError('The upload was interrupted. Check your connection and try again.'))
    xhr.onabort = () => reject(new DOMException('Upload cancelled', 'AbortError'))
    if (signal) {
      if (signal.aborted) {
        reject(new DOMException('Upload cancelled', 'AbortError'))
        return
      }
      signal.addEventListener('abort', () => xhr.abort(), { once: true })
    }
    xhr.send(form)
  })
}
