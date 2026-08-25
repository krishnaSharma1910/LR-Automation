import { useEffect, useRef, useState } from 'react'

import { ApiError, api, query } from '@/api/client'
import type { Page } from '@/api/types'

/**
 * The API's hard cap. Asking for more is not clamped - it is a
 * 422, which arrives as "no data" and looks exactly like an
 * empty list. See PaginationParams in lr/api/dependencies.py.
 */
export const MAX_PAGE_SIZE = 100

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
 */
export function useAllPages<T>(basePath: string | null): {
  items: T[]
  error: string | null
  loading: boolean
} {
  const [items, setItems] = useState<T[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(basePath !== null)

  const sequence = useRef(0)

  useEffect(() => {
    if (basePath === null) return

    const current = ++sequence.current
    setLoading(true)

    const url = (page: number) =>
      `${basePath}${query({ page, page_size: MAX_PAGE_SIZE })}`

    api<Page<T>>(url(1))
      .then(async (first) => {
        if (first.total_pages <= 1) return first.items

        const rest = await Promise.all(
          Array.from({ length: first.total_pages - 1 }, (_, i) =>
            api<Page<T>>(url(i + 2)),
          ),
        )

        return [...first.items, ...rest.flatMap((page) => page.items)]
      })
      .then((all) => {
        if (current !== sequence.current) return
        setItems(all)
        setError(null)
      })
      .catch((err: unknown) => {
        if (current !== sequence.current) return
        if (err instanceof ApiError && err.status === 401) return
        setItems([])
        setError(err instanceof Error ? err.message : 'Could not load options')
      })
      .finally(() => {
        if (current !== sequence.current) return
        setLoading(false)
      })
  }, [basePath])

  return { items, error, loading }
}
