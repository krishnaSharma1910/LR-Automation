import { useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { ChevronRight, Moon, PanelLeft, Sun } from 'lucide-react'

import { findViewByPath } from '@/app/routes'
import { Button } from '@/components/ui/button'
import { useTheme } from '@/theme/theme-context'
import { Customizer } from './Customizer'
import { GlobalSearch } from './GlobalSearch'

/**
 * The search sits in its own centred grid column rather than in
 * normal flow, so it stays put when the page title changes
 * length. Letting the title push it around was a real complaint
 * about the previous build.
 */
export function Topbar() {
  const { pathname } = useLocation()
  const { theme, setTheme, toggleSidebar } = useTheme()
  const themeButtonRef = useRef<HTMLButtonElement>(null)

  const view = findViewByPath(pathname)
  const title = view?.title ?? ''
  const nextTheme = theme === 'dark' ? 'light' : 'dark'
  const ThemeIcon = theme === 'dark' ? Sun : Moon

  return (
    <header className="bg-card/85 border-border/70 mx-7 mt-3 grid h-14 shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-4 rounded-2xl border px-3 shadow-sm backdrop-blur-xl">
      <div className="flex min-w-0 items-center gap-2">
        <Button
          variant="ghost"
          size="icon"
          className="size-9 shrink-0 rounded-xl"
          onClick={toggleSidebar}
          aria-label="Show or hide sidebar"
          title="Show / hide sidebar"
        >
          <PanelLeft className="size-[18px]" strokeWidth={1.7} />
        </Button>
        <div className="bg-sidebar-border h-5 w-px shrink-0" />
        {/* A breadcrumb rather than a second heading: the page
            itself carries the title in large type. */}
        <nav
          aria-label="Breadcrumb"
          className="flex min-w-0 items-center gap-1.5 text-[13.5px]"
        >
          {view && <span className="text-chrome-muted shrink-0">{view.group}</span>}
          {view && <ChevronRight className="text-text-faint size-3.5 shrink-0" />}
          <span className="text-sidebar-foreground truncate font-semibold">{title}</span>
        </nav>
      </div>

      <div className="flex w-[min(28rem,40vw)] justify-center">
        <GlobalSearch />
      </div>

      <div className="flex items-center justify-end gap-1">
        <Button
          ref={themeButtonRef}
          variant="ghost"
          size="icon"
          className="size-9 rounded-xl"
          onClick={() => setTheme(nextTheme, themeButtonRef.current)}
          aria-label="Toggle light or dark theme"
          title="Toggle light / dark"
        >
          <ThemeIcon className="size-[18px]" strokeWidth={1.7} />
        </Button>
        <Customizer />
      </div>
    </header>
  )
}
