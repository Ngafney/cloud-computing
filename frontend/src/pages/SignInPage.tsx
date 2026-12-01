import { useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { ApiError, errorMessage } from '@/api/errors'
import { useAuth } from '@/auth/AuthContext'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { Wordmark } from '@/components/layout/Wordmark'
import { Button } from '@/components/ui/button'
import { Field, Input } from '@/components/ui/form'
import { Callout, Card } from '@/components/ui/primitives'
import { USE_MOCK_API } from '@/config'
import { useDocumentTitle } from '@/lib/hooks'

function signInError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'invalid_credentials' || error.status === 401) {
      return 'That email and password don’t match. Check them and try again.'
    }
    if (error.code === 'locked' || error.status === 429) {
      return (
        error.message || 'Too many failed attempts. This account is locked for a few minutes. Try again later.'
      )
    }
  }
  return errorMessage(error, 'Sign-in failed. Please try again.')
}

export default function SignInPage() {
  useDocumentTitle('Sign in')
  const { user, notice, signIn } = useAuth()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (user) {
    const from = (location.state as { from?: string } | null)?.from
    return <Navigate to={from && from !== '/signin' ? from : '/'} replace />
  }

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault()
    if (!email.trim() || !password) {
      setError('Enter your email and password.')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await signIn(email, password)
    } catch (caught) {
      setError(signInError(caught))
      setSubmitting(false)
    }
  }

  return (
    <div className="flex min-h-viewport flex-col bg-subtle">
      <div className="flex justify-end p-3">
        <ThemeToggle />
      </div>
      <main className="flex flex-1 items-start justify-center px-4 pb-10 pt-[4vh]">
        <div className="w-full max-w-sm">
          <div className="flex justify-center">
            <Wordmark />
          </div>
          <Card className="mt-6 p-6 shadow-sm">
            <h1 className="text-lg font-semibold tracking-tight text-foreground">Sign in</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Turn your lecture slides into clear explanations and study guides.
            </p>

            {notice && !error && (
              <Callout tone="warning" className="mt-4">
                {notice}
              </Callout>
            )}
            {USE_MOCK_API && (
              <Callout tone="info" className="mt-4" title="Demo mode">
                Any email and password will sign you in. You’ll see sample data only.
              </Callout>
            )}

            <form onSubmit={onSubmit} noValidate className="mt-5 space-y-4">
              <Field label="Email">
                {(ids) => (
                  <Input
                    {...ids}
                    type="email"
                    name="email"
                    autoComplete="username"
                    inputMode="email"
                    autoCapitalize="none"
                    spellCheck={false}
                    autoFocus
                    required
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                  />
                )}
              </Field>
              <Field label="Password">
                {(ids) => (
                  <Input
                    {...ids}
                    type="password"
                    name="password"
                    autoComplete="current-password"
                    required
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                  />
                )}
              </Field>

              {error && (
                <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">
                  {error}
                </p>
              )}

              <Button type="submit" loading={submitting} className="w-full">
                Sign in
              </Button>
            </form>
          </Card>
          <p className="mt-5 text-center text-[13px] text-muted-foreground">
            Accounts are created by the project owner. Ask them for access.
          </p>
        </div>
      </main>
    </div>
  )
}
