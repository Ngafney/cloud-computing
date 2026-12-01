/**
 * MOCK MODE ONLY (VITE_USE_MOCK_API=true).
 *
 * The flashcard and practice-quiz endpoints of docs/API.md for the in-memory
 * mock server (server.ts). "Generation" is a short timer and the content is
 * hand-written sample data, but the rules are the real ones: answers stay
 * hidden until a quiz is submitted, grading is deterministic, short answers
 * are self-graded, and at most 10 quizzes can be requested per day.
 *
 * As on the real backend, cards and quizzes can be asked for while the lecture
 * is still waiting or being processed. They are then "queued" and start by
 * themselves once the lecture is completed.
 */
import type {
  CardState,
  Flashcard,
  FlashcardsResponse,
  QuestionType,
  Quiz,
  QuizAnswer,
  QuizDifficulty,
  QuizQuestion,
  QuizQuestionResult,
  QuizResult,
  QuizScore,
  QuizSummary,
} from '@/api/studyTypes'
import type { Lecture, Slide } from '@/api/types'
import { SAMPLE_LECTURE_ID, SAMPLE_MODEL_ID } from './sampleData'
import {
  placeholderFlashcards,
  placeholderQuestion,
  sampleFlashcards,
  sampleQuestionBank,
  type StoredQuestion,
} from './studySampleData'

/** How long the pretend generation takes. Long enough to see the "writing…" state and one poll. */
export const MOCK_FLASHCARDS_MS = 4000
export const MOCK_QUIZ_MS = 5000
export const MOCK_MAX_QUIZZES_PER_DAY = 10
/** The quiz the sample lecture starts with (ready, not taken yet). */
export const SAMPLE_QUIZ_ID = '00000000-0000-4000-8000-0000000000b1'

const QUESTION_TYPES: QuestionType[] = ['multiple_choice', 'true_false', 'short_answer', 'computational', 'conceptual']
const DIFFICULTIES: QuizDifficulty[] = ['easy', 'medium', 'hard']
const MIN_QUESTIONS = 5
const MAX_QUESTIONS = 20
const DEFAULT_TOLERANCE = 0.01

type Attempt = {
  attempt_id: string
  submitted_at: string
  answers: Record<string, QuizAnswer | null>
  grades: Record<string, boolean | null>
  self_graded: string[]
}

type QuizRecord = {
  quiz_id: string
  difficulty: QuizDifficulty
  requested: number
  types: QuestionType[]
  createdAt: number
  /** null = asked for early: it waits until the lecture has finished processing. */
  readyAt: number | null
  questions: StoredQuestion[]
  attempts: Attempt[]
}

type LectureStudy = {
  /** null = never requested (or still waiting for the lecture, see `flashcardsWaiting`). */
  flashcards: { readyAt: number; cards: Flashcard[] } | null
  /** Asked for before the lecture was ready. */
  flashcardsWaiting: boolean
  progress: Record<string, CardState>
  quizzes: Map<string, QuizRecord>
}

let lectures = new Map<string, LectureStudy>()
let quizRequests = 0

/** Test helper (called by resetMockServer): forget every card, quiz and the daily counter. */
export function resetStudyMock(): void {
  lectures = new Map()
  quizRequests = 0
}

export type StudyRequest = {
  method: string
  /** The path after `/lectures/{lecture_id}`, e.g. ["quizzes", "<id>", "submit"]. */
  segments: string[]
  /** The lecture as it is right now (its status decides what is allowed). */
  lecture: Lecture
  slides: Slide[]
  /** Parses the JSON body, or throws the mock server's own 400. */
  body: () => Record<string, unknown>
  now: number
}

export type StudyReply = { status: number; body: unknown }

const ok = (body: unknown, status = 200): StudyReply => ({ status, body })
const fail = (status: number, code: string, message: string): StudyReply => ({
  status,
  body: { error: { code, message } },
})
const iso = (ms: number) => new Date(ms).toISOString()
const pad = (n: number) => String(n).padStart(2, '0')

/* ---------- State ---------- */

