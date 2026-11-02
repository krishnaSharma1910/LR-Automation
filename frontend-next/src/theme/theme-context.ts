import { createContext, use } from 'react'

export const THEMES = ['light', 'dark'] as const
export const ACCENTS = ['violet', 'blue', 'emerald', 'sunset', 'rose', 'maroon'] as const

export type Theme = (typeof THEMES)[number]
export type Accent = (typeof ACCENTS)[number]

/**
 * The palettes the Customizer offers. `swatch` and `swatch2` are
 * the light-mode --accent / --accent-2 from index.css, repeated
 * here only to draw the preview chip - the stylesheet is what
 * actually themes the app.
 */
export const ACCENT_SWATCHES: Record<
  Accent,
  { label: string; swatch: string; swatch2: string; note: string }
> = {
  violet: { label: 'Indigo', swatch: '#5b45e8', swatch2: '#0ea5e9', note: 'Calm and focused' },
  blue: { label: 'Ocean', swatch: '#1f62e0', swatch2: '#06b6d4', note: 'Crisp and corporate' },
  emerald: { label: 'Emerald', swatch: '#047857', swatch2: '#0ea5e9', note: 'Fresh and natural' },
  sunset: { label: 'Sunset', swatch: '#e0531c', swatch2: '#f59e0b', note: 'Warm and energetic' },
  rose: { label: 'Rose', swatch: '#d61f69', swatch2: '#a855f7', note: 'Bold and vivid' },
  maroon: { label: 'NF Maroon', swatch: '#8e1b3f', swatch2: '#e08a1e', note: 'Nasscom Foundation brand' },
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
