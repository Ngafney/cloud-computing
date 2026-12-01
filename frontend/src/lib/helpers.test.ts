import { describe, expect, it } from 'vitest'
import {
  formatBytes,
  formatCost,
  formatDuration,
  formatRelative,
  greeting,
  pluralize,
  titleFromFilename,
} from './format'
import {
  canOpenViewer,
  cleanLectureTitle,
  compareTitles,
  isActiveStatus,
  LECTURE_TITLE_MAX,
  progressLabel,
  progressPercent,
  queueLabel,
  queueSentence,
  sortByRecent,
  sortByTitle,
  statusLabel,
} from './lecture'
import { apiUrlFromRuntimeConfig, joinUrl, normalizeBaseUrl } from './url'

describe('format helpers', () => {
  it('formats file sizes', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2 KB')
    expect(formatBytes(25 * 1024 * 1024)).toBe('25 MB')
    expect(formatBytes(3.5 * 1024 * 1024)).toBe('3.5 MB')
  })

  it('formats durations', () => {
    expect(formatDuration(null)).toBe('–')
    expect(formatDuration(450)).toBe('450 ms')
    expect(formatDuration(14_200)).toBe('14.2 s')
    expect(formatDuration(83_000)).toBe('1m 23s')
  })

  it('formats small costs with enough digits to be useful', () => {
    expect(formatCost(0)).toBe('$0.00')
    expect(formatCost(0.0011)).toBe('$0.0011')
    expect(formatCost(0.25)).toBe('$0.250')
  })

  it('formats relative times', () => {
    const now = Date.parse('2026-01-10T12:00:00Z')
    expect(formatRelative('2026-01-10T11:59:50Z', now)).toBe('just now')
    expect(formatRelative('2026-01-10T11:55:00Z', now)).toBe('5 minutes ago')
    expect(formatRelative('2026-01-10T09:00:00Z', now)).toBe('3 hours ago')
    expect(formatRelative('2026-01-08T12:00:00Z', now)).toBe('2 days ago')
    expect(formatRelative(null, now)).toBe('–')
  })

  it('greets by the time of day', () => {
    const at = (hour: number) => greeting(new Date(2026, 0, 10, hour, 30))
    expect(at(5)).toBe('Good morning')
    expect(at(11)).toBe('Good morning')
    expect(at(12)).toBe('Good afternoon')
    expect(at(17)).toBe('Good afternoon')
    expect(at(18)).toBe('Good evening')
    expect(at(2)).toBe('Good evening')
  })

  it('pluralises and builds titles from file names', () => {
    expect(pluralize(1, 'lecture')).toBe('1 lecture')
    expect(pluralize(3, 'lecture')).toBe('3 lectures')
    expect(titleFromFilename('lecture_04-bayes.PDF')).toBe('Lecture 04 bayes')
    expect(titleFromFilename('.pdf')).toBe('Untitled lecture')
  })
})

