import type { ComponentType } from 'react'
import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'

import { AuthProvider } from '@/auth/AuthProvider'
import { useAuth } from '@/auth/auth-context'
import { AppShell } from '@/components/layout/AppShell'
import { Toaster } from '@/components/ui/sonner'
import { ThemeProvider } from '@/theme/ThemeProvider'
import AttendancePage from '@/pages/AttendancePage'
import CompaniesPage from '@/pages/CompaniesPage'
import LoginPage from '@/pages/LoginPage'
import ParticipantsPage from '@/pages/ParticipantsPage'
import { PlaceholderPage } from '@/pages/PlaceholderPage'
import ReconciliationPage from '@/pages/ReconciliationPage'
import ReportsPage from '@/pages/ReportsPage'
import UploadPage from '@/pages/UploadPage'
import { VIEWS, type ViewId } from './routes'

/**
 * Pages that have been migrated. Anything not listed here still
 * renders a placeholder naming the phase that will build it, so
 * the nav stays complete and nothing looks broken.
 */
const MIGRATED: Partial<Record<ViewId, ComponentType>> = {
  participants: ParticipantsPage,
  companies: CompaniesPage,
  attendance: AttendancePage,
  reconciliation: ReconciliationPage,
  upload: UploadPage,
  reports: ReportsPage,
}

const PHASE_BY_VIEW: Record<ViewId, string> = {
  dashboard: 'phase 6',
  analytics: 'phase 6',
  participants: 'phase 4',
  companies: 'phase 4',
  attendance: 'phase 4',
  reconciliation: 'phase 5',
  upload: 'phase 3',
  reports: 'phase 3',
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
          <Routes>
            <Route path="/login" element={<LoginRoute />} />

            <Route element={<RequireAuth />}>
              {VIEWS.map((view) => {
                const Migrated = MIGRATED[view.id]

                return (
                  <Route
                    key={view.id}
                    path={view.path}
                    element={
                      Migrated ? (
                        <Migrated />
                      ) : (
                        <PlaceholderPage
                          title={view.title}
                          phase={PHASE_BY_VIEW[view.id]}
                          legacyHash={view.id}
                        />
                      )
                    }
                  />
                )
              })}
            </Route>

            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </HashRouter>

        <Toaster position="bottom-right" />
      </AuthProvider>
    </ThemeProvider>
  )
}
