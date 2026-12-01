import type { AuthUser, LoginResponse } from '@/api/types'

/**
 * The signed-in session: the login token, who it belongs to and when it ends.
 * Kept in localStorage so a page refresh keeps you signed in. If the browser
 * blocks storage (private mode, strict settings) it lives in memory instead,
 * which simply means signing in again after a refresh.
 */
export type Session = {
  token: string
  user: AuthUser
  /** ISO-8601 UTC time after which the token must not be used. */
  expiresAt: string
}

export const SESSION_STORAGE_KEY = 'studypartner.session'

let memorySession: Session | null = null
/** Becomes false the first time the browser refuses to read or write storage. */
let storageUsable = true

function isSession(value: unknown): value is Session {
  if (!value || typeof value !== 'object') return false
  const v = value as Record<string, unknown>
  const user = v.user as Record<string, unknown> | null | undefined
  return (
    typeof v.token === 'string' &&
    v.token.length > 0 &&
    typeof v.expiresAt === 'string' &&
    !!user &&
    typeof user === 'object' &&
    typeof user.user_id === 'string' &&
    typeof user.email === 'string'
  )
}

function parseSession(raw: string | null): Session | null {
  if (!raw) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    return isSession(parsed) ? parsed : null
  } catch {
    return null
  }
}

/** True once the session's end time has passed (or cannot be read). */
export function isExpired(session: Session, now: number = Date.now()): boolean {
  const end = new Date(session.expiresAt).getTime()
  return Number.isNaN(end) || now >= end
}

export function sessionFromLogin(response: LoginResponse): Session {
  return { token: response.token, user: response.user, expiresAt: response.expires_at }
}

export function saveSession(session: Session): void {
  memorySession = session
  try {
    localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session))
    storageUsable = true
  } catch {
    // Storage unavailable: the in-memory copy still works until the tab closes.
    storageUsable = false
  }
}

export function clearSession(): void {
  memorySession = null
  try {
    localStorage.removeItem(SESSION_STORAGE_KEY)
  } catch {
    // Nothing to clear.
  }
}

/** Returns the saved session, or null if there is none or it has expired. */
export function loadSession(now: number = Date.now()): Session | null {
  let session = memorySession
  if (storageUsable) {
    try {
      // When storage works it is the source of truth, so signing out in one
      // browser tab is also seen by the others.
      session = parseSession(localStorage.getItem(SESSION_STORAGE_KEY))
    } catch {
      storageUsable = false
    }
  }
  if (session && isExpired(session, now)) {
    clearSession()
    return null
  }
  memorySession = session
  return session
}
