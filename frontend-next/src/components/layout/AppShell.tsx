import { Outlet, useLocation } from 'react-router-dom'

import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'

export function AppShell() {
  const { pathname } = useLocation()

  return (
    <div className="flex h-svh overflow-hidden">
      <Sidebar />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />

        <main className="flex-1 overflow-x-hidden overflow-y-auto">
          {/* Keying on the path remounts the content on every
              navigation, which is what restarts the entrance
              animation. Without it React reuses the subtree and
              the transition only ever plays once. */}
          <div key={pathname} className="animate-view-enter px-7 pt-6 pb-10">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
