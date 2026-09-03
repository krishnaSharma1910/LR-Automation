import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { toast } from 'sonner'

import {
  api,
  apiUrl,
  clearSession,
  getStoredEmail,
  getStoredRoles,
  getToken,
  setSession,
  setUnauthorizedHandler,
} from '@/api/client'
import type { LoginResponse, MeResponse } from '@/api/types'
import { AuthContext, displayNameFromEmail, type AuthState } from './auth-context'

/**
 * Owns the session.
 *
 * The token is read from localStorage at startup so a reload
 * keeps you signed in, and the app renders immediately on the
 * strength of it. A stored token is then confirmed against
 * /auth/me in the background - deliberately not awaited, because
 * blocking first paint on a round trip would make every load feel
 * slower to catch a case that is rare and self-correcting.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => getToken())
  const [email, setEmail] = useState<string | null>(() => getStoredEmail())
  const [roles, setRoles] = useState<string[]>(() => getStoredRoles())

  const signOut = useCallback((message?: string) => {
    clearSession()
    setToken(null)
    setEmail(null)
    setRoles([])
    if (message) toast.error(message)
  }, [])

  // The client module cannot import React, so it calls back into
  // the app here when the server rejects a token. Without this,
  // an expired session would surface as a failed request on every
  // page instead of returning the user to the login screen.
  useEffect(() => {
    setUnauthorizedHandler((message) => signOut(message))
  }, [signOut])

  // Two tabs share one localStorage, so signing out in one must
  // not leave the other holding a token it still believes in. The
  // storage event fires only in *other* tabs, which is exactly
  // the behaviour wanted here.
  useEffect(() => {
    function handleStorage(event: StorageEvent) {
      if (event.key === 'lr_token' && event.newValue === null) {
        signOut()
      }
    }

    window.addEventListener('storage', handleStorage)
    return () => window.removeEventListener('storage', handleStorage)
  }, [signOut])

  // Confirm a token restored from localStorage is still good. The
  // 401 path above does the actual signing out, so this only has
  // to make the call - and only once, at startup, for a session
  // we did not just create.
  useEffect(() => {
    if (!getToken()) return

    api<MeResponse>('/auth/me')
      .then((me) => {
        // Trust the server over what we stored: it is the one that
        // knows which account the token actually belongs to (and
        // what its roles are - a promotion/demotion since the last
        // login must show up without waiting for a fresh sign-in).
        setEmail(me.email)
        setRoles(me.roles)
      })
      .catch(() => {
        // A 401 already ended the session. Anything else is the
        // server being unreachable, which is not a reason to throw
        // away a token that may well still be valid.
      })
  }, [])

  const signIn = useCallback(async (emailInput: string, password: string) => {
    // Deliberately not routed through `api`: there is no token to
    // send, and a 401 here means "wrong credentials", which the
    // form shows inline - not "session expired", which would sign
    // the user out of a session they never had.
    const response = await fetch(apiUrl('/auth/login'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: emailInput, password }),
    })

    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      const detail = body?.detail
      throw new Error(typeof detail === 'string' ? detail : 'Login failed')
    }

    const body = (await response.json()) as LoginResponse

    setSession(body.access_token, body.email, body.roles)
    setToken(body.access_token)
    setEmail(body.email)
    setRoles(body.roles)
  }, [])

  const isSuperAdmin = roles.includes('super_admin')

  const value = useMemo<AuthState>(
    () => ({
      token,
      email,
      displayName: displayNameFromEmail(email),
      roles,
      isSuperAdmin,
      signIn,
      signOut,
    }),
    [token, email, roles, isSuperAdmin, signIn, signOut],
  )

  return <AuthContext value={value}>{children}</AuthContext>
}

