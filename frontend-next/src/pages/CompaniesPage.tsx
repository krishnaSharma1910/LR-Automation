import { useMemo, useState } from 'react'
import { Building2 } from 'lucide-react'

import { query } from '@/api/client'
import type { Company, Page } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { CompanyCard } from '@/components/companies/CompanyCard'
import { CompanyDetailDialog } from '@/components/companies/CompanyDetailDialog'
import { Card } from '@/components/ui/card'
import { useApi } from '@/hooks/useApi'

const PAGE_SIZE = 30

const ACTIVE_OPTIONS = [
  { value: 'true', label: 'Active' },
  { value: 'false', label: 'Inactive' },
]

/**
 * Every company, one row each - the merged company/participant view.
 * Click a row to expand it in place and see who's currently active
 * there (CompanyCard); "Recent attendance" on an expanded row opens
 * the fuller attendance drill-down (CompanyDetailDialog).
 *
 * Deliberately a single column, not a multi-column grid: a CSS grid
 * stretches every card in a row to match its tallest neighbor, so
 * expanding one company visually inflated the two next to it into
 * blank space - not a state bug, but confusing enough to look like
 * one. A single column can't have that problem.
 */
export default function CompaniesPage() {
  // Defaults to active - "every company with a worksheet" isn't
  // the useful default view; the currently-active ones are.
  const [active, setActive] = useState<string | null>('true')
  const [page, setPage] = useState(1)
  const [viewingAttendance, setViewingAttendance] = useState<Company | null>(null)

  const path = useMemo(
    () => `/companies${query({ page, page_size: PAGE_SIZE, active })}`,
    [page, active],
  )

  const { data, error, loading, fetching, refetch } = useApi<Page<Company>>(path)

  return (
    <>
      <PageHeader description="Every company, sorted by name — expand one to see who's currently active there." />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <FilterSelect
          ariaLabel="Filter by status"
          className="w-[150px]"
          value={active}
          onChange={(value) => {
            setActive(value)
            setPage(1)
          }}
          options={ACTIVE_OPTIONS}
          allLabel="All companies"
        />
      </div>

      {loading ? (
        <LoadingRows />
      ) : error ? (
        <ErrorState message={error} onRetry={refetch} />
      ) : !data?.items.length ? (
        <EmptyState
          icon={<Building2 className="size-5" strokeWidth={1.7} />}
          title="No companies match this filter"
        />
      ) : (
        <>
          <div className="flex flex-col gap-2">
            {data.items.map((company) => (
              <CompanyCard
                key={company.id}
                company={company}
                onViewAttendance={setViewingAttendance}
              />
            ))}
          </div>

          <Card className="mt-4 p-0">
            <Pagination
              page={data.page}
              pageSize={data.page_size}
              total={data.total}
              totalPages={data.total_pages}
              onChange={setPage}
              busy={fetching}
            />
          </Card>
        </>
      )}

      <CompanyDetailDialog
        company={viewingAttendance}
        onClose={() => setViewingAttendance(null)}
      />
    </>
  )
}
