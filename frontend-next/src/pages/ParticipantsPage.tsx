import { useMemo, useState } from 'react'
import { Plus, Search, Users } from 'lucide-react'

import { query } from '@/api/client'
import type { Page, Participant } from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { ActiveBadge } from '@/components/StatusBadge'
import { CreateParticipantDialog } from '@/components/participants/CreateParticipantDialog'
import { ParticipantDetailDialog } from '@/components/participants/ParticipantDetailDialog'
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

const PAGE_SIZE = 20

const ACTIVE_OPTIONS = [
  { value: 'true', label: 'Active' },
  { value: 'false', label: 'Inactive' },
]

const SPOC_OPTIONS = [
  { value: 'true', label: 'SPOC only' },
  { value: 'false', label: 'Excluding SPOC' },
]

export default function ParticipantsPage() {
  const { companies, options: companyOptions } = useCompanyOptions()

  const [search, setSearch] = useState('')
  const [companyId, setCompanyId] = useState<string | null>(null)
  // Defaults to active, matching the old build: an inactive
  // participant is usually someone who has left, and showing them
  // by default makes every count look wrong.
  const [isActive, setIsActive] = useState<string | null>('true')
  const [isSpoc, setIsSpoc] = useState<string | null>(null)
  const [page, setPage] = useState(1)

  const [selected, setSelected] = useState<Participant | null>(null)
  const [creating, setCreating] = useState(false)

  const debouncedSearch = useDebounced(search)

  const path = useMemo(
    () =>
      `/participants${query({
        page,
        page_size: PAGE_SIZE,
        search: debouncedSearch.trim() || null,
        company_id: companyId,
        is_active: isActive,
        is_spoc: isSpoc,
      })}`,
    [page, debouncedSearch, companyId, isActive, isSpoc],
  )

  const { data, error, loading, fetching, refetch } = useApi<Page<Participant>>(path)

  /** Any filter change invalidates the current page number. */
  function changeFilter(apply: () => void) {
    apply()
    setPage(1)
  }

  return (
    <>
      <PageHeader description="Everyone on the roster, sorted by company. SPOCs are marked and excluded from tallies.">
        <Button size="sm" onClick={() => setCreating(true)}>
          <Plus className="size-4" />
          New participant
        </Button>
      </PageHeader>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
          <Input
            value={search}
            onChange={(event) => changeFilter(() => setSearch(event.target.value))}
            placeholder="Search name or email…"
            className="h-8 w-[240px] pl-8"
            aria-label="Search participants"
          />
        </div>

        <FilterSelect
          ariaLabel="Filter by company"
          value={companyId}
          onChange={(value) => changeFilter(() => setCompanyId(value))}
          options={companyOptions}
          allLabel="All companies"
        />

        <FilterSelect
          ariaLabel="Filter by status"
          className="w-[140px]"
          value={isActive}
          onChange={(value) => changeFilter(() => setIsActive(value))}
          options={ACTIVE_OPTIONS}
          allLabel="All statuses"
        />

        <FilterSelect
          ariaLabel="Filter by SPOC"
          className="w-[170px]"
          value={isSpoc}
          onChange={(value) => changeFilter(() => setIsSpoc(value))}
          options={SPOC_OPTIONS}
          allLabel="All participants"
        />
      </div>

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !data?.items.length ? (
          <EmptyState
            icon={<Users className="size-5" strokeWidth={1.7} />}
            title="No participants match these filters"
            hint="Try clearing the search or widening the filters."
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
                    onClick={() => setSelected(participant)}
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

      <ParticipantDetailDialog
        participant={selected}
        onClose={() => setSelected(null)}
        onChanged={refetch}
      />

      <CreateParticipantDialog
        open={creating}
        onOpenChange={setCreating}
        companies={companies}
        onCreated={refetch}
      />
    </>
  )
}
