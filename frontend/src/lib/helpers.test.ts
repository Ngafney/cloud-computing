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
import { canOpenViewer, isActiveStatus, progressLabel, progressPercent, sortByRecent } from './lecture'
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
