import { useMemo, useState, type MouseEvent } from 'react'
import { MoreVertical, Pencil, Plus, Search, UserCheck, UserX, Users, X } from 'lucide-react'

import { query } from '@/api/client'
import type { Page, Participant } from '@/api/types'
import { useAuth } from '@/auth/auth-context'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { ActiveBadge } from '@/components/StatusBadge'
import { CreateParticipantDialog } from '@/components/participants/CreateParticipantDialog'
import { DeactivateDialog } from '@/components/participants/DeactivateDialog'
import { EditParticipantDialog } from '@/components/participants/EditParticipantDialog'
import { ParticipantDetailDialog } from '@/components/participants/ParticipantDetailDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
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
import { useParticipantActivation } from '@/hooks/useParticipantActivation'

const PAGE_SIZE = 20

const ACTIVE_OPTIONS = [
  { value: 'true', label: 'Active' },
  { value: 'false', label: 'Inactive' },
]

const SPOC_OPTIONS = [
  { value: 'true', label: 'SPOC only' },
  { value: 'false', label: 'Excluding SPOC' },
]

/** Stops a click inside an interactive cell from also opening the row. */
function stopRowClick(event: MouseEvent) {
  event.stopPropagation()
}

export default function ParticipantsPage() {
  const { email } = useAuth()
  const { companies, options: companyOptions } = useCompanyOptions()

  const [search, setSearch] = useState('')
  const [companyId, setCompanyId] = useState<string | null>(null)
  // Defaults to active, matching the old build: an inactive
  // participant is usually someone who has left, and showing them
  // by default makes every count look wrong.
  const [isActive, setIsActive] = useState<string | null>('true')
  const [isSpoc, setIsSpoc] = useState<string | null>(null)
  const [page, setPage] = useState(1)

  const [viewing, setViewing] = useState<Participant | null>(null)
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Participant | null>(null)
  const [deactivating, setDeactivating] = useState<Participant[]>([])

  // Which rows are checked. Scoped to the current filtered page: it
  // resets whenever the query changes below, rather than tracking
  // selections across pages a person can no longer see - "select
  // all" means all on screen, not every row matching the filter
  // across however many pages that turns out to be.
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set())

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

  // Resets selection when the query changes, without an effect:
  // comparing against the previous render's path and adjusting
  // state right here is one render instead of the extra one an
  // effect would cost, and it is what a query change actually
  // is - new data to show, so a selection scoped to the old data
  // no longer means anything.
  const [selectionPath, setSelectionPath] = useState(path)
  if (path !== selectionPath) {
    setSelectionPath(path)
    setSelectedIds(new Set())
  }

  const { data, error, loading, fetching, refetch } = useApi<Page<Participant>>(path)

  const { busy, reactivate, deactivate } = useParticipantActivation(email, () => {
    setSelectedIds(new Set())
    refetch()
  })

  /** Any filter change invalidates the current page number. */
  function changeFilter(apply: () => void) {
    apply()
    setPage(1)
  }

  function toggleRow(id: number, checked: boolean) {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (checked) next.add(id)
      else next.delete(id)
      return next
    })
  }

  const items = data?.items ?? []
  const allOnPageSelected = items.length > 0 && items.every((p) => selectedIds.has(p.id))
  const someOnPageSelected = items.some((p) => selectedIds.has(p.id))

  function toggleAllOnPage(checked: boolean) {
    setSelectedIds((current) => {
      const next = new Set(current)
      for (const item of items) {
        if (checked) next.add(item.id)
        else next.delete(item.id)
      }
      return next
    })
  }

  const selectedParticipants = items.filter((p) => selectedIds.has(p.id))
  const selectedActive = selectedParticipants.filter((p) => p.is_active)
  const selectedInactive = selectedParticipants.filter((p) => !p.is_active)

  function confirmBulkDeactivate(reason: string | null) {
    const targets = deactivating
    setDeactivating([])
    void deactivate(targets, reason)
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

      {selectedParticipants.length > 0 && (
        <div className="border-border bg-muted/40 mb-3 flex flex-wrap items-center gap-2 rounded-xl border px-3 py-2">
          <span className="px-1 text-[13px] font-medium">
            {selectedParticipants.length} selected
          </span>

          {selectedActive.length > 0 && (
            <Button
              size="sm"
              variant="destructive"
              disabled={busy}
              onClick={() => setDeactivating(selectedActive)}
            >
              <UserX className="size-4" />
              Deactivate {selectedActive.length}
            </Button>
          )}

          {selectedInactive.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => void reactivate(selectedInactive)}
            >
              <UserCheck className="size-4" />
              Reactivate {selectedInactive.length}
            </Button>
          )}

          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            onClick={() => setSelectedIds(new Set())}
          >
            <X className="size-4" />
            Clear
          </Button>
        </div>
      )}

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !items.length ? (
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
                  <TableHead className="w-px">
                    <Checkbox
                      aria-label="Select all on this page"
                      checked={allSelectedState(allOnPageSelected, someOnPageSelected)}
                      onCheckedChange={(checked) => toggleAllOnPage(checked === true)}
                    />
                  </TableHead>
                  <TableHead>Name</TableHead>
                  <TableHead>Email</TableHead>
                  <TableHead>Company</TableHead>
                  <TableHead>Phase</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="w-px text-right">
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>

              <TableBody>
                {items.map((participant) => (
                  <TableRow
                    key={participant.id}
                    onClick={() => setViewing(participant)}
                    className="hover:bg-muted/50 cursor-pointer"
                    data-state={selectedIds.has(participant.id) ? 'selected' : undefined}
                  >
                    <TableCell onClick={stopRowClick}>
                      <Checkbox
                        aria-label={`Select ${participant.name}`}
                        checked={selectedIds.has(participant.id)}
                        onCheckedChange={(checked) =>
                          toggleRow(participant.id, checked === true)
                        }
                      />
                    </TableCell>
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
                    <TableCell
                      className="w-px text-right whitespace-nowrap"
                      onClick={stopRowClick}
                    >
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-8"
                            aria-label="More actions"
                            disabled={busy}
                          >
                            <MoreVertical className="size-4" />
                          </Button>
                        </DropdownMenuTrigger>

                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => setEditing(participant)}>
                            <Pencil className="size-4" />
                            Edit
                          </DropdownMenuItem>
                          {participant.is_active ? (
                            <DropdownMenuItem
                              variant="destructive"
                              onSelect={() => setDeactivating([participant])}
                            >
                              <UserX className="size-4" />
                              Deactivate
                            </DropdownMenuItem>
                          ) : (
                            <DropdownMenuItem
                              onSelect={() => void reactivate([participant])}
                            >
                              <UserCheck className="size-4" />
                              Reactivate
                            </DropdownMenuItem>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>

            <Pagination
              page={data!.page}
              pageSize={data!.page_size}
              total={data!.total}
              totalPages={data!.total_pages}
              onChange={setPage}
              busy={fetching}
            />
          </>
        )}
      </Card>

      <ParticipantDetailDialog
        participant={viewing}
        companies={companies}
        onClose={() => setViewing(null)}
        onChanged={refetch}
      />

      <CreateParticipantDialog
        open={creating}
        onOpenChange={setCreating}
        companies={companies}
        onCreated={refetch}
      />

      <EditParticipantDialog
        participant={editing}
        companies={companies}
        onClose={() => setEditing(null)}
        onSaved={refetch}
      />

      <DeactivateDialog
        participants={deactivating}
        busy={busy}
        onClose={() => setDeactivating([])}
        onConfirm={confirmBulkDeactivate}
      />
    </>
  )
}

function allSelectedState(all: boolean, some: boolean): boolean | 'indeterminate' {
  if (all) return true
  if (some) return 'indeterminate'
  return false
}
