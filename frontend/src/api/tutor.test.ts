import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { tutorErrorKind } from '@/lib/tutor'
import { api } from './client'
import { SESSION_EXPIRED_MESSAGE, setAuthBridge } from './http'
import type { ChatRequestBody, ChatResponse } from './types'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const LECTURE = '00000000-0000-4000-8000-0000000000a1'

const reply: ChatResponse = {
  answer: 'Bayes turns a conditional probability around [Slide 2].',
  citations: [{ lecture_id: LECTURE, lecture_title: 'Bayes', slide_number: 2 }],
  supported: true,
  usage: {
    input_tokens: 2100,
    output_tokens: 180,
    embedding_tokens: 9,
    retrieval_ms: 140,
    inference_ms: 2300,
    estimated_cost_usd: 0.00017,
    retrieval_mode: 'semantic',
    retrieved_slides: 4,
    image_attached: false,
  },
  remaining_today: 29,
}

describe('api.askTutor (POST /chat)', () => {
  const fetchMock = vi.fn<typeof fetch>()
  const onUnauthorized = vi.fn()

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

  it('posts the question, scope and history as JSON with the bearer token', async () => {
    fetchMock.mockResolvedValue(jsonResponse(reply))
    const body: ChatRequestBody = {
      question: 'What is on slide 2?',
      scope: { type: 'lecture', lecture_id: LECTURE },
      history: [
        { role: 'user', content: 'Hi' },
        { role: 'assistant', content: 'Hello [Slide 1].', citations: [{ lecture_id: LECTURE, slide_number: 1 }] },
      ],
    }
    await expect(api.askTutor(body)).resolves.toEqual(reply)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]!
    expect(String(url)).toMatch(/\/chat$/)
    expect(init?.method).toBe('POST')
    const headers = new Headers(init?.headers)
    expect(headers.get('Authorization')).toBe('Bearer token-123')
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(JSON.parse(String(init?.body))).toEqual(body)
  })

  it('sends a whole-course scope and passes the abort signal on', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ...reply, supported: false, citations: [] }))
    const controller = new AbortController()
    const result = await api.askTutor(
      { question: 'What is this course about?', scope: { type: 'course', course_id: 'course-1' } },
      controller.signal,
    )
    expect(result.supported).toBe(false)
    const init = fetchMock.mock.calls[0]![1]
    expect(JSON.parse(String(init?.body))).toEqual({
      question: 'What is this course about?',
      scope: { type: 'course', course_id: 'course-1' },
    })
    expect(init?.signal).toBe(controller.signal)
  })

  it('reports the daily limit with the server’s message', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'tutor_limit_reached', message: 'You have used all 30 tutor questions for today.' } }, 429),
    )
    const failure = await api.askTutor({ question: 'q', scope: { type: 'lecture', lecture_id: LECTURE } }).catch((e: unknown) => e)
    expect(failure).toMatchObject({ status: 429, code: 'tutor_limit_reached', message: 'You have used all 30 tutor questions for today.' })
    expect(tutorErrorKind(failure)).toBe('limit')
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('tells a network failure, a paused budget and a busy server apart', async () => {
    const ask = () => api.askTutor({ question: 'q', scope: { type: 'lecture', lecture_id: LECTURE } }).catch((e: unknown) => e)

    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    expect(tutorErrorKind(await ask())).toBe('network')

    fetchMock.mockResolvedValueOnce(jsonResponse({ error: { code: 'ai_budget_reached', message: 'Paused.' } }, 429))
    expect(tutorErrorKind(await ask())).toBe('budget')

    fetchMock.mockResolvedValueOnce(jsonResponse({ error: { code: 'try_again', message: 'Busy.' } }, 503))
    const busy = await ask()
    expect(busy).toMatchObject({ status: 503, code: 'try_again', message: 'Busy.' })
    expect(tutorErrorKind(busy)).toBe('other')

    fetchMock.mockResolvedValueOnce(jsonResponse({ error: { code: 'not_found', message: 'Lecture not found.' } }, 404))
    expect(await ask()).toMatchObject({ status: 404, code: 'not_found' })
  })

  it('signs the user out when the token has expired', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ error: { code: 'unauthorized', message: 'Token expired' } }, 401))
    await expect(api.askTutor({ question: 'q', scope: { type: 'lecture', lecture_id: LECTURE } })).rejects.toMatchObject({
      status: 401,
      message: SESSION_EXPIRED_MESSAGE,
    })
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })
})
