import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { api } from '@/api/client'
import { queryKeys } from '@/api/queries'
import { studyKeys } from '@/api/studyQueries'
import type { Lecture } from '@/api/types'
import { STATUS_POLL_MS } from '@/config'
import { isActiveStatus, isFinishedStatus } from '@/lib/lecture'
import { isAwaitingProcessing, useUploadForLecture } from './uploads'

/**
 * Keeps one lecture's progress up to date.
 *
 * While the lecture is queued or being processed, this asks
 * `GET /lectures/{id}/status` every 3 seconds (docs/API.md) and returns the
 * lecture with the newest status merged in. When processing finishes, or
 * another slide is done, it refreshes the data that depends on it.
 *
 * `pollQueued: false` is for rows in a list: while lectures wait in line the
 * list itself is refreshed (one request for every row, see `useCourseLectures`),
 * so a waiting row does not ask on its own.
 */
export function useLiveLecture<T extends Lecture>(
  lecture: T | undefined,
  { pollQueued = true }: { pollQueued?: boolean } = {},
): T | undefined {
  const queryClient = useQueryClient()
  const lectureId = lecture?.lecture_id
  const courseId = lecture?.course_id
  const listedStatus = lecture?.status
  const upload = useUploadForLecture(lectureId)

  const shouldPoll =
    !!listedStatus &&
    ((isActiveStatus(listedStatus) && (pollQueued || listedStatus !== 'queued')) ||
      (listedStatus === 'awaiting_upload' && isAwaitingProcessing(upload)))

  const { data: polled, dataUpdatedAt } = useQuery({
    queryKey: queryKeys.status(lectureId ?? ''),
    queryFn: ({ signal }) => api.getLectureStatus(lectureId!, signal),
    enabled: !!lectureId && shouldPoll,
    refetchInterval: STATUS_POLL_MS,
    staleTime: 0,
    // Never reuse an old answer the next time polling starts.
    gcTime: 0,
  })

  const live = shouldPoll ? polled : undefined
  const liveStatus = live?.status
  const liveProcessed = live?.processed_slides

  // A newly finished slide: fetch the slide list again.
  useEffect(() => {
    if (!lectureId || liveProcessed === undefined) return
    void queryClient.invalidateQueries({ queryKey: queryKeys.slides(lectureId) })
  }, [queryClient, lectureId, liveProcessed])

  // The status moved on: refresh everything that shows this lecture. This
  // re-runs on each poll until the lists have caught up with the new status.
  useEffect(() => {
    if (!lectureId || !courseId || !liveStatus || liveStatus === listedStatus) return
    void queryClient.invalidateQueries({ queryKey: queryKeys.lectures(courseId) })
    void queryClient.invalidateQueries({ queryKey: queryKeys.lecture(lectureId) })
    if (isFinishedStatus(liveStatus)) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.slides(lectureId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.studyGuide(lectureId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.metrics })
      // Flashcards and quizzes that were asked for early start now.
      void queryClient.invalidateQueries({ queryKey: studyKeys.flashcards(lectureId) })
      void queryClient.invalidateQueries({ queryKey: studyKeys.quizzes(lectureId) })
      void queryClient.invalidateQueries({ queryKey: ['quiz', lectureId] })
    }
  }, [queryClient, lectureId, courseId, liveStatus, listedStatus, dataUpdatedAt])

  return useMemo(() => {
    if (!lecture || !live) return lecture
    return {
      ...lecture,
      status: live.status,
      queue_position: live.queue_position ?? null,
      slide_count: live.slide_count,
      processed_slides: live.processed_slides,
      error_message: live.error_message,
    }
  }, [lecture, live])
}
