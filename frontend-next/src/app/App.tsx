import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'

import { AuthProvider } from '@/auth/AuthProvider'
import { useAuth } from '@/auth/auth-context'
import { AppShell } from '@/components/layout/AppShell'
import { Toaster } from '@/components/ui/sonner'
import { ThemeProvider } from '@/theme/ThemeProvider'
import LoginPage from '@/pages/LoginPage'
import { PlaceholderPage } from '@/pages/PlaceholderPage'
import { VIEWS } from './routes'

/** Which phase of the migration builds each page. */
const PHASE_BY_VIEW: Record<string, string> = {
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
              {VIEWS.map((view) => (
                <Route
                  key={view.id}
                  path={view.path}
                  element={
                    <PlaceholderPage
                      title={view.title}
                      phase={PHASE_BY_VIEW[view.id]}
                      legacyHash={view.id}
                    />
                  }
                />
              ))}
            </Route>

            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </HashRouter>

        <Toaster position="bottom-right" />
      </AuthProvider>
    </ThemeProvider>
  )
}
