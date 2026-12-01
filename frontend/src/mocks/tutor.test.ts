/**
 * The demo-mode tutor: POST /chat must have the same shape and error codes as
 * the real backend (docs/API.md), and its sample answers must cite real sample slides.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import type { ChatResponse, LoginResponse, TutorDailyMetrics, UploadResponse } from '@/api/types'
import { buildUploadForm } from '@/api/upload'
import { MOCK_API_URL } from '@/config'
import { slideLink, uniqueCitations } from '@/lib/tutor'
import { SAMPLE_COURSE_ID, SAMPLE_FAILED_LECTURE_ID, SAMPLE_LECTURE_ID, sampleLecture, sampleSlides } from './sampleData'
import { MOCK_PER_SLIDE_MS, MOCK_QUEUE_MS, MOCK_STUDY_GUIDE_MS, mockFetch, mockSettings, mockUpload, resetMockServer } from './server'
import { MOCK_TUTOR_DAILY_LIMIT, resetMockTutor } from './tutor'

let now = Date.parse('2026-03-01T10:00:00Z')
let token = ''

async function call(method: string, path: string, body?: unknown, auth = true): Promise<Response> {
  const headers: Record<string, string> = {}
  if (auth) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  return mockFetch(`${MOCK_API_URL}${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
}

const lectureScope = { type: 'lecture', lecture_id: SAMPLE_LECTURE_ID } as const
const courseScope = { type: 'course', course_id: SAMPLE_COURSE_ID } as const

async function ask(question: string, scope: unknown = lectureScope, history?: unknown): Promise<ChatResponse> {
  const response = await call('POST', '/chat', { question, scope, history })
  expect(response.status).toBe(200)
  return (await response.json()) as ChatResponse
}

async function errorCode(response: Response): Promise<string> {
  return ((await response.json()) as { error: { code: string } }).error.code
}

beforeEach(async () => {
  now = Date.parse('2026-03-01T10:00:00Z')
  mockSettings.latencyMs = 0
  mockSettings.now = () => now
  mockSettings.readPdfPages = async () => ['Intro to queues', 'Arrival rate and service rate', 'Waiting time']
  resetMockServer()
  resetMockTutor()
  const login = await call('POST', '/auth/login', { email: 'student@example.edu', password: 'x' }, false)
  token = ((await login.json()) as LoginResponse).token
})

describe('POST /chat in demo mode', () => {
  it('answers with the shape from docs/API.md and cites sample slides', async () => {
    const reply = await ask("What is Bayes' theorem?")
    expect(Object.keys(reply).sort()).toEqual(['answer', 'citations', 'remaining_today', 'supported', 'usage'])
    expect(reply.supported).toBe(true)
    expect(reply.citations).toEqual([{ lecture_id: SAMPLE_LECTURE_ID, lecture_title: sampleLecture.title, slide_number: 2 }])
    expect(reply.answer).toContain('[Slide 2]')
    expect(reply.answer).toContain('$$') // maths for the Markdown renderer
    expect(reply.remaining_today).toBe(MOCK_TUTOR_DAILY_LIMIT - 1)
    expect(Object.keys(reply.usage).sort()).toEqual([
      'embedding_tokens', 'estimated_cost_usd', 'image_attached', 'inference_ms', 'input_tokens',
      'output_tokens', 'retrieval_mode', 'retrieval_ms', 'retrieved_slides',
    ])
    expect(reply.usage.retrieval_mode).toBe('keyword')
  })

  it('only ever cites slides that exist, and every citation links to the viewer', async () => {
    const questions = [
      'Explain slide 1 in simpler terms.',
      'Explain slide 3 in simpler terms.',
      'What should I focus on when studying this lecture?',
      'Give me another example of the main concept.',
      'What is the difference between the key definitions?',
      'Walk me through this equation.',
      'Why do so many healthy patients test positive?',
      'What does "given" mean in conditional probability?',
    ]
    const numbers = new Set(sampleSlides.map((slide) => slide.slide_number))
    for (const question of questions) {
      const reply = await ask(question)
      expect(reply.supported, question).toBe(true)
      expect(reply.citations.length, question).toBeGreaterThan(0)
      expect(uniqueCitations(reply.citations)).toEqual(reply.citations)
      for (const citation of reply.citations) {
        expect(numbers.has(citation.slide_number), question).toBe(true)
        expect(reply.answer, question).toContain(`[Slide ${citation.slide_number}]`)
        expect(slideLink(citation.lecture_id, citation.slide_number)).toBe(
          `/lectures/${SAMPLE_LECTURE_ID}?slide=${citation.slide_number}`,
        )
      }
      // Nothing is cited in the text that is not in the list.
      for (const match of reply.answer.matchAll(/\[Slide (\d+)\]/g)) {
        expect(reply.citations.map((c) => c.slide_number), question).toContain(Number(match[1]))
      }
    }
  })

  it('answers about the slide that was named', async () => {
    expect((await ask('Explain slide 3 in simpler terms.')).citations.map((c) => c.slide_number)).toEqual([3])
    expect((await ask('Explain slides 1-2')).citations.map((c) => c.slide_number)).toEqual([1, 2])
    expect((await ask('What is on slide 40?')).supported).toBe(false) // there is no slide 40
  })

  it('labels material it made up itself', async () => {
    const reply = await ask('Give me another example of the main concept.')
    expect(reply.answer).toContain('**Not from your lecture materials:**')
    expect(reply.supported).toBe(true) // the concept itself is on slide 3
    expect(reply.citations.map((c) => c.slide_number)).toEqual([3])
  })

  it('says so when the slides do not cover the question', async () => {
    const reply = await ask('What is the capital of France?')
    expect(reply.supported).toBe(false)
    expect(reply.citations).toEqual([])
    expect(reply.answer).toMatch(/don't cover this/)
    expect(reply.answer).toContain('**Not from your lecture materials:**')
    expect(reply.remaining_today).toBe(MOCK_TUTOR_DAILY_LIMIT - 1) // it still counts
  })

  it('uses the previous answer’s slides for a follow-up', async () => {
    const reply = await ask('Can you say that again?', lectureScope, [
      { role: 'user', content: 'Explain slide 1' },
      { role: 'assistant', content: '... [Slide 1]', citations: [{ lecture_id: SAMPLE_LECTURE_ID, slide_number: 1 }] },
    ])
    expect(reply.supported).toBe(true)
    expect(reply.citations.map((c) => c.slide_number)).toEqual([1])
  })

  it('searches the whole course and skips lectures that are not ready', async () => {
    const reply = await ask('What should I focus on when studying this course?', courseScope)
    expect(reply.citations.map((c) => c.slide_number)).toEqual([1, 2, 3])
    expect(reply.citations.every((c) => c.lecture_id === SAMPLE_LECTURE_ID && c.lecture_title === sampleLecture.title)).toBe(true)
  })

  it('gives a clearly marked sample reply for a PDF uploaded in demo mode', async () => {
    const started = (await (
      await call('POST', '/lectures/upload', { course_id: SAMPLE_COURSE_ID, title: 'Queues', filename: 'queues.pdf', file_size: 13 })
    ).json()) as UploadResponse
    const lectureId = started.lecture.lecture_id
    const scope = { type: 'lecture', lecture_id: lectureId }
    await mockUpload(started.upload.url, buildUploadForm(started.upload.fields, new File(['%PDF-1.4'], 'queues.pdf', { type: 'application/pdf' })))

    const tooEarly = await call('POST', '/chat', { question: 'What is the arrival rate?', scope })
    expect(tooEarly.status).toBe(409)
    expect(await errorCode(tooEarly)).toBe('lecture_not_ready')

    now += MOCK_QUEUE_MS + 3 * MOCK_PER_SLIDE_MS + MOCK_STUDY_GUIDE_MS + 1
    const reply = await ask('What is the arrival rate?', scope)
    expect(reply.answer).toMatch(/Sample answer \(demo mode\)/)
    expect(reply.citations).toEqual([{ lecture_id: lectureId, lecture_title: 'Queues', slide_number: 2 }])

    // With two finished lectures, a whole-course answer names the lecture in its citations.
    const course = await ask("What is Bayes' theorem?", courseScope)
    expect(course.answer).toContain(`[${sampleLecture.title} · Slide 2]`)
  })

  it('rejects bad requests and unknown or unfinished lectures like the real API', async () => {
    const cases: [unknown, number, string][] = [
      [{ question: '', scope: lectureScope }, 400, 'validation_error'],
      [{ question: 'x'.repeat(1001), scope: lectureScope }, 400, 'validation_error'],
      [{ question: 'hi' }, 400, 'validation_error'],
      [{ question: 'hi', scope: { type: 'planet' } }, 400, 'validation_error'],
      [{ question: 'hi', scope: lectureScope, history: 'earlier' }, 400, 'validation_error'],
      [{ question: 'hi', scope: { type: 'lecture', lecture_id: 'nope' } }, 404, 'not_found'],
      [{ question: 'hi', scope: { type: 'course', course_id: 'nope' } }, 404, 'not_found'],
      [{ question: 'hi', scope: { type: 'lecture', lecture_id: SAMPLE_FAILED_LECTURE_ID } }, 409, 'lecture_not_ready'],
    ]
    for (const [body, status, code] of cases) {
      const response = await call('POST', '/chat', body)
      expect(response.status, JSON.stringify(body).slice(0, 60)).toBe(status)
      expect(await errorCode(response)).toBe(code)
    }
    expect((await call('POST', '/chat', { question: 'hi', scope: lectureScope }, false)).status).toBe(401)
    expect((await call('GET', '/chat')).status).toBe(404)
    // None of those used up a question.
    expect((await ask('Explain slide 1')).remaining_today).toBe(MOCK_TUTOR_DAILY_LIMIT - 1)
  })

  it('stops at the daily limit and starts again the next UTC day', async () => {
    for (let i = 1; i <= MOCK_TUTOR_DAILY_LIMIT; i++) {
      expect((await ask('Explain slide 2')).remaining_today).toBe(MOCK_TUTOR_DAILY_LIMIT - i)
    }
    const blocked = await call('POST', '/chat', { question: 'Explain slide 2', scope: lectureScope })
    expect(blocked.status).toBe(429)
    expect(await errorCode(blocked)).toBe('tutor_limit_reached')

    now += 24 * 60 * 60 * 1000
    expect((await ask('Explain slide 2')).remaining_today).toBe(MOCK_TUTOR_DAILY_LIMIT - 1)
  })

  it('adds the day’s tutor totals to GET /metrics', async () => {
    const before = (await (await call('GET', '/metrics')).json()) as { lectures: unknown[]; tutor: TutorDailyMetrics[] }
    expect(before.tutor).toEqual([])
    expect(before.lectures.length).toBeGreaterThan(0)

    await ask('Explain slide 2')
    await ask('What is the capital of France?')
    const { tutor } = (await (await call('GET', '/metrics')).json()) as { tutor: TutorDailyMetrics[] }
    expect(tutor).toHaveLength(1)
    expect(tutor[0]).toMatchObject({ day: '2026-03-01', questions: 2, unsupported: 1, keyword: 2, semantic: 0 })
  })
})
