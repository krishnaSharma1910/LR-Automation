import { useMemo, useState } from 'react'
import { CalendarCheck, Search, X } from 'lucide-react'

import { query } from '@/api/client'
import type { Page, Participant } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { ActiveBadge } from '@/components/StatusBadge'
import { ParticipantAttendanceDialog } from '@/components/attendance/ParticipantAttendanceDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'
import { useDebounced } from '@/hooks/useDebounced'
import { useCompanyOptions } from '@/hooks/useLookups'

const PAGE_SIZE = 25

const ACTIVE_OPTIONS = [
  { value: 'true', label: 'Active' },
  { value: 'false', label: 'Inactive' },
]

/**
 * Find someone, then see their attendance - a profile view rather
 * than a flat record list. The old layout showed one row per
 * lecture, so anyone who'd attended several sessions was repeated
 * that many times; this instead lists each PERSON once (searchable
 * by name/email, same as the Participants page) and opens their
 * complete history - every cycle, every technology, in one place -
 * on click (ParticipantAttendanceDialog).
 */
export default function AttendancePage() {
  const { options: companyOptions } = useCompanyOptions()

  const [search, setSearch] = useState('')
  const [companyId, setCompanyId] = useState<string | null>(null)
  const [isActive, setIsActive] = useState<string | null>('true')
  const [page, setPage] = useState(1)
  const [viewing, setViewing] = useState<Participant | null>(null)

  const debouncedSearch = useDebounced(search)
  const hasFilters = Boolean(debouncedSearch || companyId || isActive !== 'true')

  const path = useMemo(
    () =>
      `/participants${query({
        page,
        page_size: PAGE_SIZE,
        search: debouncedSearch.trim() || null,
        company_id: companyId,
        is_active: isActive,
      })}`,
    [page, debouncedSearch, companyId, isActive],
  )

  const { data, error, loading, fetching, refetch } = useApi<Page<Participant>>(path)

  function set<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value)
      setPage(1)
    }
  }

  function clearAll() {
    setSearch('')
    setCompanyId(null)
    setIsActive('true')
    setPage(1)
  }

  return (
    <>
      <PageHeader description="Find a participant, then see every attendance record they have — all in one place." />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
          <Input
            value={search}
            onChange={(event) => set(setSearch)(event.target.value)}
            placeholder="Search name or email…"
            className="h-8 w-[240px] pl-8"
            aria-label="Search participants"
          />
        </div>

        <FilterSelect
          ariaLabel="Filter by company"
          value={companyId}
          onChange={set(setCompanyId)}
          options={companyOptions}
          allLabel="All companies"
        />

        <FilterSelect
          ariaLabel="Filter by status"
          className="w-[140px]"
          value={isActive}
          onChange={set(setIsActive)}
          options={ACTIVE_OPTIONS}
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
            title="No participants match these filters"
            hint={
              hasFilters
                ? 'Try widening or clearing the filters.'
                : 'Participants appear once the roster has been synced.'
            }
          />
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Email</TableHead>
                  <TableHead>Company</TableHead>
                  <TableHead>Phase</TableHead>
                  <TableHead>Status</TableHead>
                </TableRow>
              </TableHeader>

              <TableBody>
                {data.items.map((participant) => (
                  <TableRow
                    key={participant.id}
                    onClick={() => setViewing(participant)}
                    className="hover:bg-muted/50 cursor-pointer"
                  >
                    <TableCell className="font-medium">
                      <span className="flex items-center gap-2">
                        {participant.name}
                        {participant.is_spoc && (
                          <Badge variant="secondary" className="text-[10.5px]">
                            SPOC
                          </Badge>
                        )}
                      </span>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {participant.email}
                    </TableCell>
                    <TableCell>{participant.company_name}</TableCell>
                    <TableCell className="text-muted-foreground">
                      {participant.program_phase ?? '—'}
                    </TableCell>
                    <TableCell>
                      <ActiveBadge active={participant.is_active} />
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

      <ParticipantAttendanceDialog
        participant={viewing}
        onClose={() => setViewing(null)}
      />
    </>
  )
}
