import type { Lecture, LectureStatus, ProcessingMode } from '@/api/types'

/** Pure helpers about lecture status. Covered by helpers.test.ts. */

type ProgressFields = Pick<Lecture, 'status' | 'slide_count' | 'processed_slides'>

const ACTIVE: ReadonlySet<LectureStatus> = new Set(['queued', 'processing', 'generating_study_guide'])

/** True while the backend is still working on the lecture, so we should keep polling. */
export function isActiveStatus(status: LectureStatus): boolean {
  return ACTIVE.has(status)
}

/** True once nothing more will change without the user doing something. */
export function isFinishedStatus(status: LectureStatus): boolean {
  return status === 'completed' || status === 'failed'
}

export const STATUS_LABELS: Record<LectureStatus, string> = {
  awaiting_upload: 'Upload incomplete',
  queued: 'Queued',
  processing: 'Processing',
  generating_study_guide: 'Writing study guide',
  completed: 'Ready',
  failed: 'Failed',
}

/**
 * How far along processing is, 0 to 100, or null when we can't tell yet.
 * Slides take up 5% to 90% of the bar and the study guide the rest, so the
 * bar keeps moving through every stage.
 */
export function progressPercent(lecture: ProgressFields): number | null {
  const { status, slide_count: total, processed_slides: done } = lecture
  switch (status) {
    case 'completed':
      return 100
    case 'generating_study_guide':
      return 94
    case 'processing':
    case 'failed': {
      if (!total || total <= 0) return status === 'failed' ? 0 : null
      const ratio = Math.min(1, Math.max(0, done / total))
      return Math.round(5 + ratio * 85)
    }
    default:
      return null
  }
}

/** A short sentence describing what is happening right now. */
export function progressLabel(lecture: ProgressFields): string {
  switch (lecture.status) {
    case 'awaiting_upload':
      return 'Waiting for the file'
    case 'queued':
      return 'Waiting in line to be processed'
    case 'processing':
      return lecture.slide_count
        ? `Explaining slides: ${lecture.processed_slides} of ${lecture.slide_count} done`
        : 'Reading the PDF'
    case 'generating_study_guide':
      return 'All slides explained. Writing the study guide'
    case 'completed':
      return 'Ready'
    case 'failed':
      return 'Processing failed'
  }
}

/** The viewer is useful as soon as the PDF is uploaded, even while slides are still processing. */
export function canOpenViewer(lecture: Pick<Lecture, 'status' | 'processed_slides'>): boolean {
  if (lecture.status === 'awaiting_upload') return false
  if (lecture.status === 'failed') return lecture.processed_slides > 0
  return true
}

export const PROCESSING_MODES: { value: ProcessingMode; label: string; help: string }[] = [
  {
    value: 'multimodal',
    label: 'Multimodal (recommended)',
    help: 'Looks at each slide as an image as well as its text. Best for equations, diagrams and charts.',
  },
  {
    value: 'text',
    label: 'Text only',
    help: 'Uses only the text on each slide. Fastest and cheapest, but it cannot see diagrams or images.',
  },
  {
    value: 'hybrid',
    label: 'Hybrid',
    help: 'Uses images only for slides that look visual, and text for the rest. A balance of cost and quality.',
  },
]

export const MODE_LABELS: Record<ProcessingMode, string> = {
  multimodal: 'Multimodal',
  text: 'Text only',
  hybrid: 'Hybrid',
}

/** Newest first, by last update. */
export function sortByRecent<T extends Pick<Lecture, 'updated_at' | 'created_at'>>(lectures: T[]): T[] {
  return [...lectures].sort((a, b) =>
    (b.updated_at || b.created_at).localeCompare(a.updated_at || a.created_at),
  )
}
