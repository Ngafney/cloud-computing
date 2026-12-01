import { apiJson } from './http'
import type {
  CreateQuizBody,
  CreateQuizResponse,
  FlashcardProgress,
  FlashcardProgressBody,
  FlashcardProgressResponse,
  FlashcardsResponse,
  Quiz,
  QuizResult,
  QuizSummary,
  QuizzesResponse,
  SelfGradeBody,
  SubmitQuizBody,
} from './studyTypes'

const id = encodeURIComponent

/** One function per flashcard / quiz endpoint in docs/API.md. */
export const studyApi = {
  /* Flashcards */
  getFlashcards(lectureId: string, signal?: AbortSignal): Promise<FlashcardsResponse> {
    return apiJson<FlashcardsResponse>(`/lectures/${id(lectureId)}/flashcards`, { signal })
  },
  /** Starts generation (202). Safe to call again: it returns the current state. */
  generateFlashcards(lectureId: string): Promise<FlashcardsResponse> {
    return apiJson<FlashcardsResponse>(`/lectures/${id(lectureId)}/flashcards`, { method: 'POST' })
  },
  async setFlashcardProgress(lectureId: string, body: FlashcardProgressBody): Promise<FlashcardProgress> {
    const reply = await apiJson<FlashcardProgressResponse>(`/lectures/${id(lectureId)}/flashcards/progress`, {
      method: 'PUT',
      body,
    })
    return reply.progress
  },

  /* Practice quizzes */
  async listQuizzes(lectureId: string, signal?: AbortSignal): Promise<QuizSummary[]> {
    return (await apiJson<QuizzesResponse>(`/lectures/${id(lectureId)}/quizzes`, { signal })).quizzes
  },
  /** Starts writing a quiz (202). 429 `quiz_limit_reached` after 10 quizzes in a day. */
  createQuiz(lectureId: string, body: CreateQuizBody): Promise<CreateQuizResponse> {
    return apiJson<CreateQuizResponse>(`/lectures/${id(lectureId)}/quizzes`, { method: 'POST', body })
  },
  getQuiz(lectureId: string, quizId: string, signal?: AbortSignal): Promise<Quiz> {
    return apiJson<Quiz>(`/lectures/${id(lectureId)}/quizzes/${id(quizId)}`, { signal })
  },
  submitQuiz(lectureId: string, quizId: string, body: SubmitQuizBody): Promise<QuizResult> {
    return apiJson<QuizResult>(`/lectures/${id(lectureId)}/quizzes/${id(quizId)}/submit`, {
      method: 'POST',
      body,
    })
  },
  /** The student's own marks for short-answer and conceptual questions. */
  selfGradeQuiz(lectureId: string, quizId: string, body: SelfGradeBody): Promise<QuizResult> {
    return apiJson<QuizResult>(`/lectures/${id(lectureId)}/quizzes/${id(quizId)}/submit`, {
      method: 'PATCH',
      body,
    })
  },
}
