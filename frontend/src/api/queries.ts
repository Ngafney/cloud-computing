/**
 * Data hooks. Pages use these instead of calling the API directly, so loading,
 * caching and refreshing work the same way everywhere.
 */
import { QueryClient, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import { STATUS_POLL_MS } from '@/config'
import { sortByRecent, sortByTitle } from '@/lib/lecture'
import { api } from './client'
import { ApiError, isNotFound } from './errors'
import type { Course, CreateCourseBody, Lecture, StudyGuide, UpdateCourseBody } from './types'

export const queryKeys = {
  courses: ['courses'] as const,
  lectures: (courseId: string) => ['lectures', courseId] as const,
  lecture: (lectureId: string) => ['lecture', lectureId] as const,
  status: (lectureId: string) => ['lecture-status', lectureId] as const,
  slides: (lectureId: string) => ['slides', lectureId] as const,
  studyGuide: (lectureId: string) => ['study-guide', lectureId] as const,
  metrics: ['metrics'] as const,
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        // Retry network hiccups and server errors, never "not found" or "not allowed".
        retry: (failureCount, error) => {
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false
          return failureCount < 2
        },
      },
    },
  })
}

/* ---------- Courses ---------- */

export function useCourses() {
  return useQuery({ queryKey: queryKeys.courses, queryFn: ({ signal }) => api.listCourses(signal) })
}

/** One course, looked up in the course list (the API has no single-course endpoint). */
export function useCourse(courseId: string | undefined) {
  const query = useCourses()
  const course = courseId ? query.data?.find((c) => c.course_id === courseId) : undefined
  return {
    course,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
    notFound: query.isSuccess && !course,
  }
}

export function useCreateCourse() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CreateCourseBody) => api.createCourse(body),
    onSuccess: (course) => {
      queryClient.setQueryData<Course[]>(queryKeys.courses, (old) => (old ? [course, ...old] : old))
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses })
    },
  })
}

export function useUpdateCourse() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ courseId, body }: { courseId: string; body: UpdateCourseBody }) =>
      api.updateCourse(courseId, body),
    onSuccess: (course) => {
      queryClient.setQueryData<Course[]>(queryKeys.courses, (old) =>
        old?.map((c) => (c.course_id === course.course_id ? { ...c, ...course } : c)),
      )
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses })
    },
  })
}

export function useDeleteCourse() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (courseId: string) => api.deleteCourse(courseId),
    onSuccess: (_result, courseId) => {
      queryClient.setQueryData<Course[]>(queryKeys.courses, (old) => old?.filter((c) => c.course_id !== courseId))
      queryClient.removeQueries({ queryKey: queryKeys.lectures(courseId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses })
      void queryClient.invalidateQueries({ queryKey: queryKeys.metrics })
    },
  })
}

/* ---------- Lectures ---------- */

/** A course's lectures in alphabetical order, numbers counted as numbers ("CH 2" before "CH 10"). */
const inTitleOrder = (lectures: Lecture[]) => sortByTitle(lectures)

/**
 * While a lecture waits in line, the whole list is asked for again every few
 * seconds: one request keeps every row's place in line up to date, and it is
 * also what lets the backend start the next lecture when a slot is free.
 */
function pollWhileQueued(lectures: Lecture[] | undefined): number | false {
  return lectures?.some((lecture) => lecture.status === 'queued') ? STATUS_POLL_MS : false
}

export function useCourseLectures(courseId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.lectures(courseId ?? ''),
    queryFn: ({ signal }) => api.listLectures(courseId!, signal),
    enabled: !!courseId,
    select: inTitleOrder,
    refetchInterval: (query) => pollWhileQueued(query.state.data),
  })
}

export type LectureWithCourse = Lecture & { course_name: string }

/**
 * Every lecture across all courses, most recently updated first.
 * The API lists lectures per course, so this asks for each course in turn.
 */
