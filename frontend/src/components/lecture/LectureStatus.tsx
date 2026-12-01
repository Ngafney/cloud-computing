import { AlertCircle, CheckCircle2, Clock, Loader2, UploadCloud } from 'lucide-react'
import type { Lecture } from '@/api/types'
import { Badge, Progress } from '@/components/ui/primitives'
import { isAwaitingProcessing, type UploadItem } from '@/features/uploads'
import { cn } from '@/lib/cn'
import { isActiveStatus, progressLabel, progressPercent, queueSentence, STATUS_LABELS, statusLabel } from '@/lib/lecture'

type Props = {
  lecture: Pick<Lecture, 'status' | 'slide_count' | 'processed_slides' | 'error_message' | 'queue_position'>
  /** The upload started in this browser tab for this lecture, if any. */
  upload?: UploadItem
}

/** Works out the one state to show, combining the server status with a local upload. */
function describe({ lecture, upload }: Props) {
  if (lecture.status === 'awaiting_upload') {
    if (upload?.phase === 'uploading' || upload?.phase === 'creating') {
      const percent = Math.round(upload.progress * 100)
      return {
        kind: 'uploading' as const,
        badge: 'Uploading',
        percent,
        label: `Uploading the file: ${percent}%`,
      }
    }
    if (isAwaitingProcessing(upload)) {
      return {
        kind: 'starting' as const,
        badge: 'Starting',
        percent: null,
        label: 'Upload complete. Processing is about to start',
      }
    }
    return { kind: 'incomplete' as const, badge: STATUS_LABELS.awaiting_upload, percent: null, label: '' }
  }
  return {
    kind: lecture.status,
    // A lecture that waits shows its place: "Queued · #3 in line".
    badge: statusLabel(lecture),
    percent: progressPercent(lecture),
    label: progressLabel(lecture),
  }
}

/** The coloured pill: Ready, Processing, Queued · #3 in line, Failed and so on. */
export function LectureStatusBadge(props: Props) {
  const state = describe(props)
  switch (state.kind) {
    case 'completed':
      return (
        <Badge tone="success">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          {state.badge}
        </Badge>
      )
    case 'failed':
      return (
        <Badge tone="danger">
          <AlertCircle className="h-3 w-3" aria-hidden="true" />
          {state.badge}
        </Badge>
      )
    case 'incomplete':
      return (
        <Badge tone="warning">
          <UploadCloud className="h-3 w-3" aria-hidden="true" />
          {state.badge}
        </Badge>
      )
    case 'queued':
      // Waiting is not work in progress and not a problem: a quiet pill, no spinner.
      return (
        <Badge tone="neutral">
          <Clock className="h-3 w-3" aria-hidden="true" />
          {state.badge}
        </Badge>
      )
    default:
      return (
        <Badge tone="accent">
          <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
          {state.badge}
        </Badge>
      )
  }
}

/**
 * The line under a lecture: a live progress bar while it is uploading or being
 * processed, one calm sentence while it waits in line, the reason if it
 * failed, and nothing once it is ready.
 */
export function LectureStatusDetail({ lecture, upload, className }: Props & { className?: string }) {
  const state = describe({ lecture, upload })

  if (state.kind === 'failed') {
    return (
      <p role="alert" className={cn('text-[13px] text-danger', className)}>
        {lecture.error_message || 'Something went wrong while processing this lecture.'} You can delete it
        and upload the PDF again.
      </p>
    )
  }

  if (state.kind === 'incomplete') {
    return (
      <p className={cn('text-[13px] text-muted-foreground', className)}>
        The file didn’t finish uploading. Delete this lecture and upload the PDF again.
      </p>
    )
  }

  if (state.kind === 'queued') {
    return (
      <p className={cn('text-[13px] text-muted-foreground', className)} aria-live="polite">
        {queueSentence(lecture.queue_position)}
      </p>
    )
  }

  const working = state.kind === 'uploading' || state.kind === 'starting' || isActiveStatus(lecture.status)
  if (!working) return null

  return (
    <div className={cn('space-y-1.5', className)}>
      <Progress value={state.percent} label={state.label} />
      <p className="text-[13px] text-muted-foreground" aria-live="polite">
        {state.label}…
      </p>
    </div>
  )
}
