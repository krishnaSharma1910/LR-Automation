import { Link } from 'react-router-dom'
import { Building2, CircleCheckBig, FolderUp, Users } from 'lucide-react'

import type {
  BatchRun,
  Company,
  Page,
  Participant,
  UnmatchedAttendee,
} from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { StatCard } from '@/components/StatCard'
import { Dot } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { Separator } from '@/components/ui/separator'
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
import { cn } from '@/lib/utils'

/**
 * The queue the dashboard is actually pointing at. Both the count
 * and "View all" use this, so the number on the card and the list
 * you land on can never disagree - which is exactly what went
 * wrong in the old build.
 */
const REVIEW_QUERY = 'review_status=pending&classification=Needs+Review'

const BATCH_TONES: Record<string, string> = {
  completed: 'bg-success-soft text-success',
  completed_with_errors: 'bg-warning-soft text-warning',
  failed: 'bg-danger-soft text-danger',
}

/**
 * The stored folder path is a server temp directory - accurate,
 * but meaningless to a reader. Where the run came from is what
 * matters, and the full path stays in the cell's tooltip.
 */
function runSource(folderPath: string): string {
  // teams_attendance_service.FOLDER_PREFIX
  if (folderPath.startsWith('teams-session:')) return 'Teams attendance'
  return /[\\/]uploads[\\/]batch_/.test(folderPath) ? 'Uploaded in the app' : 'Command-line run'
}

function runDuration(run: BatchRun): string | null {
  if (!run.completed_at) return null
  const ms = new Date(run.completed_at).getTime() - new Date(run.started_at).getTime()
  if (!(ms >= 0)) return null
  const minutes = Math.round(ms / 60000)
  return minutes < 1 ? 'under a minute' : `${minutes} min`
}

/** Just the time when a run finished the day it started - the date
 * is already in the column beside it. */
function completedLabel(run: BatchRun): string {
  const started = formatDateTime(run.started_at)
  const completed = formatDateTime(run.completed_at)
  const [startDay] = started.split(', ')
  const [endDay, endTime] = completed.split(', ')
  return endTime && startDay === endDay ? endTime : completed
}

export default function DashboardPage() {
  // Active, non-SPOC only. A SPOC attends but must never count
  // toward a tally, and an inactive participant has left.
  const participants = useApi<Page<Participant>>(
    '/participants?page=1&page_size=1&is_active=true&is_spoc=false',
  )
  // Companies currently in the programme, not every company ever added.
  const companies = useApi<Page<Company>>(
    '/companies?page=1&page_size=1&with_active_participants=true',
  )
  const review = useApi<Page<UnmatchedAttendee>>(
    `/reconciliation/pending?page=1&page_size=5&${REVIEW_QUERY}`,
  )
  const batches = useApi<Page<BatchRun>>('/batch/runs?page=1&page_size=6')

  const pendingCount = review.data?.total ?? 0

  return (
    <>
      <PageHeader description="An overview of participants, batch runs, and what still needs review." />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <StatCard
          icon={Users}
          value={participants.data?.total ?? '—'}
          label="Active participants"
          hint="Excludes SPOCs and inactive people"
        />
        <StatCard
          icon={Building2}
          value={companies.data?.total ?? '—'}
          label="Active companies"
          hint="With at least one active participant"
        />
        <StatCard
          icon={CircleCheckBig}
          value={pendingCount}
          label={pendingCount > 0 ? 'Need review' : 'All caught up'}
          hint={
            pendingCount > 0
              ? 'Attendees not matched to a participant'
              : 'Nothing waiting on a decision'
          }
        />
      </div>

      <div className="grid gap-3 lg:grid-cols-[1.5fr_1fr]">
        <Card className="gap-0 overflow-hidden p-0">
          <h2 className="px-5 pt-5 pb-3 text-[15.5px] font-bold tracking-tight">
            Recent batch runs
          </h2>
          <Separator />

          {batches.loading ? (
            <LoadingRows rows={4} />
          ) : batches.error ? (
            <ErrorState message={batches.error} onRetry={batches.refetch} />
          ) : !batches.data?.items.length ? (
            <EmptyState title="No batch runs yet" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Run</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Started</TableHead>
                  <TableHead>Completed</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {batches.data.items.map((run) => (
                  <TableRow key={run.id}>
                    <TableCell title={run.folder_path}>
                      <span className="flex items-center gap-3">
                        <span className="bg-primary/10 text-primary flex size-8 shrink-0 items-center justify-center rounded-lg">
                          <FolderUp className="size-4" strokeWidth={1.8} />
                        </span>
                        <span className="min-w-0 leading-tight">
                          <span className="block text-[13px] font-semibold">Run #{run.id}</span>
                          <span className="text-muted-foreground block text-[11.5px]">
                            {runSource(run.folder_path)}
                            {runDuration(run) && ` · ${runDuration(run)}`}
                          </span>
                        </span>
                      </span>
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant="secondary"
                        className={cn('capitalize', BATCH_TONES[run.status] ?? '')}
                      >
                        <Dot />
                        {run.status.replace(/_/g, ' ')}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-muted-foreground text-[12.5px] whitespace-nowrap">
                      {formatDateTime(run.started_at)}
                    </TableCell>
                    <TableCell className="text-muted-foreground text-[12.5px] whitespace-nowrap">
                      {completedLabel(run)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>

        <Card className="gap-0 overflow-hidden p-0">
          <div className="flex items-center justify-between px-5 pt-5 pb-3">
            <h2 className="text-[15.5px] font-bold tracking-tight">
              Needs review
            </h2>
            {pendingCount > 0 && (
              <Link
                to={`/reconciliation?${REVIEW_QUERY}`}
                className="text-primary text-[12.5px] font-medium hover:underline"
              >
                View all {pendingCount}
              </Link>
            )}
          </div>
          <Separator />

          {review.loading ? (
            <LoadingRows rows={4} />
          ) : review.error ? (
            <ErrorState message={review.error} onRetry={review.refetch} />
          ) : !review.data?.items.length ? (
            <EmptyState
              icon={<CircleCheckBig className="size-5" strokeWidth={1.7} />}
              title="Nothing pending review"
            />
          ) : (
            <ul className="divide-border divide-y">
              {review.data.items.map((row) => (
                <li
                  key={row.id}
                  className="flex items-center justify-between gap-3 px-5 py-3"
                >
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium">
                      {row.raw_name || row.raw_email || 'Teams guest (no email)'}
                    </span>
                    <span className="text-muted-foreground block truncate text-[11.5px]">
                      {row.technology_name} — {row.month} {row.year}
                    </span>
                  </span>
                  <Badge
                    variant="secondary"
                    className="bg-warning-soft text-warning shrink-0"
                  >
                    <Dot />
                    Review
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  )
}
