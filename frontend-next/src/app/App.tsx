import { Suspense, lazy, type ComponentType } from 'react'
import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'

import { AuthProvider } from '@/auth/AuthProvider'
import { useAuth } from '@/auth/auth-context'
import { AppShell } from '@/components/layout/AppShell'
import { Toaster } from '@/components/ui/sonner'
import { ThemeProvider } from '@/theme/ThemeProvider'
import AttendancePage from '@/pages/AttendancePage'
import CompaniesPage from '@/pages/CompaniesPage'
import DashboardPage from '@/pages/DashboardPage'
import LoginPage from '@/pages/LoginPage'
import ParticipantsPage from '@/pages/ParticipantsPage'
import ReconciliationPage from '@/pages/ReconciliationPage'
import ReportsPage from '@/pages/ReportsPage'
import RosterSnapshotsBetaPage from '@/pages/RosterSnapshotsBetaPage'
import UploadPage from '@/pages/UploadPage'
import UsersPage from '@/pages/UsersPage'
import { isViewVisible, VIEWS, type ViewId } from './routes'

/**
 * Analytics is the only page that uses Recharts, and Recharts is
 * by far the largest dependency in the app - bundling it into the
 * initial download would make every other page pay for a chart
 * library it never renders. Split out, it loads on first visit to
 * Analytics and is cached from then on.
 */
const AnalyticsPage = lazy(() => import('@/pages/AnalyticsPage'))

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
  reports: ReportsPage,
  'roster-snapshots-beta': RosterSnapshotsBetaPage,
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
                // Only the lazily loaded Analytics page ever
                // actually suspends; the rest resolve immediately
                // and never show this.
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
    </ThemeProvider>
  )
}
