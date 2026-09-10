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
  setSlowRequestHandler,
  setUnauthorizedHandler,
  withRequestTimeout,
} from '@/api/client'
import { queryClient } from '@/api/query-client'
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

    // Cancel before clearing, not after: a request already in
    // flight would otherwise resolve into the empty cache and
    // repopulate it with the outgoing account's rows, which the
    // next person to sign in on this browser would then see.
    void queryClient.cancelQueries()
    queryClient.clear()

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

  // A cold Render instance takes 30-50s to wake up, which otherwise
  // just looks like the app hanging with no feedback. This is purely
  // informational - it never touches the session, so a slow request
  // that eventually 401s still goes through the handler above and
  // signs out with its own real message, not this one.
  useEffect(() => {
    let toastId: string | number | undefined

    setSlowRequestHandler((isSlow) => {
      if (isSlow) {
        toastId = toast.loading(
          'Waking up the server - this can take up to a minute after being idle…',
        )
      } else if (toastId !== undefined) {
        toast.dismiss(toastId)
        toastId = undefined
      }
    })

    return () => setSlowRequestHandler(null)
  }, [])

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
    // Signing in as someone else in the same tab, without signing
    // out first, would otherwise inherit the previous account's
    // cached rows.
    queryClient.clear()

    // Deliberately not routed through `api`: there is no token to
    // send, and a 401 here means "wrong credentials", which the
    // form shows inline - not "session expired", which would sign
    // the user out of a session they never had. It still runs
    // inside withRequestTimeout, so a cold-start login gets the
    // same "waking up" notice and a real timeout instead of
    // hanging - a login is usually the first request after an idle
    // gap, which makes it the most likely one to hit a cold start.
    const body = await withRequestTimeout(async (signal) => {
      const response = await fetch(apiUrl('/auth/login'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: emailInput, password }),
        signal,
      })

      if (!response.ok) {
        const failure = await response.json().catch(() => ({}))
        const detail = failure?.detail
        throw new Error(typeof detail === 'string' ? detail : 'Login failed')
      }

      return (await response.json()) as LoginResponse
    })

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

