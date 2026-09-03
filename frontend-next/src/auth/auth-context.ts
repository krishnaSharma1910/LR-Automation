import { createContext, use } from 'react'

export interface AuthState {
  /** Null when signed out. Presence of a token is what "signed in" means. */
  token: string | null
  email: string | null
  /** Derived from the email local part, e.g. "krishna.sharma" -> "Krishna Sharma". */
  displayName: string
  /** Empty when signed out. A super_admin's roles include "admin"
   * too - see lr/api/auth.py's roles_for(). */
  roles: string[]
  isSuperAdmin: boolean
  signIn: (email: string, password: string) => Promise<void>
  signOut: (message?: string) => void
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const value = use(AuthContext)

  if (!value) {
    throw new Error('useAuth must be used inside <AuthProvider>')
  }

  return value
}

/**
 * The API never returns a display name - accounts are just an
 * email - so one is derived from the local part. Splitting on
 * dots/underscores/hyphens turns "krishna.sharma" into
 * "Krishna Sharma"; anything that does not fit that shape falls
 * back to the raw email rather than showing something mangled.
 */
export function displayNameFromEmail(email: string | null): string {
  const localPart = (email ?? '').split('@')[0] ?? ''

  const name = localPart
    .split(/[._-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')

  return name || email || ''
}
