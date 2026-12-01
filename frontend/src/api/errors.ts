/** An error returned by the backend, or a network failure (status 0). */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

const FALLBACK_BY_STATUS: Record<number, string> = {
  0: "Can't reach the server. Check your internet connection and try again.",
  400: 'That request was not valid. Please check what you entered.',
  401: 'Your session has expired. Please sign in again.',
  403: "You don't have access to that.",
  404: "We couldn't find that. It may have been deleted.",
  409: 'That conflicts with something that already exists.',
  413: 'That file is too large. The limit is 25 MB.',
  429: "You've reached a usage limit. Please try again later.",
  500: 'The server had a problem. Please try again in a moment.',
}

export function fallbackMessage(status: number): string {
  return (
    FALLBACK_BY_STATUS[status] ??
    (status >= 500 ? FALLBACK_BY_STATUS[500]! : 'Something went wrong. Please try again.')
  )
}

/**
 * Turns an error response into an ApiError. Understands the contract's
 * `{"error": {"code", "message"}}` shape and falls back to a friendly message
 * for anything else (for example API Gateway's own `{"message": "Unauthorized"}`).
 */
export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  let code = `http_${response.status}`
  let message = fallbackMessage(response.status)
  try {
    const body: unknown = await response.json()
    if (body && typeof body === 'object' && 'error' in body) {
      const error = (body as { error: unknown }).error
      if (error && typeof error === 'object') {
        const { code: c, message: m } = error as { code?: unknown; message?: unknown }
        if (typeof c === 'string' && c) code = c
        if (typeof m === 'string' && m) message = m
      }
    }
  } catch {
    // Not JSON: keep the fallback message.
  }
  return new ApiError(response.status, code, message)
}

/** A message that is safe and useful to show to a student. */
export function errorMessage(error: unknown, fallback = 'Something went wrong. Please try again.'): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error && error.message) return error.message
  return fallback
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}
