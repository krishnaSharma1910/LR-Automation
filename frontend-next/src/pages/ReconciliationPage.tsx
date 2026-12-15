import { useCallback, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { CircleCheckBig, MoreVertical, UserPlus, X } from 'lucide-react'
import { toast } from 'sonner'

import { api, apiDownload, query } from '@/api/client'
import { reconciliationChanged } from '@/api/invalidate'
import type {
  Page,
  Participant,
  ReconciliationMapping,
  UnmatchedAttendee,
  UnmatchedAttendeeAction,
  UpdatedReport,
} from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { FilterSelect } from '@/components/FilterSelect'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { AssignParticipantDialog } from '@/components/reconciliation/AssignParticipantDialog'
import {
  RejectDialog,
  ResetDialog,
} from '@/components/reconciliation/ConfirmDialogs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'
import { formatDateTime } from '@/lib/format'

const PAGE_SIZE = 20

const STATUS_TABS = [
  { value: 'pending', label: 'Pending' },
  { value: 'approved', label: 'Approved' },
  { value: 'rejected', label: 'Rejected' },
] as const

const CLASSIFICATION_OPTIONS = [
  { value: 'Needs Review', label: 'Needs Review' },
  { value: 'Ignored', label: 'Ignored' },
]

const SUGGESTION_OPTIONS = [
  { value: 'true', label: 'Has a suggested match' },
  { value: 'false', label: 'No suggestion' },
]

const EMPTY_MESSAGE: Record<string, string> = {
  pending: 'Nothing pending review',
  approved: 'Nothing approved yet',
  rejected: 'Nothing rejected',
}

/** "The September 2026 report was" / "The August 2026 and September 2026 reports were" */
function reportsUpdated(reports: UpdatedReport[]) {
  const periods = reports.map((r) => r.period)
  const list =
    periods.length > 1
      ? `${periods.slice(0, -1).join(', ')} and ${periods[periods.length - 1]}`
      : periods[0]
  return `The ${list} ${periods.length > 1 ? 'reports were' : 'report was'} updated`
}

/** A Teams guest who joined with no email address. */
const GUEST_EMAIL_LABEL = 'No email (Teams guest)'

const MATCH_HEADER: Record<string, string> = {
  pending: 'Suggested match',
  approved: 'Approved match',
  rejected: 'Rejection',
}

export default function ReconciliationPage() {
  // Filters live in the URL so the queue is linkable - the
  // dashboard's "View all" points straight at the pending
  // Needs-Review queue, and the back button behaves.
  const [params, setParams] = useSearchParams()

  const reviewStatus = params.get('review_status') ?? 'pending'
  const classification = params.get('classification')
  const hasSuggestion = params.get('has_suggestion')
  const page = Number(params.get('page') ?? '1')

  const [assigning, setAssigning] = useState<UnmatchedAttendee | null>(null)
  const [rejecting, setRejecting] = useState<UnmatchedAttendee | null>(null)
  const [resetting, setResetting] = useState<UnmatchedAttendee | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const navigate = useNavigate()

  /**
   * The button on a confirmation: download the one report that
   * changed, or open Reports when several did (or when the file
   * needs regenerating).
   */
  function reportAction(reports: UpdatedReport[]) {
    if (reports.length === 1) {
      const [report] = reports
      return {
        label: 'Download',
        onClick: () => {
          apiDownload(
            `/reporting-cycles/${report.reporting_cycle_id}/download`,
            report.output_filename,
          ).catch((err) =>
            toast.error(err instanceof Error ? err.message : 'Download failed'),
          )
        },
      }
    }
    return { label: 'Open Reports', onClick: () => navigate('/reports') }
  }

  const setParam = useCallback(
    (key: string, value: string | null, resetPage = true) => {
      setParams(
        (previous) => {
          const next = new URLSearchParams(previous)
          if (value === null) next.delete(key)
          else next.set(key, value)
          if (resetPage) next.delete('page')
          return next
        },
        { replace: true },
      )
    },
    [setParams],
  )

  const path = useMemo(
    () =>
      `/reconciliation/pending${query({
        page,
        page_size: PAGE_SIZE,
        review_status: reviewStatus,
        classification,
        has_suggestion: hasSuggestion,
      })}`,
    [page, reviewStatus, classification, hasSuggestion],
  )

  const { data, error, loading, fetching, refetch } =
    useApi<Page<UnmatchedAttendee>>(path)

  /**
   * Approving writes a mapping, backfills every outstanding
   * attendance row for this email, and patches the already
   * generated workbook. The Excel patch is best effort - a file
   * open in Excel comes back as a warning, not a failure,
   * because the database is already correct by then. That
   * distinction has to reach the user, or they will assume the
   * whole thing failed and click again.
   */
  async function approve(row: UnmatchedAttendee, participantId: number) {
    if (row.raw_email === null) return approveGuest(row, participantId)

    setBusyId(row.id)

    try {
      const result = await api<ReconciliationMapping>(
        '/reconciliation/mappings/approve',
        {
          method: 'POST',
          body: {
            source_email: row.raw_email,
            registered_participant_id: participantId,
          },
        },
      )

      const count = result.resolved_unmatched_count ?? 0
      const warnings = result.excel_update_warnings ?? []
      const reports = result.updated_reports ?? []

      if (warnings.length) {
        toast.warning('Approved — but a report file was not updated', {
          description: warnings.join('; '),
          duration: 12000,
          action: reports.length ? reportAction(reports) : undefined,
        })
      } else if (reports.length) {
        toast.success(
          `Approved — ${count} attendance ${count === 1 ? 'record' : 'records'} updated`,
          {
            description: `${reportsUpdated(reports)}. Download it to get the new numbers.`,
            duration: 12000,
            action: reportAction(reports),
          },
        )
      } else if (count) {
        // The database is right, but there was no report file to patch.
        toast.success(
          `Approved — ${count} attendance ${count === 1 ? 'record' : 'records'} updated`,
          {
            description:
              'No report file was found to update. Use Regenerate on the Reports page to include this.',
            duration: 12000,
            action: reportAction([]),
          },
        )
      } else {
        toast.success('Mapping approved', {
          description: 'Future reports will count this email for this participant.',
        })
      }

      reconciliationChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not approve')
    } finally {
      setBusyId(null)
    }
  }

  /**
   * A Teams guest with no email: credited for this one session, no
   * mapping saved - there is no address a later run could match.
   */
  async function approveGuest(row: UnmatchedAttendee, participantId: number) {
    setBusyId(row.id)

    try {
      const result = await api<UnmatchedAttendeeAction>(
        `/reconciliation/pending/${row.id}/approve-guest`,
        { method: 'POST', body: { registered_participant_id: participantId } },
      )

      const reports = result.updated_reports ?? []

      if (result.warning) {
        toast.warning('Credited — but the report file was not updated', {
          description: result.warning,
          duration: 12000,
          action: reportAction(reports),
        })
      } else if (reports.length) {
        toast.success('Credited for this session', {
          description: `${reportsUpdated(reports)}. Download it to get the new numbers.`,
          duration: 12000,
          action: reportAction(reports),
        })
      } else {
        toast.success('Credited for this session', {
          description:
            'No report file was found to update. Use Regenerate on the Reports page to include this.',
          duration: 12000,
          action: reportAction([]),
        })
      }

      reconciliationChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not approve')
    } finally {
      setBusyId(null)
    }
  }

  async function reject(row: UnmatchedAttendee, reason: string | null) {
    setBusyId(row.id)

    try {
      const result = await api<UnmatchedAttendeeAction>(
        `/reconciliation/pending/${row.id}/reject`,
        { method: 'POST', body: { reason } },
      )

      // Rejecting also clears the "Review" this attendee put on
      // someone's cell; say which report changed, or that it couldn't be.
      const reports = result.updated_reports ?? []

      if (result.warning) {
        toast.warning('Marked as not a match — but the report file was not updated', {
          description: result.warning,
          duration: 12000,
        })
      } else if (reports.length) {
        toast.success('Marked as not a match', {
          description: `The "Review" it caused was cleared. ${reportsUpdated(reports)}.`,
          duration: 12000,
          action: reportAction(reports),
        })
      } else {
        toast.success('Marked as not a match')
      }
      setRejecting(null)
      reconciliationChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not reject')
    } finally {
      setBusyId(null)
    }
  }

  async function reset(row: UnmatchedAttendee) {
    setBusyId(row.id)

    try {
      const result = await api<UnmatchedAttendeeAction>(
        `/reconciliation/pending/${row.id}/reset`,
        { method: 'POST' },
      )

      // Resetting an approved row leaves its side effects in
      // place and says so. Never swallow this.
      const reports = result.updated_reports ?? []

      if (result.warning) {
        toast.warning('Moved back to pending', {
          description: result.warning,
          duration: 10000,
        })
      } else if (reports.length) {
        toast.success('Moved back to pending review', {
          description: `"Review" was put back. ${reportsUpdated(reports)}.`,
          duration: 12000,
          action: reportAction(reports),
        })
      } else {
        toast.success('Moved back to pending review')
      }

      setResetting(null)
      reconciliationChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not reset')
    } finally {
      setBusyId(null)
    }
  }

  function matchCell(row: UnmatchedAttendee) {
    if (reviewStatus === 'approved') {
      if (!row.resolved_participant_name) {
        return <span className="text-muted-foreground">—</span>
      }
      return (
        <>
          <span className="block font-medium">{row.resolved_participant_name}</span>
          <span className="text-muted-foreground block text-[12px]">
            {row.resolved_participant_email}
            {row.approved_by && ` · by ${row.approved_by}`}
            {row.resolved_at && ` · ${formatDateTime(row.resolved_at)}`}
          </span>
        </>
      )
    }

    if (reviewStatus === 'rejected') {
      return (
        <span className="text-muted-foreground text-[12px]">
          {row.reviewed_by && `by ${row.reviewed_by}`}
          {row.resolved_at && ` · ${formatDateTime(row.resolved_at)}`}
          {row.reason && ` · ${row.reason}`}
        </span>
      )
    }

    if (!row.suggested_participant_name) {
      return <span className="text-muted-foreground">No candidate</span>
    }

    return (
      <>
        <span className="block font-medium">{row.suggested_participant_name}</span>
        <span className="text-muted-foreground block text-[12px]">
          {row.suggested_participant_email}
          {row.suggested_confidence !== null &&
            ` · ${row.suggested_confidence}% confidence`}
        </span>
      </>
    )
  }

  const hasExtraFilters = Boolean(classification || hasSuggestion)

  return (
    <>
      <PageHeader description="Attendees this run could not confidently match to a registered participant. Name-based suggestions are never applied automatically — a person confirms every one." />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="bg-muted inline-flex rounded-xl p-0.5">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.value}
              type="button"
              onClick={() => setParam('review_status', tab.value)}
              className={
                reviewStatus === tab.value
                  ? 'bg-surface text-foreground rounded-[10px] px-3 py-1.5 text-[13px] font-medium shadow-sm'
                  : 'text-muted-foreground hover:text-foreground rounded-[10px] px-3 py-1.5 text-[13px] font-medium transition-colors'
              }
            >
              {tab.label}
            </button>
          ))}
        </div>

        <FilterSelect
          ariaLabel="Filter by classification"
          className="w-[185px]"
          value={classification}
          onChange={(value) => setParam('classification', value)}
          options={CLASSIFICATION_OPTIONS}
          allLabel="All classifications"
        />

        <FilterSelect
          ariaLabel="Filter by suggestion"
          className="w-[205px]"
          value={hasSuggestion}
          onChange={(value) => setParam('has_suggestion', value)}
          options={SUGGESTION_OPTIONS}
          allLabel="All entries"
        />

        {hasExtraFilters && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setParams(
                (previous) => {
                  const next = new URLSearchParams(previous)
                  next.delete('classification')
                  next.delete('has_suggestion')
                  next.delete('page')
                  return next
                },
                { replace: true },
              )
            }}
          >
            <X className="size-4" />
            Clear
          </Button>
        )}
      </div>

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows rows={6} />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !data?.items.length ? (
          <EmptyState
            icon={<CircleCheckBig className="size-5" strokeWidth={1.7} />}
            title={EMPTY_MESSAGE[reviewStatus] ?? 'Nothing here'}
            hint={
              reviewStatus === 'pending'
                ? 'Unmatched attendees appear here after a batch runs.'
                : undefined
            }
          />
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Attendee</TableHead>
                  <TableHead>Technology / Cycle</TableHead>
                  <TableHead>Classification</TableHead>
                  <TableHead>{MATCH_HEADER[reviewStatus]}</TableHead>
                  <TableHead className="w-px text-right">
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>

              <TableBody>
                {data.items.map((row) => (
                  <TableRow key={row.id}>
                    <TableCell>
                      <span className="block font-medium">
                        {row.raw_name || row.raw_email || GUEST_EMAIL_LABEL}
                      </span>
                      <span className="text-muted-foreground block text-[12px] break-all">
                        {row.raw_email ?? GUEST_EMAIL_LABEL}
                      </span>
                    </TableCell>

                    <TableCell className="text-muted-foreground whitespace-nowrap">
                      {row.session_label ?? row.technology_name} — {row.month} {row.year}
                    </TableCell>

                    <TableCell>
                      <Badge
                        variant="secondary"
                        className={
                          row.classification === 'Ignored'
                            ? ''
                            : 'bg-warning-soft text-warning'
                        }
                      >
                        {row.classification}
                      </Badge>
                    </TableCell>

                    <TableCell>{matchCell(row)}</TableCell>

                    <TableCell className="w-px text-right whitespace-nowrap">
                      <span className="inline-flex items-center gap-1.5">
                        {reviewStatus === 'pending' &&
                          row.suggested_participant_id !== null && (
                            <Button
                              size="sm"
                              disabled={busyId === row.id}
                              onClick={() =>
                                approve(row, row.suggested_participant_id!)
                              }
                            >
                              Approve
                            </Button>
                          )}

                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon"
                              className="size-8"
                              aria-label="More actions"
                              disabled={busyId === row.id}
                            >
                              <MoreVertical className="size-4" />
                            </Button>
                          </DropdownMenuTrigger>

                          <DropdownMenuContent align="end">
                            {reviewStatus === 'pending' ? (
                              <>
                                <DropdownMenuItem
                                  onSelect={() => setAssigning(row)}
                                >
                                  <UserPlus className="size-4" />
                                  Assign to participant…
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  variant="destructive"
                                  onSelect={() => setRejecting(row)}
                                >
                                  <X className="size-4" />
                                  Not a match
                                </DropdownMenuItem>
                              </>
                            ) : (
                              <DropdownMenuItem onSelect={() => setResetting(row)}>
                                Reset to pending
                              </DropdownMenuItem>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </span>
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
              onChange={(next) => setParam('page', String(next), false)}
              busy={fetching}
            />
          </>
        )}
      </Card>

      <AssignParticipantDialog
        zoomEmail={
          assigning ? (assigning.raw_email ?? assigning.raw_name ?? 'this guest') : null
        }
        guest={assigning?.raw_email === null}
        onClose={() => setAssigning(null)}
        onPick={(participant: Participant) => {
          const row = assigning
          setAssigning(null)
          if (row) void approve(row, participant.id)
        }}
      />

      <RejectDialog
        row={rejecting}
        busy={busyId !== null}
        onClose={() => setRejecting(null)}
        onConfirm={(reason) => rejecting && void reject(rejecting, reason)}
      />

      <ResetDialog
        row={resetting}
        busy={busyId !== null}
        onClose={() => setResetting(null)}
        onConfirm={() => resetting && void reset(resetting)}
      />
    </>
  )
}
