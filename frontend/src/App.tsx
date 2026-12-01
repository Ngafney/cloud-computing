import { QueryClientProvider } from '@tanstack/react-query'
import { lazy, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useParams, useSearchParams } from 'react-router-dom'
import { createQueryClient } from '@/api/queries'
import { AuthProvider } from '@/auth/AuthContext'
import { RequireAuth } from '@/auth/RequireAuth'
import { ErrorBoundary } from '@/components/ErrorBoundary'
import { AppShell } from '@/components/layout/AppShell'
import { ToastProvider } from '@/components/ui/toast'
import { missingConfig } from '@/config'
import { UploadsProvider } from '@/features/uploads'
import { legacyCourseRedirect } from '@/lib/routes'
import { ThemeProvider } from '@/lib/theme'
import ConfigErrorPage from '@/pages/ConfigErrorPage'
import CoursePage from '@/pages/CoursePage'
import CoursesPage from '@/pages/CoursesPage'
import HomePage from '@/pages/HomePage'
import LecturePage from '@/pages/LecturePage'
import NotFoundPage from '@/pages/NotFoundPage'
import SettingsPage from '@/pages/SettingsPage'
import SignInPage from '@/pages/SignInPage'

// Loaded on demand: the chat brings the Markdown and maths renderer with it.
// (The lecture page loads each of its tabs on demand in the same way.)
const CourseTutorPage = lazy(() => import('@/pages/CourseTutorPage'))

/** Everything a signed-in page needs around it. */
function SignedInLayout() {
  return (
    <UploadsProvider>
      <AppShell />
    </UploadsProvider>
  )
}

/**
 * Addresses from when a course had tabs (`/courses/:id/lectures`,
 * `/study-guide?lecture=...` and so on): send them to where that lives now.
 */
function LegacyCourseRedirect() {
  const { courseId, section } = useParams<{ courseId: string; section: string }>()
  const [searchParams] = useSearchParams()
  const target = courseId ? legacyCourseRedirect(courseId, section, searchParams) : null
  return <Navigate to={target ?? '/courses'} replace />
}

export function App() {
  const [queryClient] = useState(createQueryClient)
  const missing = missingConfig()

  return (
    <ThemeProvider>
      <ErrorBoundary>
        {missing.length > 0 ? (
          <ConfigErrorPage missing={missing} />
        ) : (
          <QueryClientProvider client={queryClient}>
            <ToastProvider>
              <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
                <AuthProvider>
                  <Routes>
                    <Route path="/signin" element={<SignInPage />} />
                    <Route element={<RequireAuth />}>
                      <Route element={<SignedInLayout />}>
                        <Route index element={<HomePage />} />
                        <Route path="courses" element={<CoursesPage />} />
                        <Route path="courses/:courseId" element={<CoursePage />} />
                        <Route path="courses/:courseId/tutor" element={<CourseTutorPage />} />
                        <Route path="courses/:courseId/:section" element={<LegacyCourseRedirect />} />
                        <Route path="lectures/:lectureId/:tab?" element={<LecturePage />} />
                        <Route path="recent" element={<Navigate to="/" replace />} />
                        <Route path="settings" element={<SettingsPage />} />
                        <Route path="*" element={<NotFoundPage />} />
                      </Route>
                    </Route>
                  </Routes>
                </AuthProvider>
              </BrowserRouter>
            </ToastProvider>
          </QueryClientProvider>
        )}
      </ErrorBoundary>
    </ThemeProvider>
  )
}