function seedQuiz(lecture: Lecture, now: number): QuizRecord {
  const created = Date.parse(lecture.completed_at ?? lecture.created_at) + 60 * 60 * 1000
  const createdAt = Number.isFinite(created) ? Math.min(created, now) : now
  return {
    quiz_id: SAMPLE_QUIZ_ID,
    difficulty: 'medium',
    requested: 6,
    types: [...QUESTION_TYPES],
    createdAt,
    readyAt: createdAt,
    questions: pickSampleQuestions('medium', 6, QUESTION_TYPES),
    attempts: [],
  }
}

function stateFor(lecture: Lecture, now: number): LectureStudy {
  let state = lectures.get(lecture.lecture_id)
  if (!state) {
    state = { flashcards: null, flashcardsWaiting: false, progress: {}, quizzes: new Map() }
    if (lecture.lecture_id === SAMPLE_LECTURE_ID) {
      // The sample lecture comes with a finished deck and one quiz that is ready to take.
      const generated = Date.parse(lecture.completed_at ?? '') || now
      state.flashcards = { readyAt: Math.min(generated, now), cards: sampleFlashcards }
      const quiz = seedQuiz(lecture, now)
      state.quizzes.set(quiz.quiz_id, quiz)
    }
    lectures.set(lecture.lecture_id, state)
  }
  return state
}

/** Still on its way to "completed" by itself: study tools can be asked for already. */
function isOnItsWay(lecture: Lecture): boolean {
  return (
    lecture.status === 'queued' || lecture.status === 'processing' || lecture.status === 'generating_study_guide'
  )
}

/** The lecture is ready: start the cards and quizzes that were asked for while it was not. */
function startWhatWaited(state: LectureStudy, lecture: Lecture, slides: Slide[], now: number): void {
  if (lecture.status !== 'completed') return
  const completedAt = Date.parse(lecture.completed_at ?? '')
  const startedAt = Number.isFinite(completedAt) ? Math.min(completedAt, now) : now
  if (state.flashcardsWaiting && !state.flashcards) {
    state.flashcards = { readyAt: startedAt + MOCK_FLASHCARDS_MS, cards: placeholderFlashcards(slides) }
  }
  state.flashcardsWaiting = false
  for (const quiz of state.quizzes.values()) {
    if (quiz.readyAt !== null) continue
    quiz.readyAt = startedAt + MOCK_QUIZ_MS
    quiz.questions = placeholderQuestions(slides, quiz.difficulty, quiz.requested, quiz.types)
  }
}

/* ---------- Flashcards ---------- */

function flashcardsView(state: LectureStudy, lecture: Lecture, now: number): FlashcardsResponse {
  const empty: FlashcardsResponse = {
    status: 'not_generated',
    cards: [],
    generated_at: null,
    model_id: '',
    progress: {},
    error_message: null,
  }
  if (!state.flashcards) return state.flashcardsWaiting && isOnItsWay(lecture) ? { ...empty, status: 'queued' } : empty
  if (now < state.flashcards.readyAt) return { ...empty, status: 'generating' }
  return {
    status: 'ready',
    cards: state.flashcards.cards,
    generated_at: iso(state.flashcards.readyAt),
    model_id: SAMPLE_MODEL_ID,
    progress: { ...state.progress },
    error_message: null,
  }
}

/* ---------- Quizzes ---------- */

/** The best-fitting questions from the sample bank: the asked types, the asked difficulty first. */
function pickSampleQuestions(difficulty: QuizDifficulty, count: number, types: QuestionType[]): StoredQuestion[] {
  const wanted = DIFFICULTIES.indexOf(difficulty)
  const picked = sampleQuestionBank
    .map((question, index) => ({ question, index }))
    .filter(({ question }) => types.includes(question.type))
    .sort(
      (a, b) =>
        Math.abs(DIFFICULTIES.indexOf(a.question.difficulty) - wanted) -
          Math.abs(DIFFICULTIES.indexOf(b.question.difficulty) - wanted) || a.index - b.index,
    )
    .slice(0, count)
    .sort((a, b) => a.index - b.index)
  return picked.map(({ question }, index) => ({ ...question, question_id: `q${pad(index + 1)}` }))
}

function placeholderQuestions(
  slides: Slide[],
  difficulty: QuizDifficulty,
  count: number,
  types: QuestionType[],
): StoredQuestion[] {
  return Array.from({ length: count }, (_, index) => ({
    ...placeholderQuestion(types[index % types.length]!, index + 1, slides[index % Math.max(1, slides.length)], difficulty),
    question_id: `q${pad(index + 1)}`,
  }))
}

