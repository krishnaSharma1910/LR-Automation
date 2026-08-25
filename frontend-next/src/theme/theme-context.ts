import { createContext, use } from 'react'

export const THEMES = ['light', 'dark'] as const
export const ACCENTS = ['violet', 'blue', 'emerald'] as const

export type Theme = (typeof THEMES)[number]
export type Accent = (typeof ACCENTS)[number]

export const ACCENT_SWATCHES: Record<Accent, { label: string; swatch: string }> = {
  violet: { label: 'Violet', swatch: '#6d5bf6' },
  blue: { label: 'Blue', swatch: '#2e6ff2' },
  emerald: { label: 'Emerald', swatch: '#0e9f6e' },
}

export interface ThemeState {
  theme: Theme
  accent: Accent
  sidebarCollapsed: boolean
  /**
   * `origin` is the element that triggered the change; the
   * circular reveal wipes outward from it. Omitting it swaps
   * instantly, which is the right behaviour for a change that
   * did not come from a click.
   */
  setTheme: (theme: Theme, origin?: HTMLElement | null) => void
  setAccent: (accent: Accent) => void
  toggleSidebar: () => void
}

export const ThemeContext = createContext<ThemeState | null>(null)

export function useTheme(): ThemeState {
  const value = use(ThemeContext)

  if (!value) {
    throw new Error('useTheme must be used inside <ThemeProvider>')
  }

  return value
}

export const THEME_KEY = 'lr.theme'
export const ACCENT_KEY = 'lr.accent'
export const SIDEBAR_KEY = 'lr.sidebar'

/**
 * Reads what the inline <head> script already applied, rather
 * than reading localStorage again. That script is the single
 * source of truth for the initial value - it has already
 * resolved the "no stored preference, follow the OS" case, and
 * duplicating that logic here is how the two drift apart.
 */
export function readAppliedTheme(): Theme {
  const applied = document.documentElement.getAttribute('data-theme')
  return applied === 'dark' ? 'dark' : 'light'
}

export function readAppliedAccent(): Accent {
  const applied = document.documentElement.getAttribute('data-accent')
  return ACCENTS.includes(applied as Accent) ? (applied as Accent) : 'violet'
}

export function readAppliedSidebar(): boolean {
  return document.documentElement.getAttribute('data-sidebar') === 'collapsed'
}
