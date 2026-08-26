import type { ReactNode } from 'react'

import { FilterSelect, type FilterOption } from '@/components/FilterSelect'
import { Card } from '@/components/ui/card'

/**
 * The frame every chart sits in: title, optional one-line
 * explanation, optional filter, and a footer strip for the
 * caveats a chart cannot show on its own.
 *
 * The explanation line is not decoration. Several of these
 * charts deliberately exclude something - LMS, SPOCs, rows the
 * pipeline could not attribute - and a number whose exclusions
 * are invisible is a number waiting to be misread.
 */
export function ChartCard({
  title,
  description,
  filter,
  footer,
  children,
  className = '',
}: {
  title: string
  description?: string
  filter?: {
    value: string | null
    onChange: (value: string | null) => void
    options: FilterOption[]
    allLabel?: string
    ariaLabel: string
    className?: string
  }
  footer?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <Card className={`gap-0 overflow-hidden p-0 ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-5 pb-3">
        <div className="min-w-0 space-y-0.5">
          <h2 className="text-[14.5px] font-semibold tracking-tight">{title}</h2>
          {description && (
            <p className="text-muted-foreground text-[12.5px]">{description}</p>
          )}
        </div>

        {filter && (
          <FilterSelect
            ariaLabel={filter.ariaLabel}
            className={filter.className ?? 'w-[170px]'}
            value={filter.value}
            onChange={filter.onChange}
            options={filter.options}
            allLabel={filter.allLabel}
          />
        )}
      </div>

      <div className="px-2 pb-2">{children}</div>

      {footer && (
        <div className="border-border text-muted-foreground border-t px-5 py-3 text-[12px]">
          {footer}
        </div>
      )}
    </Card>
  )
}
