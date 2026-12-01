/**
 * Types for flashcards and practice quizzes. These mirror the "Flashcards" and
 * "Practice quiz" sections of docs/API.md exactly. If the contract changes,
 * update docs/API.md, the backend and this file together.
 */

/* ---- Flashcards ---- */

export type FlashcardType = 'concept' | 'definition' | 'formula' | 'application' | 'comparison'

export type Flashcard = {
  card_id: string
  /** Markdown + LaTeX */
  front: string
  /** Markdown + LaTeX */
  back: string
  type: FlashcardType
  /** the slides the card is based on (1-based PDF pages) */
  slide_numbers: number[]
}

/**
 * "queued": asked for while the lecture was still waiting or being processed.
 * The cards are written automatically as soon as the lecture is ready.
 */
export type FlashcardsStatus = 'ready' | 'queued' | 'generating' | 'not_generated' | 'failed'
export type CardState = 'known' | 'review'
/** Only cards the student has marked appear here. */
export type FlashcardProgress = Record<string, CardState>

export type FlashcardsResponse = {
  status: FlashcardsStatus
  /** empty unless status = "ready" */
  cards: Flashcard[]
  generated_at: string | null
  model_id: string
  progress: FlashcardProgress
  /** set when status = "failed" */
  error_message: string | null
}

/** `state: null` clears the mark. */
export type FlashcardProgressBody = { card_id: string; state: CardState | null }
export type FlashcardProgressResponse = { progress: FlashcardProgress }

/* ---- Practice quiz ---- */

export type QuizDifficulty = 'easy' | 'medium' | 'hard'
export type QuestionType = 'multiple_choice' | 'true_false' | 'short_answer' | 'computational' | 'conceptual'
/** "queued": asked for before the lecture finished processing. It is written as soon as the lecture is ready. */
export type QuizStatus = 'queued' | 'generating' | 'ready' | 'failed'

/** A choice index (multiple choice), true/false, a number (computational) or text. */
export type QuizAnswer = number | boolean | string

export type QuizQuestion = {
  question_id: string
  type: QuestionType
  /** Markdown + LaTeX */
  prompt: string
  /** multiple choice only */
  choices?: string[]
  slide_numbers: number[]
  difficulty: QuizDifficulty
  /* The fields below are only sent after the quiz has been submitted. */
  answer?: QuizAnswer
  /** computational only: accepted relative error, e.g. 0.01 = 1 % */
  tolerance?: number
  explanation?: string
  /** short_answer and conceptual only */
  rubric?: string
}

export type QuizScore = {
  correct: number
  incorrect: number
  /** answers waiting for the student's own mark */
  pending: number
  total: number
  /** 0..100, correct / total */
  percent: number
}

export type QuizQuestionResult = {
  question_id: string
  type: QuestionType
  your_answer: QuizAnswer | null
  /** null = not graded yet (short_answer / conceptual): the student marks it */
  correct: boolean | null
  self_grade_required: boolean
  self_graded: boolean
  correct_answer: QuizAnswer
  tolerance?: number
  explanation: string
  rubric?: string
  slide_numbers: number[]
}

export type QuizResult = {
  quiz_id: string
  attempt_id: string
  submitted_at: string
  score: QuizScore
  /** true while at least one answer still needs the student's own mark */
  self_grade_required: boolean
  results: QuizQuestionResult[]
}

export type QuizSummary = {
  quiz_id: string
  status: QuizStatus
  difficulty: QuizDifficulty
  /** questions in the quiz (the number asked for until it is ready) */
  count: number
  /** how many questions the student asked for (count can be lower when the lecture ran short) */
  requested_count?: number
  types: QuestionType[]
  created_at: string
  attempt_count: number
  /** best percent over all attempts, null if never submitted */
  best_score: number | null
  /** set when status = "failed" */
  error_message: string | null
}

export type Quiz = QuizSummary & {
  lecture_id: string
  generated_at: string | null
  model_id: string
  submitted: boolean
  /** empty unless status = "ready"; without answers until `submitted` */
  questions: QuizQuestion[]
  /** the latest attempt, null until submitted */
  result: QuizResult | null
}

export type CreateQuizBody = { difficulty: QuizDifficulty; count: number; types?: QuestionType[] }
export type CreateQuizResponse = { quiz_id: string; status: QuizStatus }
export type QuizzesResponse = { quizzes: QuizSummary[] }
export type SubmitQuizBody = { answers: Record<string, QuizAnswer | null> }
/** Marks for short_answer / conceptual questions; without `attempt_id` the latest attempt is used. */
export type SelfGradeBody = { self_grades: Record<string, boolean>; attempt_id?: string }