function numbersMatch(given: number, answer: number, tolerance: number): boolean {
  if (answer === 0) return Math.abs(given) <= 1e-9
  return Math.abs(given - answer) <= tolerance * Math.abs(answer)
}

/** The student's answer in the stored form, or null for "not answered / not usable". */
function normaliseAnswer(question: StoredQuestion, value: unknown): QuizAnswer | null {
  if (value === null || value === undefined) return null
  if (question.type === 'multiple_choice') {
    return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value < (question.choices?.length ?? 0)
      ? value
      : null
  }
  if (question.type === 'true_false') return typeof value === 'boolean' ? value : null
  if (question.type === 'computational') {
    const parsed = typeof value === 'string' && /^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(value.trim()) ? Number(value) : value
    return typeof parsed === 'number' && Number.isFinite(parsed) ? parsed : null
  }
  return typeof value === 'string' && value.trim() ? value.trim().slice(0, 4000) : null
}

/** true / false for auto-graded questions; null = the student marks it. Blank answers are wrong. */
function grade(question: StoredQuestion, answer: QuizAnswer | null): boolean | null {
  if (answer === null) return false
  if (question.type === 'short_answer' || question.type === 'conceptual') return null
  if (question.type === 'computational') {
    return numbersMatch(answer as number, question.answer as number, question.tolerance ?? DEFAULT_TOLERANCE)
  }
  return answer === question.answer
}

function scoreOf(attempt: Attempt, total: number): QuizScore {
  const grades = Object.values(attempt.grades)
  const correct = grades.filter((value) => value === true).length
  const pending = grades.filter((value) => value === null).length
  return {
    correct,
    incorrect: total - correct - pending,
    pending,
    total,
    percent: total ? Math.round((1000 * correct) / total) / 10 : 0,
  }
}

function resultView(quiz: QuizRecord, attempt: Attempt): QuizResult {
  const results: QuizQuestionResult[] = quiz.questions.map((question) => {
    const mark = attempt.grades[question.question_id]
    const correct = mark === undefined ? false : mark
    return {
      question_id: question.question_id,
      type: question.type,
      your_answer: attempt.answers[question.question_id] ?? null,
      correct,
      self_grade_required: correct === null,
      self_graded: attempt.self_graded.includes(question.question_id),
      correct_answer: question.answer,
      ...(question.tolerance !== undefined ? { tolerance: question.tolerance } : {}),
      explanation: question.explanation,
      ...(question.rubric !== undefined ? { rubric: question.rubric } : {}),
      slide_numbers: question.slide_numbers,
    }
  })
  const score = scoreOf(attempt, quiz.questions.length)
  return {
    quiz_id: quiz.quiz_id,
    attempt_id: attempt.attempt_id,
    submitted_at: attempt.submitted_at,
    score,
    self_grade_required: score.pending > 0,
    results,
  }
}

function summaryOf(quiz: QuizRecord, lecture: Lecture, now: number): QuizSummary {
  const waiting = quiz.readyAt === null
  // A quiz that waits for a lecture that failed will never be written.
  const lost = waiting && lecture.status === 'failed'
  const ready = quiz.readyAt !== null && now >= quiz.readyAt
  const scores = quiz.attempts.map((attempt) => scoreOf(attempt, quiz.questions.length).percent)
  return {
    quiz_id: quiz.quiz_id,
    status: lost ? 'failed' : waiting ? 'queued' : ready ? 'ready' : 'generating',
    difficulty: quiz.difficulty,
    count: ready ? quiz.questions.length : quiz.requested,
    requested_count: quiz.requested,
    types: quiz.types,
    created_at: iso(quiz.createdAt),
    attempt_count: quiz.attempts.length,
    best_score: scores.length ? Math.max(...scores) : null,
    error_message: lost ? 'The lecture could not be processed, so this quiz was not written.' : null,
  }
}

function publicQuestion(question: StoredQuestion, reveal: boolean): QuizQuestion {
  const { answer, explanation, tolerance, rubric, ...visible } = question
  return reveal
    ? { ...visible, answer, explanation, ...(tolerance !== undefined ? { tolerance } : {}), ...(rubric !== undefined ? { rubric } : {}) }
    : visible
}

