import { useCallback } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { ApiError, api } from '@/api/client'
import { keyFromPath, staleTimeFor } from '@/api/query-keys'

export interface ApiResult<T> {
  data: T | null
  error: string | null
  /** True only while there is no data yet. A refetch keeps the old data visible. */
  loading: boolean
  /** True during any fetch, including one that is refreshing existing data. */
  fetching: boolean
  refetch: () => void
}

const NOOP = () => {}

/**
 * Fetches `path`, from cache when it can and from the network
 * when it must.
 *
 * The contract callers see has not changed - `data`, `error`,
 * `loading`, `fetching`, `refetch`, and `null` to skip. What
 * changed is underneath: results are cached per path, so coming
 * back to a page renders instantly from the cache and refreshes
 * quietly behind you instead of blanking out and re-fetching from
 * scratch. Two components asking for the same path at the same
 * moment now make one request between them, not two.
 *
 * Three behaviours worth naming, because they look accidental:
 *
 * - **`loading` is not `isPending`.** It is deliberately
 *   `isFetching && data === undefined` - a direct transcription
 *   of the old `fetching && data === null`. `isPending` is also
 *   true for a disabled (skipped) query, which would report a
 *   dialog that has never opened as perpetually loading.
 * - **Refetching without flicker** is `keepPreviousData`: change
 *   a filter and the previous rows stay on screen while the new
 *   ones load, rather than the table emptying for a moment.
 * - **The old sequence-number guard is gone**, and is not needed.
 *   It existed so a slow response for filter A could not overwrite
 *   a fast one for filter B. Each path is now its own cache entry,
 *   so a late response writes only to its own key and cannot
 *   land on top of a newer one.
 */
export function useApi<T>(path: string | null): ApiResult<T> {
  const enabled = path !== null

  const queryResult = useQuery<T, Error>({
    queryKey: keyFromPath(path ?? ''),
    queryFn: () => api<T>(path as string),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: enabled ? staleTimeFor(path) : undefined,
  })

  const { refetch: runRefetch } = queryResult
  const refetch = useCallback(() => {
    void runRefetch()
  }, [runRefetch])

  // A skipped call reports nothing at all. The early return
  // matters: placeholder data is kept even for a disabled query,
  // so without it a dialog that closed would keep rendering the
  // rows it showed while it was open.
  if (!enabled) {
    return { data: null, error: null, loading: false, fetching: false, refetch: NOOP }
  }

  // A 401 has already signed the user out and swapped in the login
  // screen. Surfacing "Not authenticated" on the way out would be
  // noise on top of a message they have. Filtered here rather than
  // thrown away at the query level so the retry policy still sees
  // the real error.
  const suppressed = queryResult.error instanceof ApiError && queryResult.error.status === 401

  return {
    data: queryResult.data ?? null,
    error: queryResult.error && !suppressed ? queryResult.error.message : null,
    loading: queryResult.isFetching && queryResult.data === undefined,
    fetching: queryResult.isFetching,
    refetch,
  }
}
