import { useState } from 'react'
import {
  FileSpreadsheet,
  History,
  MoreVertical,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
} from 'lucide-react'
import { toast } from 'sonner'

import { api, LONG_REQUEST_TIMEOUT_MS } from '@/api/client'
import { reportingCyclesChanged } from '@/api/invalidate'
import type {
  Page,
  RegenerateResult,
  ReportingCycle,
  SnapshotReplacementResult,
} from '@/api/types'
import { CycleDownloadButton } from '@/components/DownloadButton'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { ResetSnapshotDialog } from '@/components/reports/ResetSnapshotDialog'
import { SnapshotHistoryDialog } from '@/components/reports/SnapshotHistoryDialog'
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

/** A cycle's roster-snapshot state, at a glance - see
 * lr/db/roster_snapshot.py for the full lifecycle. */
function SnapshotBadge({ cycle }: { cycle: ReportingCycle }) {
  if (cycle.snapshot_status === 'frozen') {
    return (
      <Badge variant="secondary" className="bg-success-soft text-success">
        Frozen · {cycle.snapshot_participant_count} participants
      </Badge>
    )
  }

  if (cycle.snapshot_status === 'invalidated') {
    return (
      <Badge variant="secondary" className="bg-danger-soft text-danger">
        <ShieldAlert className="size-3.5" />
        Replacement required
      </Badge>
    )
  }

  return <Badge variant="secondary">—</Badge>
}

/**
 * Every reporting cycle, newest first, each with a link to the
 * workbook the pipeline actually produced for it, plus the
 * roster-snapshot state that report reads from and, for an
 * admin, the reset/replace escape hatch when a snapshot was
 * captured wrong (see ROSTER_SNAPSHOTS.md).
 *
 * Deliberately not paginated. There is one cycle per month, so
 * even years of history fits on a page, and paging would hide the
 * most useful thing about the list: how far back the data goes.
 */
