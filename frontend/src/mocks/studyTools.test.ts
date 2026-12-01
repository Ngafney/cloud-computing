/**
 * Checks that the mock flashcard and quiz endpoints behave the way docs/API.md
 * says the real ones do, so demo mode is a fair rehearsal for the real backend.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import type {
  CreateQuizResponse,
  FlashcardsResponse,
  Quiz,
  QuizResult,
  QuizSummary,
} from '@/api/studyTypes'
import type { LoginResponse, UploadResponse } from '@/api/types'
import { buildUploadForm } from '@/api/upload'
import { MOCK_API_URL } from '@/config'
import { SAMPLE_COURSE_ID, SAMPLE_FAILED_LECTURE_ID, SAMPLE_LECTURE_ID } from './sampleData'
import { MOCK_PER_SLIDE_MS, MOCK_START_MS, MOCK_STUDY_GUIDE_MS, mockFetch, mockSettings, mockUpload, resetMockServer } from './server'
import { sampleFlashcards, sampleQuestionBank } from './studySampleData'
import { MOCK_FLASHCARDS_MS, MOCK_MAX_QUIZZES_PER_DAY, MOCK_QUIZ_MS, SAMPLE_QUIZ_ID } from './studyTools'

let now = Date.parse('2026-03-01T10:00:00Z')
let token = ''
const base = `/lectures/${SAMPLE_LECTURE_ID}`

async function call(method: string, path: string, body?: unknown, auth = true): Promise<Response> {
  const headers: Record<string, string> = {}
  if (auth) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  return mockFetch(`${MOCK_API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

async function json<T>(response: Response): Promise<T> {
  return (await response.json()) as T
}

async function errorCode(response: Response): Promise<string> {
  return (await json<{ error: { code: string } }>(response)).error.code
}

/** Uploads a PDF in mock mode and lets its pretend processing finish. Returns the lecture id. */
async function uploadedLecture(): Promise<string> {
  const response = await call('POST', '/lectures/upload', {
    course_id: SAMPLE_COURSE_ID,
    title: 'Week 1',
    filename: 'week-1.pdf',
    file_size: 13,
  })
  const { lecture, upload } = await json<UploadResponse>(response)
  const file = new File(['%PDF-1.4 test'], 'week-1.pdf', { type: 'application/pdf' })
  await mockUpload(upload.url, buildUploadForm(upload.fields, file))
  await Promise.resolve()
  now += MOCK_START_MS + 3 * MOCK_PER_SLIDE_MS + MOCK_STUDY_GUIDE_MS + 1
  return lecture.lecture_id
}

async function newQuiz(body: Record<string, unknown> = { difficulty: 'medium', count: 5 }): Promise<string> {
  const response = await call('POST', `${base}/quizzes`, body)
  expect(response.status).toBe(202)
  const created = await json<CreateQuizResponse>(response)
  expect(created.status).toBe('generating')
  return created.quiz_id
}

beforeEach(async () => {
  now = Date.parse('2026-03-01T10:00:00Z')
  mockSettings.latencyMs = 0
  mockSettings.now = () => now
  mockSettings.readPdfPages = async () => ['Intro to queues', 'Arrival rate', 'Service rate']
  resetMockServer()
  const login = await call('POST', '/auth/login', { email: 'student@example.edu', password: 'anything' }, false)
  token = (await json<LoginResponse>(login)).token
})

