import { describe, expect, it } from 'vitest'
import { MAX_PDF_BYTES } from '@/config'
import { batchSummary, isBatch, stageFiles, uploadDialogCopy, uploadEntries, type StagedFile } from './uploadBatch'

type TestFile = { name: string; size: number; type?: string }

const pdf = (name: string, size = 1024 * 1024): TestFile => ({ name, size, type: 'application/pdf' })

/** Ids "f1", "f2", ... so the tests can tell files apart. */
function ids(): () => string {
  let next = 0
  return () => `f${++next}`
}

function stage(files: TestFile[], current: StagedFile<TestFile>[] = []) {
  return stageFiles(current, files, ids())
}

describe('the upload window', () => {
  it('takes a whole pile of PDFs at once and names each lecture after its file', () => {
    const chapters = Array.from({ length: 14 }, (_, index) => pdf(`CH_${index + 1}-slides.pdf`))
    const { staged, rejected } = stage(chapters)
    expect(rejected).toEqual([])
    expect(staged).toHaveLength(14)
    expect(isBatch(staged)).toBe(true)
    expect(staged[0]).toMatchObject({ title: 'CH 1 slides', file: { name: 'CH_1-slides.pdf' } })
    expect(new Set(staged.map((item) => item.id)).size).toBe(14)

    // One confirmation for all of them: what goes to the upload manager.
    const entries = uploadEntries(staged)
    expect(entries).toHaveLength(14)
    expect(entries.map((entry) => entry.title).slice(0, 3)).toEqual(['CH 1 slides', 'CH 2 slides', 'CH 3 slides'])
    expect(entries.every((entry, index) => entry.file === staged[index]!.file)).toBe(true)
  })

  it('keeps the files in chapter order, however they were dropped', () => {
    const { staged } = stage([pdf('CH 10.pdf'), pdf('ch 2.pdf'), pdf('CH 1.pdf'), pdf('Appendix.pdf'), pdf('CH 9.pdf')])
    // That is the order they are uploaded in, and so the order they are processed in.
    expect(staged.map((item) => item.file.name)).toEqual(['Appendix.pdf', 'CH 1.pdf', 'ch 2.pdf', 'CH 9.pdf', 'CH 10.pdf'])
  })

  it('refuses what cannot be uploaded and says why, without losing the good files', () => {
    const { staged, rejected } = stage([
      pdf('week-1.pdf'),
      { name: 'slides.pptx', size: 2048, type: 'application/vnd.ms-powerpoint' },
      pdf('empty.pdf', 0),
      pdf('huge.pdf', MAX_PDF_BYTES + 1),
      pdf('week-2.pdf'),
    ])
    expect(staged.map((item) => item.file.name)).toEqual(['week-1.pdf', 'week-2.pdf'])
    expect(rejected.map((file) => file.name)).toEqual(['slides.pptx', 'empty.pdf', 'huge.pdf'])
    expect(rejected[0]!.reason).toMatch(/Only PDF files/)
    expect(rejected[1]!.reason).toBe('This file is empty.')
    expect(rejected[2]!.reason).toMatch(/The limit is 25 MB/)
  })

  it('adds to what is already in the window and skips a file that is there already', () => {
    const first = stage([pdf('CH 2.pdf'), pdf('CH 3.pdf')])
    const second = stageFiles(first.staged, [pdf('CH 1.pdf'), pdf('CH 2.pdf'), pdf('CH 2.pdf', 555)], () => 'new')
    expect(second.staged.map((item) => item.file.name)).toEqual(['CH 1.pdf', 'CH 2.pdf', 'CH 2.pdf', 'CH 3.pdf'])
    // Same name and size = the same file, dropped twice. Same name, other size = a different file.
    expect(second.rejected).toEqual([{ name: 'CH 2.pdf', reason: 'This file is already in the list.' }])
    // The ones that were there keep their ids (and any title typed for them).
    expect(second.staged.filter((item) => item.id !== 'new').map((item) => item.id)).toEqual(['f1', 'f2'])
    expect(first.staged).toHaveLength(2) // the list passed in is not changed
  })

  it('asks for a title only when there is one file', () => {
    const { staged } = stage([pdf('lecture_04-bayes.pdf')])
    expect(isBatch(staged)).toBe(false)
    expect(isBatch([])).toBe(false)
    // The title can be edited; an emptied field falls back to the file name.
    expect(uploadEntries([{ ...staged[0]!, title: '  Bayes’ theorem ' }])[0]!.title).toBe('Bayes’ theorem')
    expect(uploadEntries([{ ...staged[0]!, title: '   ' }])[0]!.title).toBe('Lecture 04 bayes')
  })

  it('words the window for one file, many files, and only refused files', () => {
    expect(uploadDialogCopy(1)).toEqual({
      title: 'Upload 1 lecture',
      description: 'Check the title, then start the upload.',
      confirm: 'Upload 1 lecture',
    })
    const many = uploadDialogCopy(14)
    expect(many.title).toBe('Upload 14 lectures')
    expect(many.confirm).toBe('Upload 14 lectures') // one button for the lot
    expect(many.description).toMatch(/named after its file/)
    expect(uploadDialogCopy(0).title).toBe('That file can’t be uploaded')
    expect(uploadDialogCopy(0).description).toBeUndefined()
  })

  it('sums up a batch', () => {
    const { staged } = stage([pdf('a.pdf', 3 * 1024 * 1024), pdf('b.pdf', 5.5 * 1024 * 1024), pdf('c.pdf', 512 * 1024)])
    expect(batchSummary(staged)).toBe('3 PDFs · 9 MB')
    expect(batchSummary(stage([pdf('a.pdf', 2048)]).staged)).toBe('1 PDF · 2 KB')
  })
})
