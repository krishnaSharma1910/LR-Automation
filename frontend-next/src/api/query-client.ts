/**
 * =========================================================
 * Query client
 *
 * The cache itself. A module singleton rather than something
 * created inside a component, so code that isn't a React hook
 * - the auth provider clearing the cache on sign-out, a
 * mutation invalidating what it changed - can reach it
 * directly.
 *
 * What this fixes: before it, every piece of server data
 * lived in per-component state that died on unmount, so
 * navigating away and back re-fetched everything from zero
 * and showed a skeleton each time. Now a revisit renders the
 * cached value immediately and refreshes behind it.
 * =========================================================
 */

import { QueryClient } from '@tanstack/react-query'

import { ApiError } from './client'
import { DEFAULT_STALE_TIME } from './query-keys'

/**
 * The default (3 attempts, exponential backoff) is actively
 * wrong for this deployment, so it's replaced wholesale.
 *
 * The backend sleeps on Render's free tier and takes 30-50s to
 * wake, and the client already spends up to 60s waiting before
 * giving up. Retrying that turns one long wait into three -
 * several minutes of the user watching a "waking up" toast for
 * a request that will fail the same way each time. A 4xx won't
 * change on a retry either. That leaves a genuine 5xx, which is
 * worth exactly one more attempt.
 */
function retry(failureCount: number, error: unknown): boolean {
  if (!(error instanceof ApiError)) return false

  // status 0 is our own timeout/abort - the budget is already spent.
  if (error.status === 0) return false
  if (error.status >= 400 && error.status < 500) return false

  return failureCount < 1
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: DEFAULT_STALE_TIME,
      gcTime: 10 * 60_000,
      retry,
      retryDelay: 1_000,
      // The window regaining focus is not evidence anything
      // changed, and on a sleeping backend it can trigger a cold
      // start just because someone alt-tabbed back.
      refetchOnWindowFocus: false,
    },
  },
})