describe('flashcards', () => {
  it('gives the sample lecture a finished deck with slide references and LaTeX', async () => {
    const response = await call('GET', `${base}/flashcards`)
    expect(response.status).toBe(200)
    const body = await json<FlashcardsResponse>(response)
    expect(Object.keys(body).sort()).toEqual(['cards', 'error_message', 'generated_at', 'model_id', 'progress', 'status'])
    expect(body.status).toBe('ready')
    expect(body.cards).toHaveLength(sampleFlashcards.length)
    expect(body.cards.length).toBeGreaterThanOrEqual(15)
    expect(body.cards.length).toBeLessThanOrEqual(30)
    expect(body.progress).toEqual({})
    for (const card of body.cards) {
      expect(Object.keys(card).sort()).toEqual(['back', 'card_id', 'front', 'slide_numbers', 'type'])
      expect(card.slide_numbers.length).toBeGreaterThan(0)
      expect(card.slide_numbers.every((n) => n >= 1 && n <= 3)).toBe(true)
    }
    expect(new Set(body.cards.map((card) => card.card_id)).size).toBe(body.cards.length)
    expect(new Set(body.cards.map((card) => card.type)).size).toBe(5)
    expect(body.cards.some((card) => card.back.includes('\\frac'))).toBe(true)
  })

  it('generates cards for an uploaded lecture: not_generated, generating, then ready', async () => {
    const lectureId = await uploadedLecture()
    const path = `/lectures/${lectureId}/flashcards`
    expect((await json<FlashcardsResponse>(await call('GET', path))).status).toBe('not_generated')

    const started = await call('POST', path)
    expect(started.status).toBe(202)
    expect(await json<FlashcardsResponse>(started)).toMatchObject({ status: 'generating', cards: [] })
    // Asking again changes nothing.
    expect((await call('POST', path)).status).toBe(202)
    now += MOCK_FLASHCARDS_MS - 1
    expect((await json<FlashcardsResponse>(await call('GET', path))).status).toBe('generating')

    now += 1
    const ready = await json<FlashcardsResponse>(await call('GET', path))
    expect(ready.status).toBe('ready')
    expect(ready.cards).toHaveLength(6) // two per slide
    expect(ready.cards[0]!.back).toContain('mock mode')
    const again = await call('POST', path)
    expect(again.status).toBe(200)
    expect((await json<FlashcardsResponse>(again)).cards).toHaveLength(6)
  })

  it('refuses to generate for a lecture that is not finished, and 404s for unknown lectures', async () => {
    const failed = await call('POST', `/lectures/${SAMPLE_FAILED_LECTURE_ID}/flashcards`)
    expect(failed.status).toBe(409)
    expect(await errorCode(failed)).toBe('lecture_not_ready')
    expect((await call('GET', '/lectures/nope/flashcards')).status).toBe(404)
    expect((await call('GET', `${base}/flashcards`, undefined, false)).status).toBe(401)
  })

  it('saves, changes and clears card marks with PUT', async () => {
    const path = `${base}/flashcards/progress`
    let response = await call('PUT', path, { card_id: 'c01', state: 'known' })
    expect(response.status).toBe(200)
    expect(await json(response)).toEqual({ progress: { c01: 'known' } })
    response = await call('PUT', path, { card_id: 'c02', state: 'review' })
    expect(await json(response)).toEqual({ progress: { c01: 'known', c02: 'review' } })
    await call('PUT', path, { card_id: 'c01', state: null })
    const view = await json<FlashcardsResponse>(await call('GET', `${base}/flashcards`))
    expect(view.progress).toEqual({ c02: 'review' })
  })

  it('validates card marks', async () => {
    const path = `${base}/flashcards/progress`
    expect((await call('PUT', path, { card_id: 'c01', state: 'mastered' })).status).toBe(400)
    expect((await call('PUT', path, { state: 'known' })).status).toBe(400)
    const unknown = await call('PUT', path, { card_id: 'c99', state: 'known' })
    expect(unknown.status).toBe(404)
    expect(await errorCode(unknown)).toBe('card_not_found')
    const lectureId = await uploadedLecture()
    const early = await call('PUT', `/lectures/${lectureId}/flashcards/progress`, { card_id: 'c01', state: 'known' })
    expect(early.status).toBe(404)
    expect(await errorCode(early)).toBe('flashcards_not_ready')
  })
})

