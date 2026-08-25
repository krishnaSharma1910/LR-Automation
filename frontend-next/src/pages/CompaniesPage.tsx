import { useMemo, useState } from 'react'
import { Building2 } from 'lucide-react'

import { query } from '@/api/client'
import type { Company, Page } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { ActiveBadge } from '@/components/StatusBadge'
import { CompanyDetailDialog } from '@/components/companies/CompanyDetailDialog'
import { Card } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'

const PAGE_SIZE = 20

const ACTIVE_OPTIONS = [
  { value: 'true', label: 'Active' },
  { value: 'false', label: 'Inactive' },
]

export default function CompaniesPage() {
  const [active, setActive] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<Company | null>(null)

  const path = useMemo(
    () => `/companies${query({ page, page_size: PAGE_SIZE, active })}`,
    [page, active],
  )

  const { data, error, loading, fetching, refetch } = useApi<Page<Company>>(path)

  return (
    <>
      <PageHeader description="Every company with a worksheet in the report. Select one to see its recent attendance." />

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

      <Card className="overflow-hidden p-0">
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
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Company</TableHead>
                  <TableHead>Worksheet</TableHead>
                  <TableHead className="text-right">Participants</TableHead>
                  <TableHead>Status</TableHead>
                </TableRow>
              </TableHeader>

              <TableBody>
                {data.items.map((company) => (
                  <TableRow
                    key={company.id}
                    onClick={() => setSelected(company)}
                    className="hover:bg-muted/50 cursor-pointer"
                  >
                    <TableCell className="font-medium">{company.name}</TableCell>
                    <TableCell className="text-muted-foreground">
                      {company.worksheet_name}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {company.participant_count}
                    </TableCell>
                    <TableCell>
                      <ActiveBadge active={company.active} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>

            <Pagination
              page={data.page}
              pageSize={data.page_size}
              total={data.total}
              totalPages={data.total_pages}
              onChange={setPage}
              busy={fetching}
            />
          </>
        )}
      </Card>

      <CompanyDetailDialog company={selected} onClose={() => setSelected(null)} />
    </>
  )
}
