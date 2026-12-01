/**
 * Data hooks for flashcards and practice quizzes. Same idea as queries.ts:
 * pages use these instead of calling the API directly.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { STATUS_POLL_MS } from '@/config'
import { applyCardState } from '@/lib/flashcards'
import { studyApi } from './studyClient'
import type {
  CardState,
  CreateQuizBody,
  FlashcardsResponse,
  Quiz,
  QuizResult,
  SelfGradeBody,
  SubmitQuizBody,
} from './studyTypes'

export const studyKeys = {
  flashcards: (lectureId: string) => ['flashcards', lectureId] as const,
  quizzes: (lectureId: string) => ['quizzes', lectureId] as const,
  quiz: (lectureId: string, quizId: string) => ['quiz', lectureId, quizId] as const,
}

/* ---------- Flashcards ---------- */

/** Still on its way: being written, or waiting for the lecture to finish processing. */
const inProgress = (status: string | undefined) => status === 'generating' || status === 'queued'

/** The lecture's flashcards. Asks again every 3 seconds while they are waiting or being written. */
export function useFlashcards(lectureId: string | undefined) {
  return useQuery({
    queryKey: studyKeys.flashcards(lectureId ?? ''),
    queryFn: ({ signal }) => studyApi.getFlashcards(lectureId!, signal),
    enabled: !!lectureId,
    refetchInterval: (query) => (inProgress(query.state.data?.status) ? STATUS_POLL_MS : false),
  })
}

export function useGenerateFlashcards(lectureId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => studyApi.generateFlashcards(lectureId),
    onSuccess: (data) => queryClient.setQueryData(studyKeys.flashcards(lectureId), data),
  })
}

/**
 * Marks a card "known" / "review" (or clears the mark with null). The card
 * changes on screen straight away and is put back if saving fails.
 */
export function useSetCardState(lectureId: string) {
  const queryClient = useQueryClient()
  const key = studyKeys.flashcards(lectureId)
  return useMutation({
    mutationFn: ({ cardId, state }: { cardId: string; state: CardState | null }) =>
      studyApi.setFlashcardProgress(lectureId, { card_id: cardId, state }),
    onMutate: async ({ cardId, state }) => {
      await queryClient.cancelQueries({ queryKey: key })
      const previous = queryClient.getQueryData<FlashcardsResponse>(key)
      queryClient.setQueryData<FlashcardsResponse>(key, (old) =>
        old ? { ...old, progress: applyCardState(old.progress, cardId, state) } : old,
      )
      return { previous }
    },
    onError: (_error, _variables, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous)
    },
    // Only the last answer matters when several marks were saved quickly one after another.
    onSuccess: (progress) => {
      if (queryClient.isMutating({ mutationKey: ['card-state', lectureId] }) > 1) return
      queryClient.setQueryData<FlashcardsResponse>(key, (old) => (old ? { ...old, progress } : old))
    },
    mutationKey: ['card-state', lectureId],
  })
}

/* ---------- Practice quizzes ---------- */

/** Past quizzes of a lecture, newest first. Refreshes while one is still being written. */
export function useQuizzes(lectureId: string | undefined) {
  return useQuery({
    queryKey: studyKeys.quizzes(lectureId ?? ''),
    queryFn: ({ signal }) => studyApi.listQuizzes(lectureId!, signal),
    enabled: !!lectureId,
    refetchInterval: (query) =>
      query.state.data?.some((quiz) => inProgress(quiz.status)) ? STATUS_POLL_MS : false,
  })
}

export function useQuiz(lectureId: string | undefined, quizId: string | null) {
  return useQuery({
    queryKey: studyKeys.quiz(lectureId ?? '', quizId ?? ''),
    queryFn: ({ signal }) => studyApi.getQuiz(lectureId!, quizId!, signal),
    enabled: !!lectureId && !!quizId,
    refetchInterval: (query) => (inProgress(query.state.data?.status) ? STATUS_POLL_MS : false),
  })
}

export function useCreateQuiz(lectureId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CreateQuizBody) => studyApi.createQuiz(lectureId, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: studyKeys.quizzes(lectureId) }),
  })
}

/** Stores a graded attempt in the cached quiz, so the results show without waiting for a reload. */
function useQuizResultWriter(lectureId: string, quizId: string) {
  const queryClient = useQueryClient()
  return (result: QuizResult) => {
    queryClient.setQueryData<Quiz>(studyKeys.quiz(lectureId, quizId), (old) =>
      old ? { ...old, result, submitted: true } : old,
    )
    void queryClient.invalidateQueries({ queryKey: studyKeys.quizzes(lectureId) })
  }
}

export function useSubmitQuiz(lectureId: string, quizId: string) {
  const queryClient = useQueryClient()
  const writeResult = useQuizResultWriter(lectureId, quizId)
  return useMutation({
    mutationFn: (body: SubmitQuizBody) => studyApi.submitQuiz(lectureId, quizId, body),
    onSuccess: async (result) => {
      writeResult(result)
      // After the first submission the server also reveals the answers inside `questions`.
      await queryClient.invalidateQueries({ queryKey: studyKeys.quiz(lectureId, quizId) })
    },
  })
}

export function useSelfGradeQuiz(lectureId: string, quizId: string) {
  const writeResult = useQuizResultWriter(lectureId, quizId)
  return useMutation({
    mutationFn: (body: SelfGradeBody) => studyApi.selfGradeQuiz(lectureId, quizId, body),
    onSuccess: writeResult,
  })
}