describe('asking before the lecture is ready', () => {
  /** A lecture whose pretend processing has only just begun. */
  async function lectureInProgress(): Promise<string> {
    const response = await call('POST', '/lectures/upload', {
      course_id: SAMPLE_COURSE_ID,
      title: 'Week 2',
      filename: 'week-2.pdf',
      file_size: 13,
    })
    const { lecture, upload } = await json<UploadResponse>(response)
    await mockUpload(upload.url, buildUploadForm(upload.fields, new File(['%PDF-1.4'], 'week-2.pdf', { type: 'application/pdf' })))
    await Promise.resolve()
    now += MOCK_START_MS + 100
    return lecture.lecture_id
  }
  const finishLecture = () => {
    now += 3 * MOCK_PER_SLIDE_MS + MOCK_STUDY_GUIDE_MS
  }

  it('queues flashcards and writes them when the lecture has finished processing', async () => {
    const path = `/lectures/${await lectureInProgress()}/flashcards`
    expect((await json<FlashcardsResponse>(await call('GET', path))).status).toBe('not_generated')
    const asked = await call('POST', path)
    expect(asked.status).toBe(202) // accepted, not refused with 409
    expect(await json<FlashcardsResponse>(asked)).toMatchObject({ status: 'queued', cards: [] })
    expect((await call('POST', path)).status).toBe(202) // asking again changes nothing
    expect((await json<FlashcardsResponse>(await call('GET', path))).status).toBe('queued')

    finishLecture()
    expect((await json<FlashcardsResponse>(await call('GET', path))).status).toBe('generating')
    now += MOCK_FLASHCARDS_MS
    const ready = await json<FlashcardsResponse>(await call('GET', path))
    expect(ready.status).toBe('ready')
    expect(ready.cards).toHaveLength(6)
  })

  it('queues several quizzes one after another and starts them all when the lecture is ready', async () => {
    const lectureId = await lectureInProgress()
    const path = `/lectures/${lectureId}/quizzes`
    const ids: string[] = []
    for (const difficulty of ['easy', 'medium', 'hard']) {
      const response = await call('POST', path, { difficulty, count: 5 })
      expect(response.status).toBe(202)
      const created = await json<CreateQuizResponse>(response)
      expect(created.status).toBe('queued')
      ids.push(created.quiz_id)
      now += 10
    }
    const listed = async () => (await json<{ quizzes: QuizSummary[] }>(await call('GET', path))).quizzes
    expect((await listed()).map((quiz) => quiz.status)).toEqual(['queued', 'queued', 'queued'])
    const waiting = await json<Quiz>(await call('GET', `${path}/${ids[0]}`))
    expect(waiting).toMatchObject({ status: 'queued', questions: [], result: null, generated_at: null })
    expect((await call('POST', `${path}/${ids[0]}/submit`, { answers: {} })).status).toBe(409)

    finishLecture()
    expect((await listed()).map((quiz) => quiz.status)).toEqual(['generating', 'generating', 'generating'])
    now += MOCK_QUIZ_MS
    expect((await listed()).map((quiz) => quiz.status)).toEqual(['ready', 'ready', 'ready'])
    const ready = await json<Quiz>(await call('GET', `${path}/${ids[2]}`))
    expect(ready.difficulty).toBe('hard')
    expect(ready.questions).toHaveLength(5)

    // On a finished lecture a new quiz starts at once, also right after another one.
    const first = await json<CreateQuizResponse>(await call('POST', path, { difficulty: 'easy', count: 5 }))
    const second = await json<CreateQuizResponse>(await call('POST', path, { difficulty: 'easy', count: 5 }))
    expect([first.status, second.status]).toEqual(['generating', 'generating'])
    expect(await listed()).toHaveLength(5)
  })

  it('shows a waiting quiz as failed when its lecture fails', async () => {
    const response = await call('POST', '/lectures/upload', {
      course_id: SAMPLE_COURSE_ID,
      title: 'Broken',
      filename: 'this-will-fail.pdf',
      file_size: 13,
    })
    const { lecture, upload } = await json<UploadResponse>(response)
    await mockUpload(upload.url, buildUploadForm(upload.fields, new File(['%PDF-1.4'], 'this-will-fail.pdf', { type: 'application/pdf' })))
    await Promise.resolve()
    now += MOCK_START_MS + 100
    const path = `/lectures/${lecture.lecture_id}/quizzes`
    expect((await call('POST', path, { difficulty: 'easy', count: 5 })).status).toBe(202)
    expect((await call('POST', `/lectures/${lecture.lecture_id}/flashcards`)).status).toBe(202)

    now += 3 * MOCK_PER_SLIDE_MS // the sample failure has happened
    const [quiz] = (await json<{ quizzes: QuizSummary[] }>(await call('GET', path))).quizzes
    expect(quiz).toMatchObject({ status: 'failed', error_message: expect.stringContaining('could not be processed') })
    const cards = await json<FlashcardsResponse>(await call('GET', `/lectures/${lecture.lecture_id}/flashcards`))
    expect(cards.status).toBe('not_generated')
    expect((await call('POST', path, { difficulty: 'easy', count: 5 })).status).toBe(409)
  })
})

