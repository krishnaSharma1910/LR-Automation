import { useQuery } from '@tanstack/react-query'

import { ApiError, api, query } from '@/api/client'
import { keyFromPath, staleTimeFor } from '@/api/query-keys'
import type { Page } from '@/api/types'

/**
 * The API's hard cap. Asking for more is not clamped - it is a
 * 422, which arrives as "no data" and looks exactly like an
 * empty list. See PaginationParams in lr/api/dependencies.py.
 */
export const MAX_PAGE_SIZE = 100

/** Stable identity so callers' useMemo/useEffect deps don't see a
 * new array on every render while there is nothing to show. */
const EMPTY: readonly never[] = Object.freeze([])

/**
 * Fetches every page of a list endpoint, not just the first.
 *
 * Filter dropdowns are built from these. Requesting one big page
 * and hoping it covers everything fails silently in the worst
 * way: options simply go missing, and a filter that omits a
 * company looks identical to a company that has no rows. So this
 * reads the reported `total_pages` and fetches the rest.
 *
 * Only for small, bounded reference lists - companies,
 * technologies, reporting cycles. Never for participants or
 * attendance, which are thousands of rows and must stay paged.
 *
 * All the pages together are one cache entry, not one per page.
 * They are only ever wanted as a complete set - a half-loaded
 * dropdown is the exact failure described above - so caching them
 * together keeps it all-or-nothing, and lets the whole list share
 * a single staleness budget and be invalidated as one thing.
 */
export function useAllPages<T>(basePath: string | null): {
  items: T[]
  error: string | null
  loading: boolean
} {
  const enabled = basePath !== null

  const queryResult = useQuery<T[], Error>({
    // The marker goes last, not first, so this entry still sits
    // under its resource's prefix - invalidating ['companies']
    // has to reach the full list as well as the paged views. It
    // has to be there at all because the whole-list result is a
    // T[] while a paged /companies fetch is a Page<T>, and those
    // two must never share one cache entry.
    queryKey: [...keyFromPath(basePath ?? ''), 'all'],
    queryFn: async () => {
      const url = (page: number) =>
        `${basePath}${query({ page, page_size: MAX_PAGE_SIZE })}`

      const first = await api<Page<T>>(url(1))
      if (first.total_pages <= 1) return first.items

      const rest = await Promise.all(
        Array.from({ length: first.total_pages - 1 }, (_, i) => api<Page<T>>(url(i + 2))),
      )

      return [...first.items, ...rest.flatMap((page) => page.items)]
    },
    enabled,
    staleTime: enabled ? staleTimeFor(basePath) : undefined,
  })

  if (!enabled) {
    return { items: EMPTY as unknown as T[], error: null, loading: false }
  }

  const suppressed = queryResult.error instanceof ApiError && queryResult.error.status === 401

  return {
    items: queryResult.data ?? (EMPTY as unknown as T[]),
    error: queryResult.error && !suppressed ? queryResult.error.message : null,
    loading: queryResult.isFetching && queryResult.data === undefined,
  }
}
