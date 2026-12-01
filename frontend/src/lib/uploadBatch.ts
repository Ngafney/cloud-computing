import { validatePdfFile } from '@/api/upload'
import { formatBytes, pluralize, titleFromFilename } from './format'
import { compareTitles } from './lecture'

/**
 * The logic behind the upload window, kept free of React so it can be tested
 * (uploadBatch.test.ts).
 *
 * One file: the window asks for its title. Several files: nobody wants to
 * fill in fourteen titles, so each lecture is named after its file, one
 * reading mode applies to all of them, and one button starts the lot.
 */

type FileLike = { name: string; size: number; type?: string }

export type StagedFile<F extends FileLike = File> = { id: string; file: F; title: string }
export type RejectedFile = { name: string; reason: string }

const sameFile = (a: FileLike, b: FileLike) => a.name === b.name && a.size === b.size

/**
 * Adds picked or dropped files to the ones already in the window.
 *
 * Files that cannot be uploaded (not a PDF, empty, too large) are returned
 * with the reason, and so is a file that is already in the list. The list is
 * kept in the natural order of the file names ("CH 2" before "CH 10"): that is
 * the order they are uploaded in, and therefore the order they are processed in.
 */
export function stageFiles<F extends FileLike>(
  current: StagedFile<F>[],
  added: Iterable<F>,
  newId: () => string = () => crypto.randomUUID(),
): { staged: StagedFile<F>[]; rejected: RejectedFile[] } {
  const staged = [...current]
  const rejected: RejectedFile[] = []
  for (const file of added) {
    const problem = validatePdfFile(file)
    if (problem) {
      rejected.push({ name: file.name, reason: problem })
    } else if (staged.some((item) => sameFile(item.file, file))) {
      rejected.push({ name: file.name, reason: 'This file is already in the list.' })
    } else {
      staged.push({ id: newId(), file, title: titleFromFilename(file.name) })
    }
  }
  staged.sort((a, b) => compareTitles(a.file.name, b.file.name))
  return { staged, rejected }
}

/** More than one file: titles come from the file names and are not asked for. */
export function isBatch(staged: readonly unknown[]): boolean {
  return staged.length > 1
}

/** What is handed to the upload manager: every file with the title its lecture gets. */
export function uploadEntries<F extends FileLike>(staged: StagedFile<F>[]): { file: F; title: string }[] {
  return staged.map(({ file, title }) => ({ file, title: title.trim() || titleFromFilename(file.name) }))
}

/** "14 PDFs · 86 MB" */
export function batchSummary(staged: StagedFile<FileLike>[]): string {
  const bytes = staged.reduce((sum, item) => sum + item.file.size, 0)
  return `${pluralize(staged.length, 'PDF')} · ${formatBytes(bytes)}`
}

/** The words of the upload window for 0 (only refused files), 1 or several files. */
export function uploadDialogCopy(count: number): { title: string; description?: string; confirm: string } {
  const confirm = `Upload ${pluralize(count, 'lecture')}`
  if (count < 1) return { title: 'That file can’t be uploaded', confirm }
  if (count === 1) return { title: confirm, description: 'Check the title, then start the upload.', confirm }
  return {
    title: confirm,
    description: 'Each lecture is named after its file. You can rename a lecture afterwards.',
    confirm,
  }
}