describe('practice quizzes', () => {
  it('starts with one sample quiz that is ready and has never been taken', async () => {
    const { quizzes } = await json<{ quizzes: QuizSummary[] }>(await call('GET', `${base}/quizzes`))
    expect(quizzes).toHaveLength(1)
    expect(quizzes[0]).toMatchObject({
      quiz_id: SAMPLE_QUIZ_ID,
      status: 'ready',
      difficulty: 'medium',
      count: 6,
      attempt_count: 0,
      best_score: null,
      error_message: null,
    })
    const quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`))
    expect(quiz.questions).toHaveLength(6)
    expect(new Set(quiz.questions.map((q) => q.type)).size).toBeGreaterThanOrEqual(4)
    const calculation = quiz.questions.find((q) => q.type === 'computational')
    expect(calculation?.prompt).toContain('$P(D \\mid +)$') // a LaTeX calculation question
  })

  it('writes a new quiz: generating first, without questions, then ready', async () => {
    const quizId = await newQuiz({ difficulty: 'hard', count: 8, types: ['true_false', 'multiple_choice'] })
    let quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${quizId}`))
    expect(quiz).toMatchObject({ status: 'generating', questions: [], result: null, submitted: false, count: 8 })
    const early = await call('POST', `${base}/quizzes/${quizId}/submit`, { answers: {} })
    expect(early.status).toBe(409)
    expect(await errorCode(early)).toBe('quiz_not_ready')

    now += MOCK_QUIZ_MS
    quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${quizId}`))
    expect(quiz.status).toBe('ready')
    expect(quiz.types).toEqual(['multiple_choice', 'true_false'])
    expect(quiz.questions).toHaveLength(8)
    expect(quiz.count).toBe(8)
    expect(new Set(quiz.questions.map((q) => q.type))).toEqual(new Set(['multiple_choice', 'true_false']))
    expect(quiz.questions.map((q) => q.question_id)).toEqual(['q01', 'q02', 'q03', 'q04', 'q05', 'q06', 'q07', 'q08'])

    const { quizzes } = await json<{ quizzes: QuizSummary[] }>(await call('GET', `${base}/quizzes`))
    expect(quizzes.map((q) => q.quiz_id)).toEqual([quizId, SAMPLE_QUIZ_ID]) // newest first
  })

  it('prefers questions of the requested difficulty', async () => {
    const quizId = await newQuiz({ difficulty: 'hard', count: 5 })
    now += MOCK_QUIZ_MS
    const quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${quizId}`))
    const hardInBank = sampleQuestionBank.filter((q) => q.difficulty === 'hard').length
    expect(quiz.questions.filter((q) => q.difficulty === 'hard')).toHaveLength(Math.min(5, hardInBank))
  })

  it('never sends answers, explanations or rubrics before the quiz is submitted', async () => {
    const quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`))
    for (const question of quiz.questions) {
      expect(question).not.toHaveProperty('answer')
      expect(question).not.toHaveProperty('explanation')
      expect(question).not.toHaveProperty('rubric')
      expect(question).not.toHaveProperty('tolerance')
    }
    const text = JSON.stringify(quiz)
    expect(text).not.toContain('0.161')
    expect(text).not.toContain('belief before the evidence')

    await call('POST', `${base}/quizzes/${SAMPLE_QUIZ_ID}/submit`, { answers: {} })
    const after = await json<Quiz>(await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`))
    expect(after.submitted).toBe(true)
    for (const question of after.questions) {
      expect(question).toHaveProperty('answer')
      expect(question.explanation).toBeTruthy()
    }
  })

  it('grades choices and numbers itself and leaves written answers to the student', async () => {
    const quizId = await newQuiz({ difficulty: 'medium', count: 16 }) // the whole sample bank
    now += MOCK_QUIZ_MS
    const quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${quizId}`))
    const bank = new Map(sampleQuestionBank.map((q) => [q.prompt, q]))
    const answers: Record<string, unknown> = {}
    let autoGraded = 0
    let written = 0
    for (const question of quiz.questions) {
      const stored = bank.get(question.prompt)!
      if (question.type === 'short_answer' || question.type === 'conceptual') {
        answers[question.question_id] = 'My own words.'
        written++
      } else {
        // Numbers are given slightly off (0.5 %), which the 1 % tolerance accepts.
        answers[question.question_id] = typeof stored.answer === 'number' && question.type === 'computational'
          ? stored.answer * 1.005
          : stored.answer
        autoGraded++
      }
    }
    const response = await call('POST', `${base}/quizzes/${quizId}/submit`, { answers })
    expect(response.status).toBe(200)
    const result = await json<QuizResult>(response)
    expect(result.score).toEqual({
      correct: autoGraded,
      incorrect: 0,
      pending: written,
      total: quiz.questions.length,
      percent: Math.round((1000 * autoGraded) / quiz.questions.length) / 10,
    })
    expect(result.self_grade_required).toBe(true)
    for (const entry of result.results) {
      const selfGraded = entry.type === 'short_answer' || entry.type === 'conceptual'
      expect(entry.correct).toBe(selfGraded ? null : true)
      expect(entry.self_grade_required).toBe(selfGraded)
      expect(entry.explanation).toBeTruthy()
      expect(entry.slide_numbers.length).toBeGreaterThan(0)
      if (selfGraded) expect(entry.rubric).toBeTruthy()
      if (entry.type === 'computational') expect(entry.tolerance).toBe(0.01)
    }
  })

  it('marks wrong, out-of-tolerance and blank answers as incorrect', async () => {
    const quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`))
    const bank = new Map(sampleQuestionBank.map((q) => [q.prompt, q]))
    const answers: Record<string, unknown> = {}
    for (const question of quiz.questions) {
      const stored = bank.get(question.prompt)!
      if (question.type === 'multiple_choice') answers[question.question_id] = ((stored.answer as number) + 1) % 4
      if (question.type === 'true_false') answers[question.question_id] = !(stored.answer as boolean)
      if (question.type === 'computational') answers[question.question_id] = (stored.answer as number) * 1.02
      // written questions are left blank
    }
    const result = await json<QuizResult>(await call('POST', `${base}/quizzes/${SAMPLE_QUIZ_ID}/submit`, { answers }))
    expect(result.score).toMatchObject({ correct: 0, pending: 0, incorrect: quiz.questions.length, percent: 0 })
    expect(result.self_grade_required).toBe(false)
    expect(result.results.every((entry) => entry.correct === false && !entry.self_grade_required)).toBe(true)
    expect(result.results.filter((entry) => entry.your_answer === null).length).toBeGreaterThan(0)
  })

  it('records self-grades with PATCH and keeps the best score across attempts', async () => {
    const path = `${base}/quizzes/${SAMPLE_QUIZ_ID}/submit`
    const before = await call('PATCH', path, { self_grades: { q01: true } })
    expect(before.status).toBe(409)
    expect(await errorCode(before)).toBe('quiz_not_submitted')

    const quiz = await json<Quiz>(await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`))
    const written = quiz.questions.filter((q) => q.type === 'short_answer' || q.type === 'conceptual')
    const auto = quiz.questions.find((q) => q.type === 'true_false')!
    expect(written.length).toBeGreaterThan(0)
    const answers = Object.fromEntries(written.map((q) => [q.question_id, 'An answer.']))
    const first = await json<QuizResult>(await call('POST', path, { answers }))
    expect(first.score).toMatchObject({ correct: 0, pending: written.length })

    const marks = Object.fromEntries(written.map((q) => [q.question_id, true]))
    const graded = await json<QuizResult>(
      await call('PATCH', path, { self_grades: { ...marks, [auto.question_id]: true }, attempt_id: first.attempt_id }),
    )
    expect(graded.attempt_id).toBe(first.attempt_id)
    expect(graded.score).toMatchObject({ correct: written.length, pending: 0 })
    expect(graded.self_grade_required).toBe(false)
    // An auto-graded question cannot be overruled.
    expect(graded.results.find((entry) => entry.question_id === auto.question_id)?.correct).toBe(false)
    expect(graded.results.filter((entry) => entry.self_graded)).toHaveLength(written.length)

    expect((await call('PATCH', path, { self_grades: {} })).status).toBe(400)
    expect((await call('PATCH', path, { self_grades: { q01: 'yes' } })).status).toBe(400)
    expect((await call('PATCH', path, { self_grades: { q01: true }, attempt_id: 'nope' })).status).toBe(404)

    const second = await json<QuizResult>(await call('POST', path, { answers: {} }))
    expect(second.score.percent).toBe(0)
    const after = await json<Quiz>(await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`))
    expect(after.attempt_count).toBe(2)
    expect(after.best_score).toBe(graded.score.percent)
    expect(after.result?.attempt_id).toBe(second.attempt_id)
  })

  it('validates quiz requests and submissions', async () => {
    for (const body of [
      { difficulty: 'extreme', count: 5 },
      { difficulty: 'easy', count: 4 },
      { difficulty: 'easy', count: 21 },
      { difficulty: 'easy', count: 7.5 },
      { difficulty: 'easy', count: 5, types: [] },
      { difficulty: 'easy', count: 5, types: ['essay'] },
    ]) {
      const response = await call('POST', `${base}/quizzes`, body)
      expect(response.status, JSON.stringify(body)).toBe(400)
    }
    expect((await call('POST', `${base}/quizzes/${SAMPLE_QUIZ_ID}/submit`, { answers: [] })).status).toBe(400)
    const missing = await call('GET', `${base}/quizzes/nope`)
    expect(missing.status).toBe(404)
    expect(await errorCode(missing)).toBe('quiz_not_found')
    const notReady = await call('POST', `/lectures/${SAMPLE_FAILED_LECTURE_ID}/quizzes`, { difficulty: 'easy', count: 5 })
    expect(notReady.status).toBe(409)
  })

  it('allows 10 new quizzes a day, then answers 429 quiz_limit_reached', async () => {
    for (let i = 0; i < MOCK_MAX_QUIZZES_PER_DAY; i++) await newQuiz()
    const response = await call('POST', `${base}/quizzes`, { difficulty: 'easy', count: 5 })
    expect(response.status).toBe(429)
    expect(await errorCode(response)).toBe('quiz_limit_reached')
    // Invalid requests were not counted, and existing quizzes can still be opened.
    expect((await call('GET', `${base}/quizzes/${SAMPLE_QUIZ_ID}`)).status).toBe(200)
  })

  it('writes placeholder questions of the chosen types for an uploaded lecture', async () => {
    const lectureId = await uploadedLecture()
    const created = await json<CreateQuizResponse>(
      await call('POST', `/lectures/${lectureId}/quizzes`, { difficulty: 'easy', count: 7, types: ['computational', 'short_answer'] }),
    )
    now += MOCK_QUIZ_MS
    const quiz = await json<Quiz>(await call('GET', `/lectures/${lectureId}/quizzes/${created.quiz_id}`))
    expect(quiz.questions).toHaveLength(7)
    expect(new Set(quiz.questions.map((q) => q.type))).toEqual(new Set(['short_answer', 'computational']))
    expect(quiz.questions[0]!.prompt).toContain('mock mode')
    // The other lecture's quizzes are not visible here.
    const { quizzes } = await json<{ quizzes: QuizSummary[] }>(await call('GET', `/lectures/${lectureId}/quizzes`))
    expect(quizzes).toHaveLength(1)
  })

  it('forgets everything when the mock server is reset', async () => {
    await call('PUT', `${base}/flashcards/progress`, { card_id: 'c01', state: 'known' })
    await newQuiz()
    resetMockServer()
    expect((await json<FlashcardsResponse>(await call('GET', `${base}/flashcards`))).progress).toEqual({})
    expect((await json<{ quizzes: QuizSummary[] }>(await call('GET', `${base}/quizzes`))).quizzes).toHaveLength(1)
  })
})
