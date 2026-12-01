import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearSession, isExpired, loadSession, saveSession, sessionFromLogin } from '@/auth/session'
import { api } from './client'
import { ApiError } from './errors'
import { SESSION_EXPIRED_MESSAGE, setAuthBridge } from './http'
import { buildUploadForm, validatePdfFile } from './upload'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('HTTP layer', () => {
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

  it('sends the bearer token on API calls', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ courses: [] }))
    await expect(api.listCourses()).resolves.toEqual([])
    const [url, init] = fetchMock.mock.calls[0]!
    expect(String(url)).toMatch(/\/courses$/)
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer token-123')
  })

  it('renames a lecture with PATCH /lectures/{id} and returns the updated lecture', async () => {
    const saved = { lecture_id: 'lec 1', course_id: 'c1', title: 'CH 2: Bayes', status: 'queued', queue_position: 3 }
    fetchMock.mockResolvedValue(jsonResponse(saved))
    await expect(api.renameLecture('lec 1', 'CH 2: Bayes')).resolves.toEqual(saved)
    const [url, init] = fetchMock.mock.calls[0]!
    expect(String(url)).toMatch(/\/lectures\/lec%201$/)
    expect(init?.method).toBe('PATCH')
    expect(JSON.parse(String(init?.body))).toEqual({ title: 'CH 2: Bayes' })
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer token-123')

    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'validation_error', message: "'title' is required." } }, 400),
    )
    await expect(api.renameLecture('lec 1', '  ')).rejects.toMatchObject({
      status: 400,
      code: 'validation_error',
      message: "'title' is required.",
    })
    fetchMock.mockResolvedValue(jsonResponse({ error: { code: 'not_found', message: 'Lecture not found.' } }, 404))
    await expect(api.renameLecture('someone-elses', 'Mine')).rejects.toMatchObject({ status: 404 })
  })

  it('logs in without a token and sends the credentials as JSON', async () => {
    const reply = { token: 't', user: { user_id: 'u', email: 'a@b.c' }, expires_at: '2099-01-01T00:00:00Z' }
    fetchMock.mockResolvedValue(jsonResponse(reply))
    await expect(api.login({ email: 'a@b.c', password: 'pw' })).resolves.toEqual(reply)
    const [url, init] = fetchMock.mock.calls[0]!
    expect(String(url)).toMatch(/\/auth\/login$/)
    expect(init?.method).toBe('POST')
    expect(new Headers(init?.headers).has('Authorization')).toBe(false)
    expect(JSON.parse(String(init?.body))).toEqual({ email: 'a@b.c', password: 'pw' })
  })

  it('reports wrong credentials without ending a session', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'invalid_credentials', message: 'Wrong email or password.' } }, 401),
    )
    await expect(api.login({ email: 'a@b.c', password: 'nope' })).rejects.toMatchObject({
      status: 401,
      code: 'invalid_credentials',
    })
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('passes on the lockout error from login', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ error: { code: 'locked', message: 'Try again in 15 minutes.' } }, 429))
    await expect(api.login({ email: 'a@b.c', password: 'x' })).rejects.toMatchObject({
      status: 429,
      code: 'locked',
      message: 'Try again in 15 minutes.',
    })
  })

  it('ends the session on any 401 from a protected route', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ error: { code: 'unauthorized', message: 'Token expired' } }, 401))
    await expect(api.listCourses()).rejects.toMatchObject({ status: 401, message: SESSION_EXPIRED_MESSAGE })
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('does not call the server at all without a token', async () => {
    setAuthBridge({ getToken: () => null, onUnauthorized })
    await expect(api.listCourses()).rejects.toBeInstanceOf(ApiError)
    expect(fetchMock).not.toHaveBeenCalled()
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('reads the error shape from docs/API.md', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'lecture_limit_reached', message: 'Limit of 20 lectures reached.' } }, 429),
    )
    await expect(
      api.requestUpload({ course_id: 'c', title: 't', filename: 'a.pdf', file_size: 10 }),
    ).rejects.toMatchObject({ status: 429, code: 'lecture_limit_reached', message: 'Limit of 20 lectures reached.' })
  })

  it('falls back to a friendly message for non-JSON errors', async () => {
    fetchMock.mockResolvedValue(new Response('<html>Bad Gateway</html>', { status: 502 }))
    await expect(api.listCourses()).rejects.toMatchObject({ status: 502, code: 'http_502' })
  })

  it('turns a network failure into a readable error', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(api.listCourses()).rejects.toMatchObject({ status: 0, code: 'network_error' })
  })

  it('returns undefined for 204 responses', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))
    await expect(api.deleteLecture('abc')).resolves.toBeUndefined()
    expect(fetchMock.mock.calls[0]![1]?.method).toBe('DELETE')
  })
})

