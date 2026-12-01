import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setAuthBridge } from './http'
import { studyApi } from './studyClient'
import type { FlashcardsResponse, Quiz, QuizResult } from './studyTypes'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const flashcards: FlashcardsResponse = {
  status: 'ready',
  cards: [{ card_id: 'c01', front: 'Why?', back: 'Because $x$.', type: 'concept', slide_numbers: [2] }],
  generated_at: '2026-03-01T10:00:00.000Z',
  model_id: 'us.amazon.nova-lite-v1:0',
  progress: { c01: 'known' },
  error_message: null,
}

const result: QuizResult = {
  quiz_id: 'quiz-1',
  attempt_id: 'attempt-1',
  submitted_at: '2026-03-01T10:05:00.000Z',
  score: { correct: 1, incorrect: 0, pending: 1, total: 2, percent: 50 },
  self_grade_required: true,
  results: [],
}

describe('flashcard and quiz API client', () => {
  const fetchMock = vi.fn<typeof fetch>()
  const onUnauthorized = vi.fn()

  /** The one request that was made: its path, method and JSON body. */
  function lastRequest() {
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]!
    return {
      path: new URL(String(url), 'https://api.test').pathname,
      method: init?.method,
      body: init?.body === undefined ? undefined : (JSON.parse(String(init.body)) as unknown),
      headers: new Headers(init?.headers),
    }
  }

  beforeEach(() => {
    fetchMock.mockReset()
    onUnauthorized.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    setAuthBridge({ getToken: () => 'token-123', onUnauthorized })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    setAuthBridge(null)
  })

  it('reads the flashcards of a lecture', async () => {
    fetchMock.mockResolvedValue(jsonResponse(flashcards))
    await expect(studyApi.getFlashcards('lec-1')).resolves.toEqual(flashcards)
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/flashcards$/)
    expect(request.method).toBe('GET')
    expect(request.headers.get('Authorization')).toBe('Bearer token-123')
  })

  it('starts generation with a POST that has no body and accepts the 202 reply', async () => {
    const generating = { ...flashcards, status: 'generating', cards: [], generated_at: null, progress: {} }
    fetchMock.mockResolvedValue(jsonResponse(generating, 202))
    await expect(studyApi.generateFlashcards('lec-1')).resolves.toEqual(generating)
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/flashcards$/)
    expect(request.method).toBe('POST')
    expect(request.body).toBeUndefined()
    expect(request.headers.has('Content-Type')).toBe(false)
  })

  it('saves a card mark with PUT and returns the progress map', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ progress: { c01: 'review' } }))
    await expect(studyApi.setFlashcardProgress('lec-1', { card_id: 'c01', state: 'review' })).resolves.toEqual({
      c01: 'review',
    })
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/flashcards\/progress$/)
    expect(request.method).toBe('PUT')
    expect(request.body).toEqual({ card_id: 'c01', state: 'review' })
  })

  it('clears a card mark by sending state null (not leaving the field out)', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ progress: {} }))
    await expect(studyApi.setFlashcardProgress('lec-1', { card_id: 'c01', state: null })).resolves.toEqual({})
    expect(lastRequest().body).toEqual({ card_id: 'c01', state: null })
  })

  it('lists the quizzes of a lecture', async () => {
    const quizzes = [
      {
        quiz_id: 'quiz-1',
        status: 'ready',
        difficulty: 'hard',
        count: 10,
        types: ['multiple_choice'],
        created_at: '2026-03-01T10:00:00.000Z',
        attempt_count: 2,
        best_score: 80,
        error_message: null,
      },
    ]
    fetchMock.mockResolvedValue(jsonResponse({ quizzes }))
    await expect(studyApi.listQuizzes('lec-1')).resolves.toEqual(quizzes)
    expect(lastRequest().path).toMatch(/\/lectures\/lec-1\/quizzes$/)
  })

  it('requests a new quiz with difficulty, count and types', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ quiz_id: 'quiz-9', status: 'generating' }, 202))
    const body = { difficulty: 'hard' as const, count: 15, types: ['computational' as const, 'conceptual' as const] }
    await expect(studyApi.createQuiz('lec-1', body)).resolves.toEqual({ quiz_id: 'quiz-9', status: 'generating' })
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/quizzes$/)
    expect(request.method).toBe('POST')
    expect(request.body).toEqual(body)
  })

  it('passes on the daily quiz limit as an ApiError with its message', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'quiz_limit_reached', message: "You have reached today's limit of 10 new quizzes." } }, 429),
    )
    await expect(studyApi.createQuiz('lec-1', { difficulty: 'easy', count: 5 })).rejects.toMatchObject({
      status: 429,
      code: 'quiz_limit_reached',
      message: "You have reached today's limit of 10 new quizzes.",
    })
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('reads one quiz', async () => {
    const quiz = { quiz_id: 'quiz-1', status: 'generating', questions: [], result: null } as unknown as Quiz
    fetchMock.mockResolvedValue(jsonResponse(quiz))
    await expect(studyApi.getQuiz('lec-1', 'quiz-1')).resolves.toEqual(quiz)
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/quizzes\/quiz-1$/)
    expect(request.method).toBe('GET')
  })

  it('submits answers of every kind, including blanks as null', async () => {
    fetchMock.mockResolvedValue(jsonResponse(result))
    const answers = { q01: 2, q02: false, q03: 0.161, q04: 'Because of the base rate.', q05: null }
    await expect(studyApi.submitQuiz('lec-1', 'quiz-1', { answers })).resolves.toEqual(result)
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/quizzes\/quiz-1\/submit$/)
    expect(request.method).toBe('POST')
    expect(request.body).toEqual({ answers })
  })

  it('sends self-grades with PATCH to the same submit address', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ...result, self_grade_required: false }))
    const body = { self_grades: { q04: true }, attempt_id: 'attempt-1' }
    await expect(studyApi.selfGradeQuiz('lec-1', 'quiz-1', body)).resolves.toMatchObject({ self_grade_required: false })
    const request = lastRequest()
    expect(request.path).toMatch(/\/lectures\/lec-1\/quizzes\/quiz-1\/submit$/)
    expect(request.method).toBe('PATCH')
    expect(request.body).toEqual(body)
  })

  it('escapes ids so they cannot change the path', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ quizzes: [] }))
    await studyApi.getQuiz('a/b', '../c d')
    const [url] = fetchMock.mock.calls[0]!
    expect(String(url)).toMatch(/\/lectures\/a%2Fb\/quizzes\/\.\.%2Fc%20d$/)
  })

  it('treats 409 "not ready" and 404 as errors with the server message', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ error: { code: 'quiz_not_ready', message: 'This quiz is not ready yet.' } }, 409))
    await expect(studyApi.submitQuiz('lec-1', 'quiz-1', { answers: {} })).rejects.toMatchObject({
      status: 409,
      code: 'quiz_not_ready',
    })
    fetchMock.mockResolvedValue(jsonResponse({ error: { code: 'not_found', message: 'Lecture not found.' } }, 404))
    await expect(studyApi.getFlashcards('someone-elses')).rejects.toMatchObject({ status: 404, code: 'not_found' })
  })
})
