import { NavLink } from 'react-router-dom'

import { NAV_GROUPS, viewsInGroup } from '@/app/routes'
import { useAuth } from '@/auth/auth-context'
import { useTheme } from '@/theme/theme-context'
import { cn } from '@/lib/utils'
import { UserMenu } from './UserMenu'

/**
 * Fixed-width rail on the chrome plane, separated from the main
 * panel by a border rather than a shadow so the two surfaces read
 * as distinct planes.
 *
 * Collapsed, it keeps the icons and drops the labels. It is not
 * hidden entirely: navigation you cannot see is navigation you
 * cannot use, and the icons alone are still a usable target.
 */
export function Sidebar() {
  const { sidebarCollapsed } = useTheme()
  const { roles } = useAuth()

  return (
    <aside
      className={cn(
        'bg-sidebar border-sidebar-border flex shrink-0 flex-col border-r transition-[width] duration-300',
        sidebarCollapsed ? 'w-[68px]' : 'w-[248px]',
      )}
    >
      <div
        className={cn(
          'flex h-16 items-center gap-2.5 px-4',
          sidebarCollapsed && 'justify-center px-0',
        )}
        title="Learning Report Automation"
      >
        <div className="bg-accent-gradient text-primary-foreground shadow-accent font-heading flex size-9 shrink-0 items-center justify-center rounded-xl text-[13px] font-bold tracking-tight">
          LR
        </div>
        {!sidebarCollapsed && (
          <div className="min-w-0 leading-tight">
            <div className="text-sidebar-foreground font-heading truncate text-[14px] font-bold tracking-tight">
              Learning Report
            </div>
            <div className="text-chrome-muted truncate text-[11.5px]">
              Nasscom Foundation
            </div>
          </div>
        )}
      </div>

      <nav className="flex-1 space-y-6 overflow-y-auto px-3 py-4">
        {NAV_GROUPS.map((group) => {
          const views = viewsInGroup(group, roles)
          if (views.length === 0) return null

          return (
            <div key={group} className="space-y-1">
              {!sidebarCollapsed && (
                <div className="text-text-faint px-3 pb-1.5 text-[10.5px] font-semibold tracking-[0.08em] uppercase">
                  {group}
                </div>
              )}

              {views.map((view) => (
                <NavLink
                  key={view.id}
                  to={view.path}
                  title={view.title}
                  className={({ isActive }) =>
                    cn(
                      'group/nav flex items-center gap-3 rounded-xl px-3 py-2 text-[13.5px] font-medium transition-all duration-200',
                      sidebarCollapsed && 'justify-center px-0',
                      isActive
                        ? 'bg-accent-gradient text-primary-foreground shadow-accent'
                        : 'text-chrome-muted hover:bg-sidebar-accent hover:text-sidebar-foreground',
                    )
                  }
                >
                  <view.icon
                    className="size-[18px] shrink-0 transition-transform duration-200 group-hover/nav:scale-110"
                    strokeWidth={1.8}
                  />
                  {!sidebarCollapsed && <span className="truncate">{view.title}</span>}
                </NavLink>
              ))}
            </div>
          )
        })}
      </nav>

      <UserMenu collapsed={sidebarCollapsed} />
    </aside>
  )
}
