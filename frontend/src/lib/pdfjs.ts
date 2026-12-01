/**
 * The one place PDF.js is imported and configured.
 *
 * - The "legacy" build is used on purpose: it also runs on older phones and
 *   tablets, which students often have.
 * - The worker is bundled by Vite (`?url`) so parsing happens off the main thread.
 * - The runtime assets under /pdfjs are copied by scripts/copy-pdfjs-assets.mjs.
 */
import * as pdfjs from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

const assetBase = `${import.meta.env.BASE_URL}pdfjs/`

/** Options every `getDocument` call should include. */
export const pdfDocumentOptions = {
  cMapUrl: `${assetBase}cmaps/`,
  cMapPacked: true,
  standardFontDataUrl: `${assetBase}standard_fonts/`,
  wasmUrl: `${assetBase}wasm/`,
  iccUrl: `${assetBase}iccs/`,
  // Uploaded PDFs are untrusted input: keep the risky optional features off.
  enableXfa: false,
} as const

export { pdfjs }
export type { PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist'
