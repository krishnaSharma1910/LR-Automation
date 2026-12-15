import { Suspense, lazy, type ComponentType } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'

import { queryClient } from '@/api/query-client'
import { AuthProvider } from '@/auth/AuthProvider'
import { useAuth } from '@/auth/auth-context'
import { AppShell } from '@/components/layout/AppShell'
import { Toaster } from '@/components/ui/sonner'
import { ThemeProvider } from '@/theme/ThemeProvider'
import DashboardPage from '@/pages/DashboardPage'
import LoginPage from '@/pages/LoginPage'
import { isViewVisible, VIEWS, type ViewId } from './routes'

/**
 * Two pages stay eagerly imported because every session needs them
 * immediately: LoginPage, which unauthenticated visitors land on,
 * and DashboardPage, which is both the post-login redirect and the
 * catch-all route - splitting it would put a chunk fetch and a
 * "Loading…" flash in front of every single sign-in.
 *
 * The rest are only reached once the user picks a nav item, so a
 * first visit downloads the shell plus the one page it's actually
 * showing rather than all nine. AnalyticsPage benefits most - it
 * owns Recharts, by far the largest dependency here, which no
 * other page renders.
 */
const AnalyticsPage = lazy(() => import('@/pages/AnalyticsPage'))
const ParticipantsPage = lazy(() => import('@/pages/ParticipantsPage'))
const CompaniesPage = lazy(() => import('@/pages/CompaniesPage'))
const AttendancePage = lazy(() => import('@/pages/AttendancePage'))
const ReconciliationPage = lazy(() => import('@/pages/ReconciliationPage'))
const UploadPage = lazy(() => import('@/pages/UploadPage'))
const SessionsPage = lazy(() => import('@/pages/SessionsPage'))
const ReportsPage = lazy(() => import('@/pages/ReportsPage'))
const DeepMentoringUploadPage = lazy(() => import('@/pages/DeepMentoringUploadPage'))
const DeepMentoringReviewPage = lazy(() => import('@/pages/DeepMentoringReviewPage'))
const DeepMentoringRosterPage = lazy(() => import('@/pages/DeepMentoringRosterPage'))
const UsersPage = lazy(() => import('@/pages/UsersPage'))

/**
 * Every view has a real page now, so this is a total record
 * rather than a partial one - adding a ViewId without a component
 * is a type error instead of a placeholder nobody notices.
 */
const PAGES: Record<ViewId, ComponentType> = {
  dashboard: DashboardPage,
  analytics: AnalyticsPage,
  participants: ParticipantsPage,
  companies: CompaniesPage,
  attendance: AttendancePage,
  reconciliation: ReconciliationPage,
  upload: UploadPage,
  sessions: SessionsPage,
  reports: ReportsPage,
  deepMentoringUpload: DeepMentoringUploadPage,
  deepMentoringReview: DeepMentoringReviewPage,
  deepMentoringRoster: DeepMentoringRosterPage,
  users: UsersPage,
}

/**
 * Gates the whole app on having a token.
 *
 * This is a convenience, not a security boundary - every route
 * behind it is authorised by the backend on each request. Its
 * job is to show the login form instead of eight pages that
 * would each fail with a 401.
 */
function RequireAuth() {
  const { token } = useAuth()
  return token ? <AppShell /> : <Navigate to="/login" replace />
}

function LoginRoute() {
  const { token } = useAuth()
  return token ? <Navigate to="/dashboard" replace /> : <LoginPage />
}

/**
 * Split out from App() so useAuth() (roles, specifically) is
 * called from inside <AuthProvider> rather than by its own parent -
 * a view gated by requiresRole (e.g. Users, super_admin-only) isn't
 * registered as a route at all for anyone without that role, on
 * top of the backend enforcing it independently either way.
 */
function AppRoutes() {
  const { roles } = useAuth()
  const visibleViews = VIEWS.filter((view) => isViewVisible(view, roles))

  return (
    <Routes>
      <Route path="/login" element={<LoginRoute />} />

      <Route element={<RequireAuth />}>
        {visibleViews.map((view) => {
          const Page = PAGES[view.id]
          return (
            <Route
              key={view.id}
              path={view.path}
              element={
                // Shows briefly on the first visit to a lazily
                // loaded page each session - never for Dashboard,
                // which is eager precisely because it's the one
                // every session lands on.
                <Suspense
                  fallback={
                    <p className="text-muted-foreground py-16 text-center text-[13px]">
                      Loading…
                    </p>
                  }
                >
                  <Page />
                </Suspense>
              }
            />
          )
        })}
      </Route>

      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      {/* Above AuthProvider, which clears the cache on sign-out
          and so needs the client to already exist. */}
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          {/* Hash routing, matching the current app. A browser
              router would need a server-side SPA fallback for deep
              links, and the app is mounted under /next behind a
              plain static file server that has none. It also keeps
              existing #/reconciliation links working. */}
          <HashRouter>
            <AppRoutes />
          </HashRouter>

          <Toaster position="bottom-right" />
        </AuthProvider>
      </QueryClientProvider>
    </ThemeProvider>
  )
}
