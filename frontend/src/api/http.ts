import { apiUrlFor } from '@/config'
import { ApiError, apiErrorFromResponse, fallbackMessage } from './errors'

export const SESSION_EXPIRED_MESSAGE = 'Your session expired, please sign in again.'

/**
 * How the HTTP layer gets the signed-in user's token. The auth provider
 * registers this once at start-up (see auth/AuthContext.tsx).
 */
export type AuthBridge = {
  /** The current login token, or null when signed out or expired. */
  getToken: () => string | null
  /** Called when the server (or the clock) says the token is no longer valid. */
  onUnauthorized: () => void
}

let authBridge: AuthBridge | null = null

export function setAuthBridge(bridge: AuthBridge | null): void {
  authBridge = bridge
}

type RequestOptions = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  signal?: AbortSignal
  accept?: string
  /** Set to false only for POST /auth/login, which is called before there is a token. */
  auth?: boolean
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** Sends the request to the real API, or to the in-memory sample API in mock mode. */
async function send(url: string, init: RequestInit): Promise<Response> {
  try {
    if (__USE_MOCK_API__) {
      const { mockFetch } = await import('@/mocks/server')
      return await mockFetch(url, init)
    }
    return await fetch(url, init)
  } catch (error) {
    if (isAbort(error)) throw error
    throw new ApiError(0, 'network_error', fallbackMessage(0))
  }
}

function sessionExpired(): ApiError {
  authBridge?.onUnauthorized()
  return new ApiError(401, 'unauthorized', SESSION_EXPIRED_MESSAGE)
}

async function request(path: string, options: RequestOptions): Promise<Response> {
  const needsAuth = options.auth !== false
  const headers: Record<string, string> = { Accept: options.accept ?? 'application/json' }

  if (needsAuth) {
    const token = authBridge?.getToken() ?? null
    if (!token) throw sessionExpired()
    headers.Authorization = `Bearer ${token}`
  }

  let body: string | undefined
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }

  const response = await send(apiUrlFor(path), {
    method: options.method ?? 'GET',
    headers,
    body,
    signal: options.signal,
  })

  // docs/API.md: a missing, invalid or expired token gets 401. Clear the
  // session and send the user back to sign-in. (A 401 from the login call
  // itself just means "wrong email or password" and is handled by the form.)
  if (response.status === 401 && needsAuth) throw sessionExpired()
  if (!response.ok) throw await apiErrorFromResponse(response)
  return response
}

/** Calls the API and returns the parsed JSON body (or `undefined` for 204). */
export async function apiJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await request(path, options)
  if (response.status === 204) return undefined as T
  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError(response.status, 'invalid_response', 'The server sent a reply we could not read.')
  }
}

/** Calls the API and returns the body as text (used for the CSV export). */
export async function apiText(path: string, options: RequestOptions = {}): Promise<string> {
  const response = await request(path, options)
  return response.text()
}
