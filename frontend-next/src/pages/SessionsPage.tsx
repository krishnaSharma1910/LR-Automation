import { useState } from 'react'
import { CloudDownload, FileInput, Pencil, TriangleAlert, Video, X } from 'lucide-react'
import { toast } from 'sonner'

import { api, apiDownload, LONG_REQUEST_TIMEOUT_MS, query } from '@/api/client'
import { batchUploadCompleted, sessionsChanged } from '@/api/invalidate'
import {
  MEETING_FORMATS,
  type AttendanceApplyResult,
  type AttendanceFetchResult,
  type Page,
  type ScheduledSession,
} from '@/api/types'
import { EmptyState, ErrorState, LoadingRows } from '@/components/DataState'
import { PageHeader } from '@/components/PageHeader'
import { Pagination } from '@/components/Pagination'
import { SessionEditDialog } from '@/components/sessions/SessionEditDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useApi } from '@/hooks/useApi'
import { formatDateTime, pluralise } from '@/lib/format'

const PAGE_SIZE = 20

function title(session: ScheduledSession): string {
  return session.subject ?? session.webinar_title ?? `Session ${session.id}`
}

function isLinked(session: ScheduledSession): boolean {
  return Boolean(session.technology_id && session.cohort && session.phase)
}

/** Why Fetch can't run yet, or null when it can. */
function fetchBlocker(session: ScheduledSession): string | null {
  if (!session.has_meeting) return 'No Teams meeting has been created for this session.'
  if (!session.has_online_meeting_id) return "Graph hasn't resolved this meeting's id yet."
  return null
}

/** Why Add to report can't run yet, or null when it can. */
function addBlocker(session: ScheduledSession): string | null {
  if (!isLinked(session)) return 'Set the technology, cohort and phase first (Edit).'
  if (!session.starts_at) return 'This session has no start time.'
  if (!session.attendance_reports) return 'Fetch the attendance first.'
  return null
}

