import { useMemo, useState } from 'react'
import { CalendarCheck, X } from 'lucide-react'

import { query } from '@/api/client'
import type { AttendanceRecord, Page } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { MinutesCell } from '@/components/MinutesCell'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { AttendanceStatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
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
import {
  STATUS_OPTIONS,
  useCompanyOptions,
  useCycleOptions,
  useTechnologyOptions,
} from '@/hooks/useLookups'

const PAGE_SIZE = 25

/**
 * A filterable view of the attendance rows themselves.
 *
 * This is the alternative to opening the generated workbook to
 * answer a question - the same records, but queryable by cycle,
 * technology, company and status.
 */
export default function AttendancePage() {
  const { options: companyOptions } = useCompanyOptions()
  const technologyOptions = useTechnologyOptions()
  const cycleOptions = useCycleOptions()

  const [cycleId, setCycleId] = useState<string | null>(null)
  const [technologyId, setTechnologyId] = useState<string | null>(null)
  const [companyId, setCompanyId] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [page, setPage] = useState(1)

  const hasFilters = Boolean(cycleId || technologyId || companyId || status)

  const path = useMemo(
    () =>
      `/attendance${query({
        page,
        page_size: PAGE_SIZE,
        reporting_cycle_id: cycleId,
        technology_id: technologyId,
        company_id: companyId,
        status,
      })}`,
    [page, cycleId, technologyId, companyId, status],
  )

  const { data, error, loading, fetching, refetch } =
    useApi<Page<AttendanceRecord>>(path)

  function set<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value)
      setPage(1)
    }
  }

  function clearAll() {
    setCycleId(null)
    setTechnologyId(null)
    setCompanyId(null)
    setStatus(null)
    setPage(1)
  }

  return (
    <>
      <PageHeader description="Every attendance record, filterable — the queryable version of the generated workbook." />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <FilterSelect
          ariaLabel="Filter by cycle"
          className="w-[260px]"
          value={cycleId}
          onChange={set(setCycleId)}
          options={cycleOptions}
          allLabel="All cycles"
        />
        <FilterSelect
          ariaLabel="Filter by technology"
          className="w-[190px]"
          value={technologyId}
          onChange={set(setTechnologyId)}
          options={technologyOptions}
          allLabel="All technologies"
        />
        <FilterSelect
          ariaLabel="Filter by company"
          value={companyId}
          onChange={set(setCompanyId)}
          options={companyOptions}
          allLabel="All companies"
        />
        <FilterSelect
          ariaLabel="Filter by status"
          className="w-[150px]"
          value={status}
          onChange={set(setStatus)}
          options={STATUS_OPTIONS}
          allLabel="All statuses"
        />

        {hasFilters && (
          <Button variant="ghost" size="sm" onClick={clearAll}>
            <X className="size-4" />
            Clear
          </Button>
        )}
      </div>

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows rows={8} />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !data?.items.length ? (
          <EmptyState
            icon={<CalendarCheck className="size-5" strokeWidth={1.7} />}
            title="No attendance matches these filters"
            hint={
              hasFilters
                ? 'Try widening or clearing the filters.'
                : 'Records appear once attendance files have been processed.'
            }
          />
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Participant</TableHead>
                  <TableHead>Company</TableHead>
                  <TableHead>Technology</TableHead>
                  <TableHead>Cycle</TableHead>
                  <TableHead>Minutes</TableHead>
                  <TableHead>Status</TableHead>
                </TableRow>
              </TableHeader>

              <TableBody>
                {data.items.map((record) => (
                  <TableRow key={record.id}>
                    <TableCell>
                      <span className="block font-medium">
                        {record.participant_name}
                      </span>
                      <span className="text-muted-foreground block text-[12px]">
                        {record.participant_email}
                      </span>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {record.company_name}
                    </TableCell>
                    <TableCell>{record.technology_name}</TableCell>
                    <TableCell className="text-muted-foreground whitespace-nowrap">
                      {record.month} {record.year}
                    </TableCell>
                    <TableCell>
                      <MinutesCell record={record} />
                    </TableCell>
                    <TableCell>
                      <AttendanceStatusBadge status={record.status} />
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
    </>
  )
}
