import { ChevronLeft, ChevronRight } from 'lucide-react'

import { Button } from '@/components/ui/button'

/**
 * Page controls plus the count.
 *
 * The count is the point: "1-20 of 691" tells you how big the
 * result set is, which is the thing a filter is usually being
 * used to find out. Page numbers alone do not.
 */
export function Pagination({
  page,
  pageSize,
  total,
  totalPages,
  onChange,
  busy,
}: {
  page: number
  pageSize: number
  total: number
  totalPages: number
  onChange: (page: number) => void
  busy?: boolean
}) {
  if (total === 0) return null

  const first = (page - 1) * pageSize + 1
  const last = Math.min(page * pageSize, total)

  return (
    <div className="border-border flex flex-wrap items-center justify-between gap-3 border-t px-4 py-3">
      <p className="text-muted-foreground text-[12.5px]">
        <span className="text-foreground font-medium">
          {first.toLocaleString()}–{last.toLocaleString()}
        </span>{' '}
        of {total.toLocaleString()}
      </p>

      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={page <= 1 || busy}
          onClick={() => onChange(page - 1)}
        >
          <ChevronLeft className="size-4" />
          Previous
        </Button>

        <span className="text-muted-foreground px-1 text-[12.5px] whitespace-nowrap">
          Page {page} of {totalPages || 1}
        </span>

        <Button
          variant="outline"
          size="sm"
          disabled={page >= totalPages || busy}
          onClick={() => onChange(page + 1)}
        >
          Next
          <ChevronRight className="size-4" />
        </Button>
      </div>
    </div>
  )
}