function ApplyResult({
  result,
  onClose,
}: {
  result: AttendanceApplyResult & { title: string }
  onClose: () => void
}) {
  const lines: [string, number][] = [
    ['Matched to registered participants', result.matched_participants],
    ['Waiting in the review queue', result.queued_for_review],
    ['Guests with no email, queued', result.guests_queued],
    ['Guests with no email, already approved', result.guests_credited],
    ['Foundation staff left out', result.staff_left_out],
    ['Trainers left out', result.trainers_left_out],
    ['Guests with 0 minutes (counted only)', result.guests_zero_minutes],
    ['Records with no email or identity (counted only)', result.guests_without_identity],
  ]

  return (
    <Card className={result.warning ? 'border-warning/50 p-0' : 'p-0'}>
      <CardContent className="space-y-3 p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-[14px] font-semibold">Added to {result.report_filename}</h2>
            <p className="text-muted-foreground text-[12.5px]">
              {result.title} · {result.attendance_records}{' '}
              {pluralise(result.attendance_records, 'attendance record')} from{' '}
              {result.reports_used} {pluralise(result.reports_used, 'Teams report')}
            </p>
          </div>
          <Button variant="ghost" size="icon" className="size-8" aria-label="Close" onClick={onClose}>
            <X className="size-4" />
          </Button>
        </div>

        {result.warning && (
          <p className="text-warning flex items-start gap-2 text-[13px]">
            <TriangleAlert className="mt-px size-4 shrink-0" />
            {result.warning}
          </p>
        )}

        <dl className="grid gap-x-6 gap-y-1 text-[13px] sm:grid-cols-2">
          {lines.map(([label, value]) => (
            <div key={label} className="flex justify-between gap-3">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="font-medium tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>

        <Button
          size="sm"
          variant="secondary"
          onClick={() =>
            apiDownload(
              `/reporting-cycles/${result.reporting_cycle_id}/download`,
              result.report_filename,
            ).catch((err) =>
              toast.error(err instanceof Error ? err.message : 'Download failed'),
            )
          }
        >
          Download report
        </Button>
      </CardContent>
    </Card>
  )
}

export default function SessionsPage() {
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState<ScheduledSession | null>(null)
  const [busy, setBusy] = useState<{ id: number; action: 'fetch' | 'add' } | null>(null)
  const [result, setResult] = useState<(AttendanceApplyResult & { title: string }) | null>(
    null,
  )

  const { data, error, loading, fetching, refetch } = useApi<Page<ScheduledSession>>(
    `/sessions${query({ page, page_size: PAGE_SIZE })}`,
  )

  async function fetchAttendance(session: ScheduledSession) {
    setBusy({ id: session.id, action: 'fetch' })

    try {
      const fetched = await api<AttendanceFetchResult>(
        `/sessions/${session.id}/attendance/fetch`,
        { method: 'POST', timeoutMs: LONG_REQUEST_TIMEOUT_MS },
      )
      if (fetched.reports_fetched) {
        toast.success(
          `${fetched.reports_fetched} attendance ${pluralise(fetched.reports_fetched, 'report')} fetched`,
          { description: 'Use Add to report to put it into the monthly report.' },
        )
      } else {
        toast.warning('Teams has no attendance report for this meeting yet', {
          description: 'Reports appear a few minutes after the meeting ends.',
        })
      }
      sessionsChanged()
      refetch()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not fetch the attendance')
    } finally {
      setBusy(null)
    }
  }

  async function addToReport(session: ScheduledSession) {
    setBusy({ id: session.id, action: 'add' })
    setResult(null)

    try {
      const applied = await api<AttendanceApplyResult>(
        `/sessions/${session.id}/attendance/apply`,
        { method: 'POST', timeoutMs: LONG_REQUEST_TIMEOUT_MS },
      )
      setResult({ ...applied, title: title(session) })
      // Writes attendance, opens review rows and rebuilds a report -
      // as much as an upload does.
      batchUploadCompleted()
      if (applied.warning) toast.warning('Attendance saved, but the report needs a Regenerate')
      else toast.success('Attendance added to the report')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not add the attendance')
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <PageHeader description="Teams sessions. Link each one to its monthly report, fetch its attendance from Teams, then add it to the report - matched, queued for review and counted the same way as a Zoom upload." />

      <div className="space-y-4">
        {result && <ApplyResult result={result} onClose={() => setResult(null)} />}

        <Card className="overflow-hidden p-0">
          {loading ? (
            <LoadingRows rows={6} />
          ) : error ? (
            <ErrorState message={error} onRetry={refetch} />
          ) : !data?.items.length ? (
            <EmptyState
              icon={<Video className="size-5" strokeWidth={1.7} />}
              title="No sessions yet"
              hint="Sessions arrive from the send engine. Deep Mentoring sessions are on their own pages."
            />
          ) : (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Session</TableHead>
                    <TableHead>Report</TableHead>
                    <TableHead>Format / trainers</TableHead>
                    <TableHead>Attendance</TableHead>
                    <TableHead className="w-px text-right">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>

                <TableBody>
                  {data.items.map((session) => {
                    const fetchReason = fetchBlocker(session)
                    const addReason = addBlocker(session)
                    const rowBusy = busy?.id === session.id

                    return (
                      <TableRow key={session.id}>
                        <TableCell className="max-w-[320px]">
                          <span className="block font-medium break-words">{title(session)}</span>
                          <span className="text-muted-foreground block text-[12px]">
                            {formatDateTime(session.starts_at)}
                            {session.lifecycle_status !== 'scheduled' &&
                              ` · ${session.lifecycle_status}`}
                          </span>
                        </TableCell>

                        <TableCell>
                          {isLinked(session) ? (
                            <>
                              <span className="block font-medium">{session.technology_name}</span>
                              <span className="text-muted-foreground block text-[12px]">
                                Cohort {session.cohort} Phase {session.phase}
                                {session.report_month &&
                                  ` — ${session.report_month} ${session.report_year}`}
                              </span>
                            </>
                          ) : (
                            <Badge variant="secondary" className="bg-warning-soft text-warning">
                              Not linked
                            </Badge>
                          )}
                        </TableCell>

                        <TableCell className="text-[12.5px]">
                          <span className="block">
                            {MEETING_FORMATS.find((f) => f.value === session.meeting_format)
                              ?.label ?? <span className="text-muted-foreground">—</span>}
                          </span>
                          <span className="text-muted-foreground block">
                            {session.trainers.length
                              ? session.trainers.map((trainer) => trainer.name).join(', ')
                              : 'No trainers'}
                          </span>
                        </TableCell>

                        <TableCell className="text-[12.5px]">
                          {session.attendance_reports ? (
                            <span className="block">
                              {session.attendance_reports}{' '}
                              {pluralise(session.attendance_reports, 'report')} fetched{' '}
                              {formatDateTime(session.attendance_fetched_at)}
                            </span>
                          ) : (
                            <span className="text-muted-foreground block">Not fetched</span>
                          )}
                          <span className="text-muted-foreground block">
                            {session.attendance_added_at
                              ? `Added ${formatDateTime(session.attendance_added_at)}`
                              : 'Not added to a report'}
                          </span>
                        </TableCell>

                        <TableCell className="w-px text-right whitespace-nowrap">
                          <span className="inline-flex items-center gap-1.5">
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={rowBusy}
                              onClick={() => setEditing(session)}
                            >
                              <Pencil className="size-4" />
                              Edit
                            </Button>
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={rowBusy || fetchReason !== null}
                              title={fetchReason ?? 'Fetch the attendance from Teams'}
                              onClick={() => void fetchAttendance(session)}
                            >
                              <CloudDownload className="size-4" />
                              {rowBusy && busy?.action === 'fetch' ? 'Fetching…' : 'Fetch'}
                            </Button>
                            <Button
                              size="sm"
                              disabled={rowBusy || addReason !== null}
                              title={
                                addReason ??
                                (session.attendance_added_at
                                  ? "Add again - replaces this session's figures"
                                  : 'Add the fetched attendance to the monthly report')
                              }
                              onClick={() => void addToReport(session)}
                            >
                              <FileInput className="size-4" />
                              {rowBusy && busy?.action === 'add' ? 'Adding…' : 'Add to report'}
                            </Button>
                          </span>
                        </TableCell>
                      </TableRow>
                    )
                  })}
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
      </div>

      {editing && (
        <SessionEditDialog
          key={editing.id}
          session={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            refetch()
          }}
        />
      )}
    </>
  )
}