export default function ReportsPage() {
  const { data, error, loading, fetching, refetch } =
    useApi<Page<ReportingCycle>>('/reporting-cycles?page=1&page_size=100')

  const [resetting, setResetting] = useState<ReportingCycle | null>(null)
  const [busy, setBusy] = useState(false)
  const [viewingHistory, setViewingHistory] = useState<ReportingCycle | null>(null)
  const [replacingId, setReplacingId] = useState<number | null>(null)
  const [regeneratingId, setRegeneratingId] = useState<number | null>(null)

  async function confirmReset(reason: string) {
    if (!resetting) return
    setBusy(true)

    try {
      await api(`/reporting-cycles/${resetting.id}/reset-snapshot`, {
        method: 'POST',
        body: { reason },
      })
      toast.warning(`${resetting.month} ${resetting.year} snapshot reset`, {
        description: 'A replacement snapshot must be captured before this cycle can be generated again.',
      })
      setResetting(null)
      reportingCyclesChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Reset failed')
    } finally {
      setBusy(false)
    }
  }

  async function captureReplacement(cycle: ReportingCycle) {
    setReplacingId(cycle.id)

    try {
      const result = await api<SnapshotReplacementResult>(
        `/reporting-cycles/${cycle.id}/capture-replacement-snapshot`,
        { method: 'POST' },
      )
      toast.success(
        `Replacement snapshot captured — v${result.snapshot_version}, ` +
          `${result.participant_count} participants`,
      )
      reportingCyclesChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Capture failed')
    } finally {
      setReplacingId(null)
    }
  }

  async function regenerateReport(cycle: ReportingCycle) {
    setRegeneratingId(cycle.id)

    try {
      // Rewrites the whole cycle workbook inline - minutes, not
      // seconds, so it gets the long budget rather than the default.
      const result = await api<RegenerateResult>(
        `/reporting-cycles/${cycle.id}/regenerate`,
        { method: 'POST', timeoutMs: LONG_REQUEST_TIMEOUT_MS },
      )
      toast.success(`${cycle.month} ${cycle.year} report regenerated`, {
        description:
          `${result.attendance_records_applied} attendance record` +
          `${result.attendance_records_applied === 1 ? '' : 's'} applied ` +
          `across ${result.worksheets_touched} compan` +
          `${result.worksheets_touched === 1 ? 'y' : 'ies'}.`,
      })
      reportingCyclesChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Regenerate failed')
    } finally {
      setRegeneratingId(null)
    }
  }

  return (
    <>
      <PageHeader description="Download the generated Excel workbook for any reporting cycle.">
        <Button
          variant="outline"
          size="sm"
          onClick={refetch}
          disabled={fetching}
          title="Refresh the list"
        >
          <RefreshCw className={fetching ? 'size-4 animate-spin' : 'size-4'} />
          Refresh
        </Button>
      </PageHeader>

      <Card className="overflow-hidden p-0">
        {loading ? (
          <LoadingRows />
        ) : error ? (
          <ErrorState message={error} onRetry={refetch} />
        ) : !data?.items.length ? (
          <EmptyState
            icon={<FileSpreadsheet className="size-5" strokeWidth={1.7} />}
            title="No reports yet"
            hint="Reports appear here once attendance files have been uploaded and processed."
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Period</TableHead>
                <TableHead>Cohort</TableHead>
                <TableHead>Phase</TableHead>
                <TableHead>File</TableHead>
                <TableHead>Snapshot</TableHead>
                <TableHead className="w-px text-right whitespace-nowrap">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>

            <TableBody>
              {data.items.map((cycle) => (
                <TableRow key={cycle.id}>
                  <TableCell className="font-medium">
                    {cycle.month} {cycle.year}
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">Cohort {cycle.cohort}</Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">Phase {cycle.phase}</Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground max-w-[20rem] truncate text-[12.5px]">
                    {cycle.output_filename ?? 'Not generated yet'}
                  </TableCell>
                  <TableCell>
                    <SnapshotBadge cycle={cycle} />
                  </TableCell>
                  <TableCell className="w-px text-right whitespace-nowrap">
                    <div className="flex items-center justify-end gap-2">
                      <CycleDownloadButton cycle={cycle} />

                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-8"
                            aria-label="More actions"
                            disabled={
                              replacingId === cycle.id ||
                              regeneratingId === cycle.id
                            }
                          >
                            <MoreVertical className="size-4" />
                          </Button>
                        </DropdownMenuTrigger>

                        <DropdownMenuContent align="end">
                          {cycle.snapshot_status === 'frozen' && (
                            <DropdownMenuItem
                              onSelect={() => void regenerateReport(cycle)}
                            >
                              <RefreshCw className="size-4" />
                              Regenerate Report
                            </DropdownMenuItem>
                          )}
                          {cycle.snapshot_status === 'frozen' && (
                            <DropdownMenuItem
                              variant="destructive"
                              onSelect={() => setResetting(cycle)}
                            >
                              <ShieldAlert className="size-4" />
                              Reset Snapshot
                            </DropdownMenuItem>
                          )}
                          {cycle.snapshot_status === 'invalidated' && (
                            <DropdownMenuItem
                              onSelect={() => void captureReplacement(cycle)}
                            >
                              <RotateCcw className="size-4" />
                              Capture New Snapshot
                            </DropdownMenuItem>
                          )}
                          {cycle.snapshot_status !== 'none' && (
                            <DropdownMenuItem
                              onSelect={() => setViewingHistory(cycle)}
                            >
                              <History className="size-4" />
                              Snapshot history
                            </DropdownMenuItem>
                          )}
                          {cycle.snapshot_status === 'none' && (
                            <DropdownMenuItem disabled>
                              No actions available
                            </DropdownMenuItem>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>

      <ResetSnapshotDialog
        cycle={resetting}
        busy={busy}
        onClose={() => setResetting(null)}
        onConfirm={confirmReset}
      />

      <SnapshotHistoryDialog
        cycle={viewingHistory}
        onClose={() => setViewingHistory(null)}
      />
    </>
  )
}