function quizView(quiz: QuizRecord, lecture: Lecture, now: number): Quiz {
  const summary = summaryOf(quiz, lecture, now)
  const ready = summary.status === 'ready'
  const latest = quiz.attempts[quiz.attempts.length - 1]
  const submitted = !!latest
  return {
    ...summary,
    lecture_id: lecture.lecture_id,
    generated_at: ready && quiz.readyAt !== null ? iso(quiz.readyAt) : null,
    model_id: ready ? SAMPLE_MODEL_ID : '',
    submitted,
    questions: ready ? quiz.questions.map((question) => publicQuestion(question, submitted)) : [],
    result: ready && latest ? resultView(quiz, latest) : null,
  }
}

function readQuizRequest(body: Record<string, unknown>):
  | { difficulty: QuizDifficulty; count: number; types: QuestionType[] }
  | StudyReply {
  const difficulty = body.difficulty ?? 'medium'
  if (!DIFFICULTIES.includes(difficulty as QuizDifficulty)) {
    return fail(400, 'validation_error', "'difficulty' must be one of: easy, medium, hard.")
  }
  const count = body.count ?? 10
  if (typeof count !== 'number' || !Number.isInteger(count) || count < MIN_QUESTIONS || count > MAX_QUESTIONS) {
    return fail(400, 'validation_error', `'count' must be a whole number from ${MIN_QUESTIONS} to ${MAX_QUESTIONS}.`)
  }
  let types = QUESTION_TYPES
  if (body.types !== undefined && body.types !== null) {
    const given = body.types
    if (!Array.isArray(given) || given.length === 0 || given.some((type) => !QUESTION_TYPES.includes(type as QuestionType))) {
      return fail(400, 'validation_error', `'types' must be a list with one or more of: ${QUESTION_TYPES.join(', ')}.`)
    }
    types = QUESTION_TYPES.filter((type) => given.includes(type))
  }
  return { difficulty: difficulty as QuizDifficulty, count, types }
}

/* ---------- Routes ---------- */