describe('lecture status helpers', () => {
  it('knows which statuses need polling', () => {
    expect(isActiveStatus('queued')).toBe(true)
    expect(isActiveStatus('processing')).toBe(true)
    expect(isActiveStatus('generating_study_guide')).toBe(true)
    expect(isActiveStatus('awaiting_upload')).toBe(false)
    expect(isActiveStatus('completed')).toBe(false)
    expect(isActiveStatus('failed')).toBe(false)
  })

  it('turns slide counts into a progress percentage', () => {
    expect(progressPercent({ status: 'queued', slide_count: null, processed_slides: 0 })).toBeNull()
    expect(progressPercent({ status: 'processing', slide_count: null, processed_slides: 0 })).toBeNull()
    expect(progressPercent({ status: 'processing', slide_count: 30, processed_slides: 0 })).toBe(5)
    expect(progressPercent({ status: 'processing', slide_count: 30, processed_slides: 15 })).toBe(48)
    expect(progressPercent({ status: 'processing', slide_count: 30, processed_slides: 30 })).toBe(90)
    expect(progressPercent({ status: 'generating_study_guide', slide_count: 30, processed_slides: 30 })).toBe(94)
    expect(progressPercent({ status: 'completed', slide_count: 30, processed_slides: 30 })).toBe(100)
  })

  it('describes progress in words', () => {
    expect(progressLabel({ status: 'processing', slide_count: 30, processed_slides: 12 })).toBe(
      'Explaining slides: 12 of 30 done',
    )
    expect(progressLabel({ status: 'processing', slide_count: null, processed_slides: 0 })).toBe('Reading the PDF')
  })

  it('shows a waiting lecture with its place in line', () => {
    expect(queueLabel(1)).toBe('next in line')
    expect(queueLabel(3)).toBe('#3 in line')
    expect(queueLabel(12)).toBe('#12 in line')
    for (const unknown of [null, undefined, 0, -2, Number.NaN]) expect(queueLabel(unknown)).toBe('')

    // The words on the status pill of a lecture row.
    expect(statusLabel({ status: 'queued', queue_position: 3 })).toBe('Queued · #3 in line')
    expect(statusLabel({ status: 'queued', queue_position: 1 })).toBe('Queued · next in line')
    expect(statusLabel({ status: 'queued', queue_position: null })).toBe('Queued')
    expect(statusLabel({ status: 'queued' })).toBe('Queued') // an older backend sends no position
    // A place in line means nothing once the lecture has started.
    expect(statusLabel({ status: 'processing', queue_position: 2 })).toBe('Processing')
    expect(statusLabel({ status: 'completed', queue_position: null })).toBe('Ready')
    expect(statusLabel({ status: 'failed' })).toBe('Failed')

    expect(progressLabel({ status: 'queued', slide_count: null, processed_slides: 0, queue_position: 3 })).toBe(
      '#3 in line to be processed',
    )
    expect(progressLabel({ status: 'queued', slide_count: null, processed_slides: 0, queue_position: 1 })).toBe(
      'Next in line to be processed',
    )
    expect(progressLabel({ status: 'queued', slide_count: null, processed_slides: 0 })).toBe(
      'Waiting in line to be processed',
    )
  })

  it('explains waiting in one calm sentence: nothing is wrong and nothing needs doing', () => {
    expect(queueSentence(1)).toMatch(/^Next in line\. It starts by itself/)
    expect(queueSentence(4)).toBe('Lectures are processed two at a time. This one is #4 in line and starts by itself.')
    expect(queueSentence(null)).toMatch(/^Waiting in line\. It starts by itself/)
    for (const sentence of [queueSentence(1), queueSentence(4), queueSentence(undefined)]) {
      expect(sentence).not.toMatch(/fail|error|try again|limit/i)
    }
  })

  it('sorts titles alphabetically with numbers counted as numbers', () => {
    const titles = ['CH 10', 'ch 2', 'CH 1', 'Lecture 10', 'lecture 9', 'Appendix', 'CH 2b', 'Zeta']
    expect([...titles].sort(compareTitles)).toEqual([
      'Appendix',
      'CH 1',
      'ch 2',
      'CH 2b',
      'CH 10',
      'lecture 9',
      'Lecture 10',
      'Zeta',
    ])
    expect(compareTitles('Chapter 2', 'chapter 2')).toBe(0)
    expect(compareTitles('Week 9', 'Week 10')).toBeLessThan(0)

    const lectures = [
      { title: 'CH 10', created_at: '2026-01-01T00:00:00Z' },
      { title: 'CH 2', created_at: '2026-01-03T00:00:00Z' },
      { title: 'ch 2', created_at: '2026-01-02T00:00:00Z' },
    ]
    const sorted = sortByTitle(lectures)
    // Same title: the older upload first. The input is left as it was.
    expect(sorted.map((lecture) => lecture.created_at.slice(8, 10))).toEqual(['02', '03', '01'])
    expect(lectures[0]!.title).toBe('CH 10')
  })

  it('checks a new lecture title the way the backend does', () => {
    expect(cleanLectureTitle('  CH 3:   Markov   chains ')).toEqual({ title: 'CH 3: Markov chains', error: null })
    expect(cleanLectureTitle('x')).toEqual({ title: 'x', error: null })
    expect(cleanLectureTitle('t'.repeat(LECTURE_TITLE_MAX)).title).toHaveLength(200)
    expect(cleanLectureTitle('')).toEqual({ title: null, error: 'Give the lecture a title.' })
    expect(cleanLectureTitle(' \n\t ').title).toBeNull()
    expect(cleanLectureTitle('t'.repeat(LECTURE_TITLE_MAX + 1)).error).toMatch(/at most 200 characters/)
  })

  it('opens the viewer only when there is something to show', () => {
    expect(canOpenViewer({ status: 'awaiting_upload', processed_slides: 0 })).toBe(false)
    expect(canOpenViewer({ status: 'queued', processed_slides: 0 })).toBe(true)
    expect(canOpenViewer({ status: 'failed', processed_slides: 0 })).toBe(false)
    expect(canOpenViewer({ status: 'failed', processed_slides: 4 })).toBe(true)
    expect(canOpenViewer({ status: 'completed', processed_slides: 10 })).toBe(true)
  })

  it('sorts newest first without changing the input', () => {
    const input = [
      { created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z' },
      { created_at: '2026-01-02T00:00:00Z', updated_at: '2026-01-05T00:00:00Z' },
    ]
    expect(sortByRecent(input)[0]).toBe(input[1])
    expect(input[0]!.created_at).toBe('2026-01-01T00:00:00Z')
  })
})

describe('url helpers', () => {
  it('normalises trailing slashes', () => {
    expect(normalizeBaseUrl(' https://abc.lambda-url.us-east-1.on.aws/ ')).toBe('https://abc.lambda-url.us-east-1.on.aws')
    expect(normalizeBaseUrl('https://x.test///')).toBe('https://x.test')
    expect(normalizeBaseUrl(undefined)).toBe('')
  })

  it('joins base and path with exactly one slash', () => {
    expect(joinUrl('https://x.test/', '/courses')).toBe('https://x.test/courses')
    expect(joinUrl('https://x.test', 'courses')).toBe('https://x.test/courses')
    expect(joinUrl('https://x.test/prod/', '/lectures/1/status')).toBe('https://x.test/prod/lectures/1/status')
  })

  it('reads apiUrl from config.json and rejects anything else', () => {
    expect(apiUrlFromRuntimeConfig({ apiUrl: 'https://x.test/' })).toBe('https://x.test')
    expect(apiUrlFromRuntimeConfig({ apiUrl: '   ' })).toBe('')
    expect(apiUrlFromRuntimeConfig({ apiUrl: 42 })).toBe('')
    expect(apiUrlFromRuntimeConfig({})).toBe('')
    expect(apiUrlFromRuntimeConfig(null)).toBe('')
    expect(apiUrlFromRuntimeConfig('<!doctype html>')).toBe('')
  })
})