describe('upload helpers', () => {
  it('accepts a normal PDF', () => {
    expect(validatePdfFile({ name: 'lecture.pdf', size: 1024, type: 'application/pdf' })).toBeNull()
    expect(validatePdfFile({ name: 'LECTURE.PDF', size: 1024, type: '' })).toBeNull()
  })

  it('rejects other file types, empty files and files over 25 MB', () => {
    expect(validatePdfFile({ name: 'slides.pptx', size: 1024, type: '' })).toMatch(/Only PDF/)
    expect(validatePdfFile({ name: 'fake.pdf', size: 1024, type: 'image/png' })).toMatch(/Only PDF/)
    expect(validatePdfFile({ name: 'empty.pdf', size: 0, type: 'application/pdf' })).toMatch(/empty/)
    expect(validatePdfFile({ name: 'big.pdf', size: 25 * 1024 * 1024 + 1, type: 'application/pdf' })).toMatch(/limit/)
    expect(validatePdfFile({ name: 'ok.pdf', size: 25 * 1024 * 1024, type: 'application/pdf' })).toBeNull()
  })

  it('puts every presigned field first and the file last', () => {
    const fields = { key: 'users/u/lectures/l/original.pdf', 'Content-Type': 'application/pdf', policy: 'p' }
    const form = buildUploadForm(fields, new Blob(['%PDF-1.4'], { type: 'application/pdf' }))
    const names = [...form.keys()]
    expect(names).toEqual(['key', 'Content-Type', 'policy', 'file'])
    expect(form.get('key')).toBe(fields.key)
  })
})

describe('session storage', () => {
  // Node has no localStorage, which is exactly the "storage is blocked" case:
  // the session must still work from memory.
  afterEach(() => clearSession())

  const login = {
    token: 'abc',
    user: { user_id: 'u1', email: 'student@example.edu' },
    expires_at: '2099-01-01T00:00:00Z',
  }

  it('remembers a session in memory when storage is unavailable', () => {
    expect(loadSession()).toBeNull()
    saveSession(sessionFromLogin(login))
    expect(loadSession()).toEqual({ token: 'abc', user: login.user, expiresAt: login.expires_at })
    clearSession()
    expect(loadSession()).toBeNull()
  })

  it('treats the session as gone once expires_at has passed', () => {
    const session = sessionFromLogin({ ...login, expires_at: '2026-01-01T12:00:00Z' })
    expect(isExpired(session, Date.parse('2026-01-01T11:59:59Z'))).toBe(false)
    expect(isExpired(session, Date.parse('2026-01-01T12:00:00Z'))).toBe(true)
    expect(isExpired({ ...session, expiresAt: 'not a date' })).toBe(true)

    saveSession(session)
    expect(loadSession(Date.parse('2026-01-01T11:00:00Z'))).not.toBeNull()
    expect(loadSession(Date.parse('2026-01-01T13:00:00Z'))).toBeNull()
    // ...and it stays gone afterwards.
    expect(loadSession(Date.parse('2026-01-01T11:00:00Z'))).toBeNull()
  })
})