export function useAllLectures() {
  const courses = useCourses()
  const courseList = courses.data
  const results = useQueries({
    queries: (courseList ?? []).map((course) => ({
      queryKey: queryKeys.lectures(course.course_id),
      queryFn: ({ signal }: { signal: AbortSignal }) => api.listLectures(course.course_id, signal),
      refetchInterval: (query: { state: { data?: Lecture[] } }) => pollWhileQueued(query.state.data),
    })),
  })

  const isLoading = courses.isLoading || results.some((r) => r.isLoading)
  const error = courses.error ?? results.find((r) => r.error)?.error ?? null
  // A stable "fingerprint" so the merged list is only rebuilt when data really changed.
  const stamp = results.map((r) => r.dataUpdatedAt).join(',')

  const lectures = useMemo<LectureWithCourse[]>(() => {
    const merged: LectureWithCourse[] = []
    ;(courseList ?? []).forEach((course, index) => {
      for (const lecture of results[index]?.data ?? []) {
        merged.push({ ...lecture, course_name: course.name })
      }
    })
    return sortByRecent(merged)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `stamp` stands in for `results`, which is a new array every render
  }, [courseList, stamp])

  const refetch = () => {
    void courses.refetch()
    for (const result of results) void result.refetch()
  }

  return { lectures, isLoading, error, refetch }
}

export function useLecture(lectureId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.lecture(lectureId ?? ''),
    queryFn: ({ signal }) => api.getLecture(lectureId!, signal),
    enabled: !!lectureId,
  })
}

/** Renames a lecture. Its course list is alphabetical, so the row may move. */
export function useRenameLecture() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ lecture, title }: { lecture: Pick<Lecture, 'lecture_id' | 'course_id'>; title: string }) =>
      api.renameLecture(lecture.lecture_id, title),
    onSuccess: (saved) => {
      // Only the title is taken from the answer: progress shown on screen may be newer than it.
      const renamed = (lecture: Lecture): Lecture =>
        lecture.lecture_id === saved.lecture_id
          ? { ...lecture, title: saved.title, updated_at: saved.updated_at }
          : lecture
      queryClient.setQueryData<Lecture>(queryKeys.lecture(saved.lecture_id), (old) => (old ? renamed(old) : old))
      queryClient.setQueryData<Lecture[]>(queryKeys.lectures(saved.course_id), (old) => old?.map(renamed))
      void queryClient.invalidateQueries({ queryKey: queryKeys.lectures(saved.course_id) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.metrics })
    },
  })
}

export function useDeleteLecture() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (lecture: Pick<Lecture, 'lecture_id' | 'course_id'>) => api.deleteLecture(lecture.lecture_id),
    onSuccess: (_result, lecture) => {
      queryClient.setQueryData<Lecture[]>(queryKeys.lectures(lecture.course_id), (old) =>
        old?.filter((l) => l.lecture_id !== lecture.lecture_id),
      )
      for (const key of [
        queryKeys.lecture(lecture.lecture_id),
        queryKeys.slides(lecture.lecture_id),
        queryKeys.studyGuide(lecture.lecture_id),
      ]) {
        queryClient.removeQueries({ queryKey: key })
      }
      void queryClient.invalidateQueries({ queryKey: queryKeys.lectures(lecture.course_id) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.courses })
      void queryClient.invalidateQueries({ queryKey: queryKeys.metrics })
    },
  })
}

/* ---------- Slides and study guide ---------- */

export function useSlides(lectureId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.slides(lectureId ?? ''),
    queryFn: ({ signal }) => api.listSlides(lectureId!, signal),
    enabled: !!lectureId && enabled,
  })
}

/** The study guide, or `null` while it does not exist yet (the API answers 404 until then). */
export function useStudyGuide(lectureId: string | undefined, enabled = true) {
  return useQuery<StudyGuide | null>({
    queryKey: queryKeys.studyGuide(lectureId ?? ''),
    queryFn: async ({ signal }) => {
      try {
        return await api.getStudyGuide(lectureId!, signal)
      } catch (error) {
        if (isNotFound(error)) return null
        throw error
      }
    },
    enabled: !!lectureId && enabled,
    staleTime: 5 * 60_000,
  })
}

/* ---------- Metrics ---------- */

export function useMetrics() {
  return useQuery({ queryKey: queryKeys.metrics, queryFn: ({ signal }) => api.getMetrics(signal) })
}
