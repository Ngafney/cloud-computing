import type {
  QuestionType,
  QuizAnswer,
  QuizDifficulty,
  QuizQuestion,
  QuizQuestionResult,
  QuizScore,
  QuizSummary,
} from '@/api/studyTypes'

/** Pure helpers for the practice quiz. Covered by study.test.ts. */

export const QUESTION_TYPES: QuestionType[] = [
  'multiple_choice',
  'true_false',
  'short_answer',
  'computational',
  'conceptual',
]

export const QUESTION_TYPE_LABELS: Record<QuestionType, string> = {
  multiple_choice: 'Multiple choice',
  true_false: 'True / false',
  short_answer: 'Short answer',
  computational: 'Calculation',
  conceptual: 'Conceptual reasoning',
}

export const DIFFICULTIES: QuizDifficulty[] = ['easy', 'medium', 'hard']

export const DIFFICULTY_LABELS: Record<QuizDifficulty, string> = { easy: 'Easy', medium: 'Medium', hard: 'Hard' }

export const DIFFICULTY_HELP: Record<QuizDifficulty, string> = {
  easy: 'Definitions and one-step questions.',
  medium: 'Apply and explain the ideas.',
  hard: 'Multi-step problems and subtle misconceptions.',
}

export const QUESTION_COUNTS = [5, 10, 15, 20]
export const MIN_QUESTIONS = 5
export const MAX_QUESTIONS = 20

/** What the student has entered so far: the raw text for typed answers. */
export type DraftAnswers = Record<string, QuizAnswer | undefined>

/** True for the question types the student marks themselves after submitting. */
export function isSelfGraded(type: QuestionType): boolean {
  return type === 'short_answer' || type === 'conceptual'
}

/**
 * Reads a typed number. Accepts "0.161", "1.61e-1", "1,234.5" (thousands
 * separators) and "0,161" (decimal comma). Returns null for anything else,
 * including percentages: the question says which form is wanted.
 */
export function parseNumericAnswer(text: string): number | null {
  let value = text.trim().replace(/−/g, '-').replace(/\s+/g, '')
  if (!value) return null
  if (/^[-+]?[1-9]\d{0,2}(,\d{3})+(\.\d+)?$/.test(value)) value = value.replace(/,/g, '')
  else if (/^[-+]?\d*,\d+$/.test(value)) value = value.replace(',', '.')
  if (!/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(value)) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

export function isAnswered(question: Pick<QuizQuestion, 'type'>, value: QuizAnswer | undefined): boolean {
  if (value === undefined || value === null) return false
  if (question.type === 'multiple_choice') return typeof value === 'number'
  if (question.type === 'true_false') return typeof value === 'boolean'
  return typeof value === 'string' ? value.trim().length > 0 : typeof value === 'number'
}

export function answeredCount(questions: readonly QuizQuestion[], draft: DraftAnswers): number {
  return questions.filter((question) => isAnswered(question, draft[question.question_id])).length
}

export type Submission = {
  /** What to send: `{question_id: answer}`, with null for unanswered questions. */
  answers: Record<string, QuizAnswer | null>
  /** Calculation questions whose text is not a number. Fix these before sending. */
  invalid: string[]
}

/** Turns what was typed into the body of POST .../submit. */
export function buildSubmission(questions: readonly QuizQuestion[], draft: DraftAnswers): Submission {
  const answers: Record<string, QuizAnswer | null> = {}
  const invalid: string[] = []
  for (const question of questions) {
    const value = draft[question.question_id]
    if (!isAnswered(question, value)) {
      answers[question.question_id] = null
    } else if (question.type === 'computational' && typeof value === 'string') {
      const parsed = parseNumericAnswer(value)
      if (parsed === null) invalid.push(question.question_id)
      answers[question.question_id] = parsed
    } else {
      answers[question.question_id] = typeof value === 'string' ? value.trim() : (value ?? null)
    }
  }
  return { answers, invalid }
}

/** Up to 6 significant digits, without trailing zeros: 0.1610169492 -> "0.161017". */
export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return String(value)
  return String(Number(value.toPrecision(6)))
}

/** "±1%" for a relative tolerance of 0.01. */
export function toleranceLabel(tolerance: number | undefined): string {
  const percent = (tolerance ?? 0.01) * 100
  return `±${Number(percent.toPrecision(2))}%`
}

/**
 * An answer as text for the results page. Multiple-choice answers become the
 * text of the choice (Markdown), everything else is plain text.
 */
export function answerText(
  type: QuestionType,
  value: QuizAnswer | null | undefined,
  choices: readonly string[] | undefined,
): string | null {
  if (value === null || value === undefined || value === '') return null
  if (type === 'multiple_choice') return typeof value === 'number' ? (choices?.[value] ?? null) : null
  if (type === 'true_false') return typeof value === 'boolean' ? (value ? 'True' : 'False') : null
  if (type === 'computational') return typeof value === 'number' ? formatNumber(value) : String(value)
  return String(value)
}

export type ResultTone = 'correct' | 'incorrect' | 'pending'

export function resultTone(result: Pick<QuizQuestionResult, 'correct'>): ResultTone {
  if (result.correct === null) return 'pending'
  return result.correct ? 'correct' : 'incorrect'
}

export const RESULT_LABELS: Record<ResultTone, string> = {
  correct: 'Correct',
  incorrect: 'Incorrect',
  pending: 'Mark it yourself',
}

export type ScoreSummary = {
  /** "7 / 10" */
  headline: string
  /** "70%" */
  percent: string
  /** e.g. "2 answers are waiting for your own mark", or null when everything is graded */
  note: string | null
}

export function summarizeScore(score: QuizScore): ScoreSummary {
  const note =
    score.pending > 0
      ? `${score.pending} ${score.pending === 1 ? 'answer is' : 'answers are'} waiting for your own mark, so this score can still go up.`
      : null
  return { headline: `${score.correct} / ${score.total}`, percent: formatPercent(score.percent), note }
}

/** "70%" and "66.7%": at most one decimal. */
export function formatPercent(percent: number): string {
  return `${Number(percent.toFixed(1))}%`
}

/** "Medium · 10 questions" */
export function quizTitle(quiz: Pick<QuizSummary, 'difficulty' | 'count'>): string {
  return `${DIFFICULTY_LABELS[quiz.difficulty]} · ${quiz.count} question${quiz.count === 1 ? '' : 's'}`
}

/** "Multiple choice, True / false" or "All question types". */
export function typesLabel(types: readonly QuestionType[]): string {
  if (QUESTION_TYPES.every((type) => types.includes(type))) return 'All question types'
  return QUESTION_TYPES.filter((type) => types.includes(type))
    .map((type) => QUESTION_TYPE_LABELS[type])
    .join(', ')
}

/** Adds or removes one question type, keeping the standard order. The last one cannot be removed. */
export function toggleType(types: readonly QuestionType[], type: QuestionType): QuestionType[] {
  const has = types.includes(type)
  if (has && types.length === 1) return [...types]
  return QUESTION_TYPES.filter((candidate) => (candidate === type ? !has : types.includes(candidate)))
}
