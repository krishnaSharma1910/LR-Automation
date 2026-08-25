import { useCallback, useMemo, useState, type ReactNode } from 'react'

import {
  ACCENT_KEY,
  SIDEBAR_KEY,
  THEME_KEY,
  ThemeContext,
  readAppliedAccent,
  readAppliedSidebar,
  readAppliedTheme,
  type Accent,
  type Theme,
  type ThemeState,
} from './theme-context'

function store(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* private mode - the choice just does not survive a reload */
  }
}

/**
 * `startViewTransition` is not in every browser's lib.dom yet.
 * Narrowing to this instead of `any` keeps the call site typed.
 */
type ViewTransitionDocument = Document & {
  startViewTransition?: (callback: () => void) => { ready: Promise<void> }
}

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(readAppliedTheme)
  const [accent, setAccentState] = useState<Accent>(readAppliedAccent)
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(readAppliedSidebar)

  const commitTheme = useCallback((next: Theme) => {
    document.documentElement.setAttribute('data-theme', next)
    store(THEME_KEY, next)
    setThemeState(next)
  }, [])

  /**
   * Switches theme with a circular wipe originating at `origin`.
   *
   * The View Transitions API cross-fades the old and new document
   * by default. The stylesheet kills that default animation, and
   * this animates a clip-path on only the NEW snapshot - which is
   * what produces "the new theme wipes outward from the button"
   * rather than a plain fade.
   *
   * Every guard below falls through to an instant swap. The theme
   * always changes; only the flourish is conditional.
   */
  const setTheme = useCallback(
    (next: Theme, origin?: HTMLElement | null) => {
      const doc = document as ViewTransitionDocument

      if (!doc.startViewTransition || !origin || prefersReducedMotion()) {
        commitTheme(next)
        return
      }

      const box = origin.getBoundingClientRect()
      const x = box.left + box.width / 2
      const y = box.top + box.height / 2

      // The circle has to reach whichever corner is furthest from
      // the click, or the old theme stays visible in that corner.
      const radius = Math.hypot(
        Math.max(x, window.innerWidth - x),
        Math.max(y, window.innerHeight - y),
      )

      const transition = doc.startViewTransition(() => commitTheme(next))

      void transition.ready.then(() => {
        document.documentElement.animate(
          {
            clipPath: [
              `circle(0px at ${x}px ${y}px)`,
              `circle(${radius}px at ${x}px ${y}px)`,
            ],
          },
          {
            duration: 520,
            easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
            pseudoElement: '::view-transition-new(root)',
          },
        )
      })
    },
    [commitTheme],
  )

  const setAccent = useCallback((next: Accent) => {
    document.documentElement.setAttribute('data-accent', next)
    store(ACCENT_KEY, next)
    setAccentState(next)
  }, [])

  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((collapsed) => {
      const next = !collapsed
      const value = next ? 'collapsed' : 'expanded'
      document.documentElement.setAttribute('data-sidebar', value)
      store(SIDEBAR_KEY, value)
      return next
    })
  }, [])

  const value = useMemo<ThemeState>(
    () => ({ theme, accent, sidebarCollapsed, setTheme, setAccent, toggleSidebar }),
    [theme, accent, sidebarCollapsed, setTheme, setAccent, toggleSidebar],
  )

  return <ThemeContext value={value}>{children}</ThemeContext>
}
