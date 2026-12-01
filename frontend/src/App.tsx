import { QueryClientProvider } from '@tanstack/react-query'
import { lazy, useState } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { createQueryClient } from '@/api/queries'
import { AuthProvider } from '@/auth/AuthContext'
import { RequireAuth } from '@/auth/RequireAuth'
import { ErrorBoundary } from '@/components/ErrorBoundary'
import { AppShell } from '@/components/layout/AppShell'
import { ToastProvider } from '@/components/ui/toast'
import { missingConfig } from '@/config'
import { UploadsProvider } from '@/features/uploads'
import { ThemeProvider } from '@/lib/theme'
import ConfigErrorPage from '@/pages/ConfigErrorPage'
import CoursePage from '@/pages/CoursePage'
import CoursesPage from '@/pages/CoursesPage'
import HomePage from '@/pages/HomePage'
import NotFoundPage from '@/pages/NotFoundPage'
import RecentLecturesPage from '@/pages/RecentLecturesPage'
import SettingsPage from '@/pages/SettingsPage'
import SignInPage from '@/pages/SignInPage'

// Loaded on demand: the viewer brings PDF.js and the maths renderer with it.
const LectureViewerPage = lazy(() => import('@/pages/LectureViewerPage'))

/** Everything a signed-in page needs around it. */
function SignedInLayout() {
  return (
    <UploadsProvider>
      <AppShell />
    </UploadsProvider>
  )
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
                        <Route path="courses/:courseId/:tab?" element={<CoursePage />} />
                        <Route path="recent" element={<RecentLecturesPage />} />
                        <Route path="lectures/:lectureId" element={<LectureViewerPage />} />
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
