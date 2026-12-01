import { useQueryClient } from '@tanstack/react-query'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { api } from '@/api/client'
import { SESSION_EXPIRED_MESSAGE, setAuthBridge } from '@/api/http'
import type { AuthUser } from '@/api/types'
import {
  clearSession,
  isExpired,
  loadSession,
  saveSession,
  SESSION_STORAGE_KEY,
  sessionFromLogin,
  type Session,
} from './session'

type AuthContextValue = {
  /** The signed-in user, or null when signed out. */
  user: AuthUser | null
  /** A message for the sign-in page, such as "Your session expired". */
  notice: string | null
  clearNotice: () => void
  /** Rejects with an ApiError (401 wrong details, 429 locked) when sign-in fails. */
  signIn: (email: string, password: string) => Promise<void>
  signOut: () => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

/*
 * The HTTP layer asks for the token on every request. Reading it straight from
 * the session store (not from React state) means it is correct from the very
 * first request, and that a token past its `expires_at` is never sent.
 */
let handleUnauthorized: (() => void) | null = null
setAuthBridge({
  getToken: () => loadSession()?.token ?? null,
  onUnauthorized: () => handleUnauthorized?.(),
})

const MAX_TIMEOUT_MS = 2 ** 31 - 1

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [session, setSession] = useState<Session | null>(() => loadSession())
  const [notice, setNotice] = useState<string | null>(null)
  const initialSession = useRef(session)

  /** Forgets the session and every piece of cached data that belonged to it. */
  const endSession = useCallback(
    (message: string | null) => {
      clearSession()
      setSession(null)
      setNotice(message)
      queryClient.clear()
    },
    [queryClient],
  )

  // Any 401 from the API lands here: sign out and explain why on the sign-in page.
  useLayoutEffect(() => {
    handleUnauthorized = () => endSession(SESSION_EXPIRED_MESSAGE)
    return () => {
      handleUnauthorized = null
    }
  }, [endSession])

  // On start-up, check a remembered session with the server (GET /auth/me).
  // A 401 is handled by the bridge above. Network errors are ignored here:
  // the pages show their own "can't reach the server" messages.
  useEffect(() => {
    const remembered = initialSession.current
    if (!remembered) return
    const controller = new AbortController()
    api
      .me(controller.signal)
      .then((user) => {
        if (user.user_id !== remembered.user.user_id || user.email !== remembered.user.email) {
          const next = { ...remembered, user }
          saveSession(next)
          setSession(next)
        }
      })
      .catch(() => undefined)
    return () => controller.abort()
  }, [])

  // Sign out the moment the token reaches its expiry time.
  useEffect(() => {
    if (!session) return
    const msLeft = new Date(session.expiresAt).getTime() - Date.now()
    const timer = window.setTimeout(
      () => {
        if (isExpired(session)) endSession(SESSION_EXPIRED_MESSAGE)
      },
      Math.min(Math.max(msLeft, 0), MAX_TIMEOUT_MS),
    )
    return () => window.clearTimeout(timer)
  }, [session, endSession])

  // Keep browser tabs in step: signing in or out in one tab applies to all.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== null && event.key !== SESSION_STORAGE_KEY) return
      const latest = loadSession()
      setSession((current) => {
        if (current?.token === latest?.token) return current
        queryClient.clear()
        return latest
      })
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [queryClient])

  const signIn = useCallback(
    async (email: string, password: string) => {
      const response = await api.login({ email: email.trim(), password })
      if (!response?.token || !response.user?.email || !response.expires_at) {
        throw new Error('The server sent a sign-in reply we could not read. Please try again.')
      }
      const next = sessionFromLogin(response)
      queryClient.clear()
      saveSession(next)
      setSession(next)
      setNotice(null)
    },
    [queryClient],
  )

  const signOut = useCallback(() => endSession(null), [endSession])
  const clearNotice = useCallback(() => setNotice(null), [])

  const value = useMemo<AuthContextValue>(
    () => ({ user: session?.user ?? null, notice, clearNotice, signIn, signOut }),
    [session, notice, clearNotice, signIn, signOut],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>')
  return value
}
