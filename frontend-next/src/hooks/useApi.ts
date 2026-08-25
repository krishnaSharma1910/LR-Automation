import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, api } from '@/api/client'

export interface ApiResult<T> {
  data: T | null
  error: string | null
  /** True only while there is no data yet. A refetch keeps the old data visible. */
  loading: boolean
  /** True during any fetch, including one that is refreshing existing data. */
  fetching: boolean
  refetch: () => void
}

/**
 * Fetches `path` and re-fetches whenever it changes.
 *
 * Two things this handles that a bare useEffect does not:
 *
 * - **Stale responses.** Change a filter twice quickly and the
 *   two requests can land out of order, leaving the table showing
 *   results for a filter that is no longer selected. Every fetch
 *   takes a sequence number and only the newest one is allowed to
 *   write state.
 * - **Refetching without flicker.** `loading` is only true when
 *   there is nothing to show yet; a refresh keeps the previous
 *   data on screen and reports through `fetching` instead, so the
 *   page does not blank out on every filter change.
 *
 * Passing `null` skips the request entirely - for a call that
 * depends on something not chosen yet.
 */
export function useApi<T>(path: string | null): ApiResult<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [fetching, setFetching] = useState(false)

  // Bumped per request; a response whose number is not the latest
  // is discarded rather than written to state.
  const sequence = useRef(0)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const [reloadToken, setReloadToken] = useState(0)
  const refetch = useCallback(() => setReloadToken((n) => n + 1), [])

  useEffect(() => {
    // Nothing to fetch. The "no path" state is derived on the way
    // out rather than written here - clearing three pieces of
    // state synchronously inside an effect just triggers a second
    // render to reach a value we can compute directly.
    if (path === null) return

    const current = ++sequence.current

    // The linter flags this as a synchronous setState in an
    // effect. It is deliberate and cannot be derived: "a request
    // is in flight" is a fact about the outside world that only
    // becomes true at the moment the request starts, which is
    // here. The extra render is the cost of showing a spinner.
    setFetching(true)

    api<T>(path)
      .then((result) => {
        if (!mounted.current || current !== sequence.current) return
        setData(result)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!mounted.current || current !== sequence.current) return

        // A 401 has already signed the user out and swapped in the
        // login screen. Surfacing "Not authenticated" on the way
        // out would be noise on top of a message they have.
        if (err instanceof ApiError && err.status === 401) return

        setError(err instanceof Error ? err.message : 'Something went wrong')
      })
      .finally(() => {
        if (!mounted.current || current !== sequence.current) return
        setFetching(false)
      })
  }, [path, reloadToken])

  if (path === null) {
    return { data: null, error: null, loading: false, fetching: false, refetch }
  }

  return { data, error, loading: fetching && data === null, fetching, refetch }
}
