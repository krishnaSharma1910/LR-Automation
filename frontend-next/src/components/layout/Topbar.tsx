import { useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { Moon, PanelLeft, Sun } from 'lucide-react'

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

  const title = findViewByPath(pathname)?.title ?? ''
  const nextTheme = theme === 'dark' ? 'light' : 'dark'
  const ThemeIcon = theme === 'dark' ? Sun : Moon

  return (
    <header className="bg-sidebar border-sidebar-border grid h-16 shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-4 border-b px-4">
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
        <h1 className="text-sidebar-foreground truncate text-[15px] font-semibold">
          {title}
        </h1>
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