/** Handles `/lectures/{id}/flashcards...` and `/lectures/{id}/quizzes...`. Returns null for an unknown route. */
export function handleStudyRoute(request: StudyRequest): StudyReply | null {
  const { method, segments, lecture, slides, now } = request
  const [area, second, third] = segments
  const is = (m: string, length: number) => method === m && segments.length === length
  const state = stateFor(lecture, now)
  startWhatWaited(state, lecture, slides, now)
  // Only a lecture that will never finish by itself is refused: it failed, or its file never arrived.
  const usable = lecture.status === 'completed' || isOnItsWay(lecture)
  const notReady = () =>
    fail(409, 'lecture_not_ready', 'This lecture could not be processed, so there is nothing to study from yet.')

  if (area === 'flashcards') {
    if (is('GET', 1)) return ok(flashcardsView(state, lecture, now))

    if (is('POST', 1)) {
      if (!usable) return notReady()
      if (lecture.status !== 'completed') {
        state.flashcardsWaiting = true // written when the lecture is ready
      } else if (!state.flashcards) {
        state.flashcards = { readyAt: now + MOCK_FLASHCARDS_MS, cards: placeholderFlashcards(slides) }
      }
      const view = flashcardsView(state, lecture, now)
      return ok(view, view.status === 'ready' ? 200 : 202)
    }

    if (second === 'progress' && is('PUT', 2)) {
      const body = request.body()
      const cardId = body.card_id
      const cardState = body.state ?? null
      if (typeof cardId !== 'string' || !cardId) return fail(400, 'validation_error', "'card_id' is required.")
      if (cardState !== null && cardState !== 'known' && cardState !== 'review') {
        return fail(400, 'validation_error', '\'state\' must be "known", "review" or null.')
      }
      if (flashcardsView(state, lecture, now).status !== 'ready') {
        return fail(404, 'flashcards_not_ready', 'This lecture has no flashcards yet.')
      }
      if (!state.flashcards!.cards.some((card) => card.card_id === cardId)) {
        return fail(404, 'card_not_found', 'This flashcard does not exist.')
      }
      if (cardState === null) delete state.progress[cardId]
      else state.progress[cardId] = cardState
      return ok({ progress: { ...state.progress } })
    }
    return null
  }

  if (area !== 'quizzes') return null

  if (is('GET', 1)) {
    const quizzes = [...state.quizzes.values()]
      .sort((a, b) => b.createdAt - a.createdAt)
      .map((quiz) => summaryOf(quiz, lecture, now))
    return ok({ quizzes })
  }

  if (is('POST', 1)) {
    const parsed = readQuizRequest(request.body())
    if ('status' in parsed) return parsed
    if (!usable) return notReady()
    if (quizRequests >= MOCK_MAX_QUIZZES_PER_DAY) {
      return fail(
        429,
        'quiz_limit_reached',
        `You have reached today's limit of ${MOCK_MAX_QUIZZES_PER_DAY} new quizzes. You can still retake your earlier quizzes, and the limit resets tomorrow.`,
      )
    }
    quizRequests++
    // Several quizzes can be asked for one after another: each is its own entry in the list.
    const waits = lecture.status !== 'completed'
    const questions = waits
      ? [] // written once the lecture is ready (startWhatWaited)
      : lecture.lecture_id === SAMPLE_LECTURE_ID
        ? pickSampleQuestions(parsed.difficulty, parsed.count, parsed.types)
        : placeholderQuestions(slides, parsed.difficulty, parsed.count, parsed.types)
    const quiz: QuizRecord = {
      quiz_id: crypto.randomUUID(),
      difficulty: parsed.difficulty,
      requested: parsed.count,
      types: parsed.types,
      createdAt: now,
      readyAt: waits ? null : now + MOCK_QUIZ_MS,
      questions,
      attempts: [],
    }
    state.quizzes.set(quiz.quiz_id, quiz)
    return ok({ quiz_id: quiz.quiz_id, status: waits ? 'queued' : 'generating' }, 202)
  }

  const quiz = second ? state.quizzes.get(second) : undefined
  if (!quiz) return second ? fail(404, 'quiz_not_found', 'Quiz not found.') : null

  if (is('GET', 2)) return ok(quizView(quiz, lecture, now))

  if (third === 'submit' && (is('POST', 3) || is('PATCH', 3))) {
    const body = request.body()
    if (quiz.readyAt === null || now < quiz.readyAt) return fail(409, 'quiz_not_ready', 'This quiz is not ready yet.')

    if (method === 'POST') {
      const answers = body.answers
      if (!answers || typeof answers !== 'object' || Array.isArray(answers)) {
        return fail(400, 'validation_error', "'answers' must be an object: {question_id: answer}.")
      }
      const given = answers as Record<string, unknown>
      const attempt: Attempt = {
        attempt_id: crypto.randomUUID(),
        submitted_at: iso(now),
        answers: {},
        grades: {},
        self_graded: [],
      }
      for (const question of quiz.questions) {
        const answer = normaliseAnswer(question, given[question.question_id])
        attempt.answers[question.question_id] = answer
        attempt.grades[question.question_id] = grade(question, answer)
      }
      quiz.attempts.push(attempt)
      return ok(resultView(quiz, attempt))
    }

    const marks = body.self_grades
    if (
      !marks ||
      typeof marks !== 'object' ||
      Array.isArray(marks) ||
      Object.keys(marks).length === 0 ||
      Object.values(marks).some((mark) => typeof mark !== 'boolean')
    ) {
      return fail(400, 'validation_error', "'self_grades' must be an object: {question_id: true or false}.")
    }
    if (quiz.attempts.length === 0) {
      return fail(409, 'quiz_not_submitted', 'Submit the quiz before grading your own answers.')
    }
    const attempt =
      typeof body.attempt_id === 'string'
        ? quiz.attempts.find((candidate) => candidate.attempt_id === body.attempt_id)
        : quiz.attempts[quiz.attempts.length - 1]
    if (!attempt) return fail(404, 'attempt_not_found', 'That attempt does not exist.')
    for (const question of quiz.questions) {
      const mark = (marks as Record<string, boolean>)[question.question_id]
      const selfGraded = question.type === 'short_answer' || question.type === 'conceptual'
      if (mark === undefined || !selfGraded || attempt.answers[question.question_id] === null) continue
      attempt.grades[question.question_id] = mark
      if (!attempt.self_graded.includes(question.question_id)) attempt.self_graded.push(question.question_id)
    }
    return ok(resultView(quiz, attempt))
  }

  return null
}
